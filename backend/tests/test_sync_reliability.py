"""Tests for sync idempotency (deduplication), error classification, POST body auth, and dynamic baseline date."""
import json
from datetime import date, datetime
from unittest.mock import patch

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_default_baseline_date
from app.models import AppSetting, SyncLog, Transaction
from app.services.telegram_sync import sync_from_gas


def _configure_sync(db: Session, bot_token: str = "123:BOTTOKEN") -> None:
    db.add_all(
        [
            AppSetting(key="gas_webhook_url", value="https://script.google.com/macros/s/demo/exec"),
            AppSetting(key="gas_sync_secret", value="secret-sync-token"),
            AppSetting(key="tg_user_id", value="555000"),
            AppSetting(key="tg_bot_token", value=bot_token),
        ]
    )
    db.commit()


def test_sync_deduplicates_row_id_after_ack_failure(seeded_db: Session):
    """If local commit succeeds but GAS ack fails, re-pulling the same row_id must NOT double-book."""
    _configure_sync(seeded_db)

    pending_item = {
        "row_id": "row-dup-001",
        "received_at": "2026-12-01T12:00:00Z",
        "user_id": "555000",
        "kind": "text",
        "text": "午餐 180",
        "file_id": "",
    }
    captured_requests: list[tuple[str, str, dict]] = []
    ack_calls = {"count": 0}

    def _transport(request: httpx.Request) -> httpx.Response:
        if "api.telegram.org" in str(request.url):
            return httpx.Response(200, json={"ok": True, "result": {}})
        # Assert secret is NEVER in URL query string
        assert "token=" not in str(request.url)
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append((request.method, str(request.url), body))
        if body["action"] == "pull":
            return httpx.Response(200, json={"ok": True, "items": [pending_item]})
        if body["action"] == "ack":
            ack_calls["count"] += 1
            if ack_calls["count"] == 1:
                # Simulate transient network failure during first ACK
                return httpx.Response(503, json={"ok": False, "error": "temporary"})
            return httpx.Response(200, json={"ok": True, "deleted": len(body["row_ids"])})
        return httpx.Response(400, json={"ok": False})

    # First run: commits transaction locally, then ack fails with 503
    client1 = httpx.Client(transport=httpx.MockTransport(_transport))
    with patch("app.services.telegram_sync.httpx.Client", return_value=client1):
        try:
            sync_from_gas(seeded_db)
            assert False, "Expected HTTPStatusError from failed first ack"
        except httpx.HTTPStatusError:
            pass

    txs_after_first = list(seeded_db.scalars(select(Transaction)).all())
    assert len(txs_after_first) == 1
    assert txs_after_first[0].amount == 180.0

    # Second run: GAS still returns the same row_id because first ack failed
    client2 = httpx.Client(transport=httpx.MockTransport(_transport))
    with patch("app.services.telegram_sync.httpx.Client", return_value=client2):
        res2 = sync_from_gas(seeded_db)

    # Must NOT create a duplicate transaction, and MUST ack the already-processed row_id
    txs_after_second = list(seeded_db.scalars(select(Transaction)).all())
    assert len(txs_after_second) == 1
    assert res2["results"][0]["status"] == "duplicate"
    assert res2["wiped"] == 1
    # Verify all GAS calls used POST with token in JSON body
    assert all(method == "POST" and body.get("token") == "secret-sync-token" for method, _, body in captured_requests)


def test_transient_error_retains_cloud_row_while_parse_error_acks(seeded_db: Session):
    """Transient network error during photo download must NOT ack the cloud row; permanent parse error MUST ack."""
    _configure_sync(seeded_db)

    items = [
        {
            "row_id": "row-photo-neterr",
            "received_at": datetime.now().isoformat(),
            "user_id": "555000",
            "kind": "photo",
            "text": "",
            "file_id": "AgACAgIAAxkBAAIB",
        },
        {
            "row_id": "row-text-parseerr",
            "received_at": datetime.now().isoformat(),
            "user_id": "555000",
            "kind": "text",
            "text": "這是一句沒有金額的文字",
            "file_id": "",
        },
    ]
    acked_row_ids: list[str] = []

    def _transport(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "getFile" in url:
            raise httpx.ConnectTimeout("Telegram getFile timed out")
        if "sendMessage" in url:
            return httpx.Response(200, json={"ok": True, "result": {}})
        body = json.loads(request.content.decode("utf-8"))
        if body["action"] == "pull":
            return httpx.Response(200, json={"ok": True, "items": items})
        if body["action"] == "ack":
            acked_row_ids.extend(body["row_ids"])
            return httpx.Response(200, json={"ok": True, "deleted": len(body["row_ids"])})
        return httpx.Response(400, json={"ok": False})

    mock_client = httpx.Client(transport=httpx.MockTransport(_transport))
    with patch("app.services.telegram_sync.httpx.Client", return_value=mock_client):
        res = sync_from_gas(seeded_db)

    status_by_row = {r["row_id"]: r["status"] for r in res["results"]}
    assert status_by_row["row-photo-neterr"] == "retry"
    assert status_by_row["row-text-parseerr"] == "error"

    # Transient photo error MUST NOT be acked; permanent parse error MUST be acked
    assert "row-photo-neterr" not in acked_row_ids
    assert "row-text-parseerr" in acked_row_ids

    # Verify SyncLog statuses match
    retry_log = seeded_db.scalar(select(SyncLog).where(SyncLog.external_id == "row-photo-neterr"))
    error_log = seeded_db.scalar(select(SyncLog).where(SyncLog.external_id == "row-text-parseerr"))
    assert retry_log is not None and retry_log.status == "retry"
    assert error_log is not None and error_log.status == "error"


def test_default_baseline_date_is_not_hardcoded(monkeypatch):
    """DEFAULT_BASELINE_DATE should default to the 1st of the current month and allow env override."""
    monkeypatch.delenv("LEDGER_BASELINE_DATE", raising=False)
    assert get_default_baseline_date() == date.today().replace(day=1).isoformat()

    monkeypatch.setenv("LEDGER_BASELINE_DATE", "2025-05-01")
    assert get_default_baseline_date() == "2025-05-01"


def test_windows_bat_scripts_have_crlf_no_bom_and_gitattributes():
    """Windows .bat scripts with UTF-8 must use CRLF without BOM and declare eol=crlf for GitHub ZIP downloads."""
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[2]
    gitattributes = repo_root / ".gitattributes"
    assert gitattributes.is_file(), ".gitattributes is required so GitHub Download ZIP exports CRLF .bat files"
    attr_text = gitattributes.read_text(encoding="utf-8")
    assert "*.bat text eol=crlf" in attr_text

    bat_files = sorted((repo_root / "scripts").glob("*.bat"))
    assert len(bat_files) > 0
    for bat in bat_files:
        raw = bat.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"{bat.name} must not have UTF-8 BOM"
        assert b"\r\n" in raw, f"{bat.name} must use CRLF line endings"
        assert b"\n" not in raw.replace(b"\r\n", b""), f"{bat.name} contains bare LF line endings"
