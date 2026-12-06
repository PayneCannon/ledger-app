"""Security regression tests covering audit findings #1, #2, and #3."""
import asyncio
import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

import app.main as main_module
from app.main import CSRF_HEADER_NAME, CSRF_HEADER_VALUE, app
from app.models import Account, AppSetting, SyncLog, Transaction
from app.services.telegram_sync import _undo_transactions, sync_from_gas

REPO_ROOT = Path(__file__).resolve().parents[2]
GAS_CODE_PATH = REPO_ROOT / "gas" / "Code.gs"


async def _raw_asgi_get(raw_path: str, host: str = "127.0.0.1:8000") -> tuple[int, bytes]:
    """Send a raw ASGI HTTP GET without client-side path normalization (equivalent to curl --path-as-is)."""
    status_code = 0
    chunks: list[bytes] = []
    request_sent = False
    response_complete = asyncio.Event()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": unquote(raw_path),
        "raw_path": raw_path.encode("latin-1"),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", host.encode("latin-1"))],
        "client": ("127.0.0.1", 54321),
        "server": ("127.0.0.1", 8000),
        "state": {},
    }

    async def receive():
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await response_complete.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                response_complete.set()

    await app(scope, receive, send)
    return status_code, b"".join(chunks)


# ---------------------------------------------------------------------------
# Audit #1: Path Traversal in serve_spa
# ---------------------------------------------------------------------------


def test_path_traversal_blocked_raw_and_encoded(client, tmp_path: Path, monkeypatch):
    """Ensure ../../data/ledger.db, %2e%2e, backslash, and prefix-collision traversals cannot escape dist."""
    # Build an isolated fake project layout inside tmp_path so the test never depends on repo dist or real DB
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    (data_dir / "ledger.db").write_bytes(b"SQLite format 3\x00fake-secret-db")

    backend_app_dir = tmp_path / "backend" / "app"
    backend_app_dir.mkdir(parents=True)
    (backend_app_dir / "main.py").write_bytes(b"# FastAPI secret source")

    dist_dir = tmp_path / "frontend" / "dist"
    dist_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_bytes(b"<!doctype html><html><body>TMP SPA</body></html>")
    (dist_dir / "favicon.ico").write_bytes(b"TMP-FAVICON")

    sibling_secret_dir = tmp_path / "frontend" / "dist_secret"
    sibling_secret_dir.mkdir(parents=True)
    (sibling_secret_dir / "leak.txt").write_bytes(b"PREFIX_COLLISION_SECRET")

    monkeypatch.setattr(main_module, "FRONTEND_DIST", dist_dir)
    monkeypatch.setattr(main_module, "FRONTEND_DIST_RESOLVED", dist_dir.resolve())

    # 1. Raw unnormalized path (like `curl --path-as-is http://127.0.0.1:8000/../../data/ledger.db`)
    status_raw, body_raw = asyncio.run(_raw_asgi_get("/../../data/ledger.db"))
    assert status_raw == 404
    assert not body_raw.startswith(b"SQLite format 3")

    # 2. Percent-encoded traversal via both raw ASGI and TestClient (`/%2e%2e/%2e%2e/data/ledger.db`)
    status_enc_raw, body_enc_raw = asyncio.run(_raw_asgi_get("/%2e%2e/%2e%2e/data/ledger.db"))
    assert status_enc_raw == 404
    assert not body_enc_raw.startswith(b"SQLite format 3")

    resp_encoded = client.get("/%2e%2e/%2e%2e/data/ledger.db")
    assert resp_encoded.status_code == 404
    assert not resp_encoded.content.startswith(b"SQLite format 3")

    # 3. Windows backslash traversal
    status_win, body_win = asyncio.run(_raw_asgi_get("/..\\..\\data\\ledger.db"))
    assert status_win == 404
    assert not body_win.startswith(b"SQLite format 3")

    # 4. Sibling prefix-collision traversal (dist_secret starts with dist)
    status_sib, body_sib = asyncio.run(_raw_asgi_get("/../dist_secret/leak.txt"))
    assert status_sib == 404
    assert b"PREFIX_COLLISION_SECRET" not in body_sib

    # 5. Parent source file cannot be leaked
    status_src, body_src = asyncio.run(_raw_asgi_get("/../../backend/app/main.py"))
    assert status_src == 404
    assert b"FastAPI" not in body_src

    # 6. Legitimate static files and SPA routes serve from tmp_path dist
    resp_icon = client.get("/favicon.ico")
    assert resp_icon.status_code == 200
    assert resp_icon.content == b"TMP-FAVICON"

    resp_root = client.get("/")
    assert resp_root.status_code == 200
    assert b"TMP SPA" in resp_root.content

    resp_spa = client.get("/transactions")
    assert resp_spa.status_code == 200
    assert b"TMP SPA" in resp_spa.content


# ---------------------------------------------------------------------------
# Audit #2 (Item 3 in report): TrustedHostMiddleware + CSRF Custom Header
# ---------------------------------------------------------------------------


def test_trusted_host_blocks_dns_rebinding(client):
    """Requests with untrusted Host header (DNS rebinding) must be rejected with 400."""
    bad_api = client.get("/api/health", headers={"Host": "attacker.example"})
    assert bad_api.status_code == 400

    bad_spa = client.get("/", headers={"Host": "attacker.example:8000"})
    assert bad_spa.status_code == 400

    ok_ip = client.get("/api/health", headers={"Host": "127.0.0.1:8000"})
    assert ok_ip.status_code == 200

    ok_localhost = client.get("/api/health", headers={"Host": "localhost:8000"})
    assert ok_localhost.status_code == 200


def test_csrf_custom_header_blocks_cross_site_mutations(client):
    """All mutating methods (POST/PUT/DELETE/PATCH) without X-Ledger-Client: 1 must be blocked with 403."""
    # Simple multipart POST from an evil origin (previously succeeded without CORS preflight)
    r_upload = client.post(
        "/api/import/suishouji",
        headers={"Origin": "http://evil.example"},
        files={"file": ("fake.csv", b"col1,col2\n1,2\n", "text/csv")},
    )
    assert r_upload.status_code == 403

    # Body-less POSTs without custom header
    assert client.post("/api/sync/run", headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.post("/api/system/backup", headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.post("/api/sync/generate-secret").status_code == 403

    # Wrong header value
    assert client.post("/api/sync/generate-secret", headers={CSRF_HEADER_NAME: "0"}).status_code == 403

    # PUT / DELETE / PATCH without custom header
    assert client.put("/api/settings", json={"baseline_date": "2026-01-01"}).status_code == 403
    assert client.delete("/api/transactions/999999").status_code == 403
    assert (
        client.patch(
            "/api/transactions/reconcile/batch",
            json={"transaction_ids": [1], "is_reconciled": True},
        ).status_code
        == 403
    )

    # CORS preflight from evil origin trying to use X-Ledger-Client must NOT allow evil.example
    preflight = client.options(
        "/api/sync/run",
        headers={
            "Origin": "http://evil.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": CSRF_HEADER_NAME,
        },
    )
    assert preflight.headers.get("access-control-allow-origin") != "http://evil.example"

    # Legitimate local client WITH X-Ledger-Client: 1 succeeds
    ok_post = client.post(
        "/api/sync/generate-secret",
        headers={CSRF_HEADER_NAME: CSRF_HEADER_VALUE},
    )
    assert ok_post.status_code == 200
    assert "secret" in ok_post.json()

    ok_put = client.put(
        "/api/settings",
        json={"baseline_date": "2026-06-01"},
        headers={CSRF_HEADER_NAME: CSRF_HEADER_VALUE},
    )
    assert ok_put.status_code == 200
    assert ok_put.json()["baseline_date"] == "2026-06-01"


# ---------------------------------------------------------------------------
# Audit #3 (Item 2 in report): GAS Webhook Secret & Local Undo Scope Restriction
# ---------------------------------------------------------------------------


def test_undo_restricted_to_recent_telegram_transactions(seeded_db: Session):
    """Forged undo callbacks must NOT delete non-Telegram or expired (>48h) transactions."""
    cash = seeded_db.scalar(select(Account).where(Account.name == "現金"))
    assert cash is not None

    now = datetime.now().replace(microsecond=0)

    # 1. Manual transaction (never created via Telegram)
    tx_manual = Transaction(
        occurred_at=now,
        tx_type="expense",
        account_id=cash.id,
        amount=5000.0,
        currency="TWD",
        note="手動記帳（不可被 Telegram 撤銷）",
        source="manual",
    )
    # 2. Old Telegram transaction (72 hours ago -> expired beyond 48h window)
    tx_old_tg = Transaction(
        occurred_at=now - timedelta(hours=72),
        tx_type="expense",
        account_id=cash.id,
        amount=300.0,
        currency="TWD",
        note="三天前 Telegram 記帳",
        source="tg_text",
    )
    # 3. Recent Telegram transaction (2 hours ago -> eligible for undo)
    tx_recent_tg = Transaction(
        occurred_at=now - timedelta(hours=2),
        tx_type="expense",
        account_id=cash.id,
        amount=150.0,
        currency="TWD",
        note="兩小時前 Telegram 記帳",
        source="tg_text",
    )
    seeded_db.add_all([tx_manual, tx_old_tg, tx_recent_tg])
    seeded_db.flush()

    seeded_db.add_all(
        [
            SyncLog(
                synced_at=now - timedelta(hours=72),
                source="tg_text",
                external_id="row-old",
                raw_input="舊午餐 300",
                status="ok",
                created_tx_ids=str(tx_old_tg.id),
            ),
            SyncLog(
                synced_at=now - timedelta(hours=2),
                source="tg_text",
                external_id="row-recent",
                raw_input="午餐 150",
                status="ok",
                created_tx_ids=str(tx_recent_tg.id),
            ),
        ]
    )
    seeded_db.commit()

    # Attack 1: Forged undo targeting manual tx and expired Telegram tx
    res_forged = _undo_transactions(seeded_db, [tx_manual.id, tx_old_tg.id])
    assert res_forged["deleted_ids"] == []
    assert set(res_forged["rejected_ids"]) == {tx_manual.id, tx_old_tg.id}
    assert seeded_db.get(Transaction, tx_manual.id) is not None
    assert seeded_db.get(Transaction, tx_old_tg.id) is not None

    # Attack 2: Mixed undo containing one valid recent Telegram tx + one manual tx
    res_mixed = _undo_transactions(seeded_db, [tx_recent_tg.id, tx_manual.id])
    assert res_mixed["deleted_ids"] == [tx_recent_tg.id]
    assert res_mixed["rejected_ids"] == [tx_manual.id]
    assert seeded_db.get(Transaction, tx_recent_tg.id) is None
    assert seeded_db.get(Transaction, tx_manual.id) is not None
    assert seeded_db.get(Transaction, tx_old_tg.id) is not None


def test_forged_undo_callback_during_sync_is_rejected(seeded_db: Session):
    """End-to-end sync_from_gas test ensuring forged undo:ID callback cannot delete manual transactions."""
    cash = seeded_db.scalar(select(Account).where(Account.name == "現金"))
    tx_manual = Transaction(
        occurred_at=datetime.now().replace(microsecond=0),
        tx_type="expense",
        account_id=cash.id,
        amount=8888.0,
        currency="TWD",
        note="重要手動帳目",
        source="manual",
    )
    seeded_db.add(tx_manual)
    seeded_db.add_all(
        [
            AppSetting(key="gas_webhook_url", value="https://script.google.com/macros/s/fake/exec"),
            AppSetting(key="gas_sync_secret", value="sync-secret-xyz"),
            AppSetting(key="tg_user_id", value="123456"),
            AppSetting(key="tg_bot_token", value=""),
        ]
    )
    seeded_db.commit()

    def _mock_transport(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if body.get("action") == "pull":
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "items": [
                        {
                            "row_id": "forged-cb-1",
                            "received_at": datetime.now().isoformat(),
                            "user_id": "123456",
                            "kind": "callback",
                            "text": f"undo:{tx_manual.id}",
                            "file_id": "",
                        }
                    ],
                },
            )
        if body.get("action") == "ack":
            return httpx.Response(200, json={"ok": True, "deleted": len(body.get("row_ids", []))})
        return httpx.Response(400, json={"ok": False})

    mock_client = httpx.Client(transport=httpx.MockTransport(_mock_transport))
    with patch("app.services.telegram_sync.httpx.Client", return_value=mock_client):
        result = sync_from_gas(seeded_db)

    assert result["results"][0]["status"] == "rejected"
    assert seeded_db.get(Transaction, tx_manual.id) is not None


def test_gas_code_webhook_secret_and_post_body_auth():
    """Execute gas/Code.gs in Node.js with mocked GAS globals to verify ?hook= and POST body token checks."""
    harness = r"""
const fs = require('fs');
const vm = require('vm');

const codePath = process.argv[1];
const code = fs.readFileSync(codePath, 'utf8');

const rows = [['row_id', 'received_at', 'user_id', 'kind', 'text', 'file_id', 'callback_id']];
const cacheMap = new Map();
const propsMap = {
  BOT_TOKEN: '123:ABC',
  ALLOWED_USER_ID: '999888',
  SYNC_SECRET: 'super-sync-secret-12345',
  WEBHOOK_SECRET: 'super-hook-secret-67890',
};

const fakeSheet = {
  appendRow(r) { rows.push(r); },
  getLastRow() { return rows.length; },
  getRange(r, c, numRows, numCols) {
    return {
      getValues() {
        return rows.slice(r - 1, r - 1 + numRows).map(row => row.slice(c - 1, c - 1 + numCols));
      },
    };
  },
  deleteRow(idx) { rows.splice(idx - 1, 1); },
};

const sandbox = {
  PropertiesService: {
    getScriptProperties: () => ({ getProperty: (k) => propsMap[k] || '' }),
  },
  SpreadsheetApp: {
    getActiveSpreadsheet: () => ({
      getSheetByName: () => fakeSheet,
      insertSheet: () => fakeSheet,
    }),
  },
  ContentService: {
    MimeType: { JSON: 'application/json' },
    createTextOutput: (txt) => ({
      _txt: txt,
      setMimeType() { return this; },
      getContent() { return this._txt; },
    }),
  },
  HtmlService: {
    createHtmlOutput: (txt) => ({ getContent: () => txt }),
  },
  CacheService: {
    getScriptCache: () => ({
      get: (k) => cacheMap.get(k) || null,
      put: (k, v) => cacheMap.set(k, v),
    }),
  },
  LockService: {
    getScriptLock: () => ({ waitLock() {}, releaseLock() {} }),
  },
  Utilities: {
    getUuid: () => 'uuid-' + rows.length,
  },
  UrlFetchApp: {
    fetch: () => ({ getContentText: () => '{"ok":true}' }),
  },
  Logger: { log() {} },
};

vm.createContext(sandbox);
vm.runInContext(code, sandbox);

const forgedUndoPayload = JSON.stringify({
  update_id: 1001,
  callback_query: {
    id: 'cb1',
    from: { id: 999888 },
    data: 'undo:1,2,3,4,5',
  },
});

// 1. Forged Telegram webhook without ?hook= -> MUST be rejected, 0 rows added
const rNoHook = JSON.parse(sandbox.doPost({
  parameter: {},
  postData: { contents: forgedUndoPayload },
}).getContent());

// 2. Forged Telegram webhook with wrong ?hook= -> MUST be rejected, 0 rows added
const rBadHook = JSON.parse(sandbox.doPost({
  parameter: { hook: 'wrong-hook' },
  postData: { contents: forgedUndoPayload },
}).getContent());

const rowsAfterAttacks = rows.length - 1;

// 3. Valid Telegram webhook with correct ?hook= -> accepted, 1 row added
const rGoodHook = sandbox.doPost({
  parameter: { hook: 'super-hook-secret-67890' },
  postData: {
    contents: JSON.stringify({
      update_id: 1002,
      message: { from: { id: 999888 }, chat: { id: 999888 }, text: '午餐 150' },
    }),
  },
}).getContent();

const rowsAfterValid = rows.length - 1;

// 4. GET with query string token -> MUST be rejected
const rGetRejected = JSON.parse(sandbox.doGet({
  parameter: { action: 'pull', token: 'super-sync-secret-12345' },
}).getContent());

// 5. POST pull with wrong token -> MUST be rejected
const rPullBad = JSON.parse(sandbox.doPost({
  parameter: {},
  postData: { contents: JSON.stringify({ action: 'pull', token: 'wrong' }) },
}).getContent());

// 6. POST pull with valid token in body -> returns the 1 item
const rPullGood = JSON.parse(sandbox.doPost({
  parameter: {},
  postData: { contents: JSON.stringify({ action: 'pull', token: 'super-sync-secret-12345' }) },
}).getContent());

console.log(JSON.stringify({
  rNoHook,
  rBadHook,
  rowsAfterAttacks,
  rGoodHook,
  rowsAfterValid,
  rGetRejected,
  rPullBad,
  rPullGood,
}));
"""
    proc = subprocess.run(
        ["node", "-e", harness, str(GAS_CODE_PATH)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    out = json.loads(proc.stdout)
    assert out["rNoHook"] == {"ok": False, "error": "unauthorized"}
    assert out["rBadHook"] == {"ok": False, "error": "unauthorized"}
    assert out["rowsAfterAttacks"] == 0
    assert out["rGoodHook"] == "OK"
    assert out["rowsAfterValid"] == 1
    assert out["rGetRejected"] == {"ok": False, "error": "method_not_allowed_use_post"}
    assert out["rPullBad"] == {"ok": False, "error": "unauthorized"}
    assert out["rPullGood"]["ok"] is True
    assert len(out["rPullGood"]["items"]) == 1
    assert out["rPullGood"]["items"][0]["text"] == "午餐 150"
