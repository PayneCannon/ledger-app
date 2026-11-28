"""Zero-cost local smart text parser trained dynamically on the user's 10-year SQLite ledger history."""
import re
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Account, AdvanceItem, Category, Transaction
from app.routers.accounts import cash_count_reconcile
from app.schemas import CashCountRequest

# Built-in Taiwan account aliases (case-insensitive)
ACCOUNT_ALIASES: dict[str, str] = {
    "現金": "現金",
    "cash": "現金",
    "玉山": "玉山銀行",
    "玉山銀行": "玉山銀行",
    "國旅": "聯邦國旅卡",
    "國旅卡": "聯邦國旅卡",
    "聯邦": "聯邦國旅卡",
    "聯邦國旅卡": "聯邦國旅卡",
    "momo": "MOMO卡",
    "momo卡": "MOMO卡",
    "元大": "元大鑽金卡",
    "鑽金": "元大鑽金卡",
    "鑽金卡": "元大鑽金卡",
    "line": "line pay",
    "linepay": "line pay",
    "line pay": "line pay",
    "街口": "街口支付",
    "街口支付": "街口支付",
    "郵局": "郵局",
    "台灣銀行": "台灣銀行",
    "台銀": "台灣銀行",
    "悠遊卡": "悠遊卡",
    "學生證": "學生證悠遊卡",
    "一卡通": "一卡通",
    "全聯儲值": "全聯儲值",
    "星展": "星展信用卡",
    "華南": "華南信用卡",
    "股票": "股票帳戶",
    "股票帳戶": "股票帳戶",
    "美金": "美金現金口袋",
    "人民幣": "人民幣現金",
    "支付寶": "支付寶",
    "微信": "微信錢包",
    "中國銀行": "中國銀行",
    "日幣": "日幣現金",
}

# Curated Taiwan everyday keywords -> preferred category child name
BUILTIN_CATEGORY_KEYWORDS: dict[str, tuple[str, str]] = {
    # (keyword -> (tx_type, category_name))
    "早餐": ("expense", "早午晚餐"),
    "午餐": ("expense", "早午晚餐"),
    "晚餐": ("expense", "早午晚餐"),
    "宵夜": ("expense", "早午晚餐"),
    "便當": ("expense", "早午晚餐"),
    "聚餐": ("expense", "早午晚餐"),
    "麥當勞": ("expense", "早午晚餐"),
    "摩斯": ("expense", "早午晚餐"),
    "火鍋": ("expense", "早午晚餐"),
    "拉麵": ("expense", "早午晚餐"),
    "牛肉麵": ("expense", "早午晚餐"),
    "水餃": ("expense", "早午晚餐"),
    "飯糰": ("expense", "早午晚餐"),
    "咖啡": ("expense", "酒水飲料"),
    "星巴克": ("expense", "酒水飲料"),
    "路易莎": ("expense", "酒水飲料"),
    "拿鐵": ("expense", "酒水飲料"),
    "美式": ("expense", "酒水飲料"),
    "奶茶": ("expense", "酒水飲料"),
    "綠茶": ("expense", "酒水飲料"),
    "紅茶": ("expense", "酒水飲料"),
    "飲料": ("expense", "酒水飲料"),
    "手搖": ("expense", "酒水飲料"),
    "五十嵐": ("expense", "酒水飲料"),
    "清心": ("expense", "酒水飲料"),
    "迷客夏": ("expense", "酒水飲料"),
    "茶": ("expense", "酒水飲料"),
    "零食": ("expense", "零食點心"),
    "點心": ("expense", "零食點心"),
    "麵包": ("expense", "零食點心"),
    "蛋糕": ("expense", "零食點心"),
    "餅乾": ("expense", "零食點心"),
    "洋芋片": ("expense", "零食點心"),
    "霜淇淋": ("expense", "零食點心"),
    "冰": ("expense", "零食點心"),
    "水果": ("expense", "水果食材"),
    "蔬菜": ("expense", "水果食材"),
    "牛奶": ("expense", "水果食材"),
    "鮮乳": ("expense", "水果食材"),
    "雞蛋": ("expense", "水果食材"),
    "加油": ("expense", "油錢"),
    "中油": ("expense", "油錢"),
    "油錢": ("expense", "油錢"),
    "95無鉛": ("expense", "油錢"),
    "92無鉛": ("expense", "油錢"),
    "停車": ("expense", "停車費"),
    "高鐵": ("expense", "高鐵"),
    "捷運": ("expense", "公共交通"),
    "台鐵": ("expense", "公共交通"),
    "火車": ("expense", "公共交通"),
    "公車": ("expense", "公共交通"),
    "計程車": ("expense", "計程車租車"),
    "uber": ("expense", "計程車租車"),
    "全聯": ("expense", "日常用品"),
    "家樂福": ("expense", "日常用品"),
    "寶雅": ("expense", "日常用品"),
    "屈臣氏": ("expense", "日常用品"),
    "康是美": ("expense", "日常用品"),
    "衛生紙": ("expense", "日常用品"),
    "洗髮": ("expense", "日常用品"),
    "沐浴": ("expense", "日常用品"),
    "文具": ("expense", "文具用品"),
    "書": ("expense", "書報雜誌"),
    "博客來": ("expense", "書報雜誌"),
    "誠品": ("expense", "書報雜誌"),
    "教具": ("expense", "教具材料"),
    "材料": ("expense", "教具材料"),
    "掛號": ("expense", "藥品費"),
    "診所": ("expense", "藥品費"),
    "藥局": ("expense", "藥品費"),
    "看病": ("expense", "藥品費"),
    "電影": ("expense", "影視娛樂"),
    "netflix": ("expense", "影視娛樂"),
    "皮克敏": ("expense", "音樂遊戲"),
    "steam": ("expense", "音樂遊戲"),
    "遊戲": ("expense", "音樂遊戲"),
    "運動": ("expense", "運動健身"),
    "健身": ("expense", "運動健身"),
    "手機費": ("expense", "手機費"),
    "電信": ("expense", "手機費"),
    "水電": ("expense", "水電瓦斯"),
    "電費": ("expense", "水電瓦斯"),
    "家用": ("expense", "每月家用"),
    "薪水": ("income", "工資獎金"),
    "工資": ("income", "工資獎金"),
    "獎金": ("income", "工資獎金"),
    "鐘點": ("income", "鐘點收入"),
    "講師": ("income", "講師鐘點"),
    "稿費": ("income", "稿費比賽獎金"),
    "利息": ("income", "利息"),
    "股利": ("income", "股票獲利"),
    "配息": ("income", "股票獲利"),
    "回饋": ("income", "信用卡現金回饋"),
}

_VOCAB_CACHE: dict[str, Any] = {"loaded": False, "token_to_cat": {}, "count": 0}


def build_history_vocab(db: Session, force: bool = False) -> dict[tuple[str, str], int]:
    """Learn keyword -> category_id frequencies directly from the user's 10-year SQLite history."""
    if _VOCAB_CACHE["loaded"] and not force:
        return _VOCAB_CACHE["token_to_cat"]

    counts: dict[tuple[str, str], Counter[int]] = defaultdict(Counter)
    rows = db.execute(
        select(Transaction.tx_type, Transaction.category_id, Transaction.note, Transaction.merchant)
        .where(
            Transaction.tx_type.in_(["expense", "income"]),
            Transaction.category_id.is_not(None),
        )
    ).all()

    for tx_type, cat_id, note, merchant in rows:
        combined = f"{note or ''} {merchant or ''}".strip().lower()
        if not combined:
            continue
        # Extract meaningful CJK words (2+ chars) and alphanumeric words (2+ chars)
        tokens = set(re.findall(r"[\u4e00-\u9fff]{2,8}|[a-z0-9]{2,16}", combined))
        for tok in tokens:
            counts[(tx_type, tok)][cat_id] += 1

    best_map: dict[tuple[str, str], int] = {}
    for key, counter in counts.items():
        cat_id, freq = counter.most_common(1)[0]
        if freq >= 1:
            best_map[key] = cat_id

    _VOCAB_CACHE["loaded"] = True
    _VOCAB_CACHE["token_to_cat"] = best_map
    _VOCAB_CACHE["count"] = len(best_map)
    return best_map


def _load_accounts(db: Session) -> dict[str, Account]:
    accs = list(db.scalars(select(Account)).all())
    return {a.name: a for a in accs}


def _load_categories(db: Session) -> list[Category]:
    return list(db.scalars(select(Category)).all())


def match_account(token: str, accounts_by_name: dict[str, Account]) -> Optional[Account]:
    raw = token.strip()
    if not raw:
        return None
    low = raw.lower()
    if raw in accounts_by_name:
        return accounts_by_name[raw]
    if low in ACCOUNT_ALIASES:
        canonical = ACCOUNT_ALIASES[low]
        if canonical in accounts_by_name:
            return accounts_by_name[canonical]
    for name, acc in accounts_by_name.items():
        if low == name.lower():
            return acc
    return None


def suggest_category_for_text(
    db: Session,
    text: str,
    tx_type: str = "expense",
) -> Optional[Category]:
    cats = _load_categories(db)
    cats_of_type = [c for c in cats if c.tx_type == tx_type and not c.is_advance_related]
    cat_by_id = {c.id: c for c in cats_of_type}
    cat_by_name = {c.name: c for c in cats_of_type}

    low = text.lower()

    # 1. Exact category name match in text
    for c in sorted(cats_of_type, key=lambda x: len(x.name), reverse=True):
        if c.name.lower() in low:
            return c

    # 2. Learned 10-year history exact phrase / token match (prefer longer tokens)
    vocab = build_history_vocab(db)
    tokens = sorted(
        set(re.findall(r"[\u4e00-\u9fff]{2,8}|[a-z0-9]{2,16}", low)),
        key=len,
        reverse=True,
    )
    for tok in tokens:
        cid = vocab.get((tx_type, tok))
        if cid and cid in cat_by_id:
            return cat_by_id[cid]

    # 3. Built-in Taiwan everyday keyword match
    for kw, (kw_type, cat_name) in sorted(
        BUILTIN_CATEGORY_KEYWORDS.items(), key=lambda kv: len(kv[0]), reverse=True
    ):
        if kw_type == tx_type and kw in low and cat_name in cat_by_name:
            return cat_by_name[cat_name]

    # 4. Fallback default category
    fallback_name = "其他支出" if tx_type == "expense" else "意外收入"
    if fallback_name in cat_by_name:
        return cat_by_name[fallback_name]
    return cats_of_type[0] if cats_of_type else None


def parse_quick_message(db: Session, raw_text: str, occurred_at: Optional[datetime] = None) -> dict[str, Any]:
    """Parse a Telegram/Web quick-entry text into a structured preview action."""
    text = raw_text.strip()
    if not text:
        raise ValueError("輸入內容不可為空")

    when = (occurred_at or datetime.now()).replace(microsecond=0)
    accounts_by_name = _load_accounts(db)
    default_cash = accounts_by_name.get("現金") or next(iter(accounts_by_name.values()), None)
    if not default_cash:
        raise ValueError("資料庫尚無任何帳戶")

    # 1. Cash count command: /cash 1350 [note] or 盤點 1350 [note]
    m_cash = re.match(r"^(?:/cash|盤點|現金盤點)\s+(-?\d+(?:\.\d+)?)\s*(.*)$", text, re.IGNORECASE)
    if m_cash:
        actual = float(m_cash.group(1))
        note = m_cash.group(2).strip()
        return {
            "action": "cash_count",
            "occurred_at": when.isoformat(),
            "account_id": default_cash.id,
            "account_name": default_cash.name,
            "actual_balance": actual,
            "note": note or "Telegram 現金盤點",
            "preview": f"現金盤點校正：{default_cash.name} 實盤 {actual:,.0f}",
        }

    # 2. ATM withdrawal: 領錢 5000 玉山
    m_atm = re.match(r"^(?:領錢|提款|領現)\s+(\d+(?:\.\d+)?)\s*(.*)$", text)
    if m_atm:
        amt = float(m_atm.group(1))
        rest = m_atm.group(2).strip().split()
        from_acc = None
        note_parts = []
        for tok in rest:
            acc = match_account(tok, accounts_by_name)
            if acc and from_acc is None:
                from_acc = acc
            else:
                note_parts.append(tok)
        if from_acc is None:
            from_acc = accounts_by_name.get("玉山銀行") or default_cash
        return {
            "action": "transfer",
            "occurred_at": when.isoformat(),
            "account_id": from_acc.id,
            "account_name": from_acc.name,
            "to_account_id": default_cash.id,
            "to_account_name": default_cash.name,
            "amount": amt,
            "currency": from_acc.currency,
            "to_amount": amt,
            "to_currency": default_cash.currency,
            "note": " ".join(note_parts) or "ATM 領現",
            "preview": f"領錢轉帳：{from_acc.name} → {default_cash.name} NT${amt:,.0f}",
        }

    # 3. Transfer: 轉帳 17088 玉山 國旅 [note] or 換匯 32000 玉山 1000 美金
    m_tr = re.match(r"^(?:轉帳|转账|換匯|换汇)\s+(.+)$", text)
    if m_tr:
        tokens = m_tr.group(1).strip().split()
        nums: list[float] = []
        accs: list[Account] = []
        note_parts: list[str] = []
        for tok in tokens:
            if re.fullmatch(r"\d+(?:\.\d+)?", tok):
                nums.append(float(tok))
                continue
            acc = match_account(tok, accounts_by_name)
            if acc and len(accs) < 2:
                accs.append(acc)
            else:
                note_parts.append(tok)
        if not nums or len(accs) < 2:
            raise ValueError("轉帳格式範例：「轉帳 17088 玉山 國旅」或「換匯 32000 玉山 1000 美金」")
        from_acc, to_acc = accs[0], accs[1]
        out_amt = nums[0]
        in_amt = nums[1] if len(nums) >= 2 else (out_amt if from_acc.currency == to_acc.currency else None)
        fx_rate = round(out_amt / in_amt, 4) if (in_amt and from_acc.currency != to_acc.currency and in_amt > 0) else None
        return {
            "action": "transfer",
            "occurred_at": when.isoformat(),
            "account_id": from_acc.id,
            "account_name": from_acc.name,
            "to_account_id": to_acc.id,
            "to_account_name": to_acc.name,
            "amount": out_amt,
            "currency": from_acc.currency,
            "to_amount": in_amt,
            "to_currency": to_acc.currency,
            "fx_rate": fx_rate,
            "note": " ".join(note_parts) or None,
            "preview": f"轉帳：{from_acc.name} ({out_amt:,.0f} {from_acc.currency}) → {to_acc.name}"
            + (f" ({in_amt:,.2f} {to_acc.currency})" if in_amt is not None and from_acc.currency != to_acc.currency else ""),
        }

    # 4. Split advance expense: e.g. 聚餐 1200 國旅 自己300 墊小明450 小華450
    if ("自己" in text and "墊" in text) or re.search(r"墊[\u4e00-\u9fffA-Za-z]+\d+", text):
        # Extract split clauses: 自己300, 墊小明450, 小華450
        self_match = re.search(r"自己\s*(\d+(?:\.\d+)?)", text)
        self_amt = float(self_match.group(1)) if self_match else None
        cleaned = re.sub(r"自己\s*\d+(?:\.\d+)?", "", text)

        # Find first "墊..." onward as advance segment
        adv_pos = cleaned.find("墊")
        head_part = cleaned[:adv_pos].strip()
        adv_part = cleaned[adv_pos:].strip()

        # Parse head: description, total amount, optional account
        head_tokens = head_part.split()
        total_amt: Optional[float] = None
        paid_acc: Optional[Account] = None
        desc_parts: list[str] = []
        for tok in head_tokens:
            if total_amt is None and re.fullmatch(r"\d+(?:\.\d+)?", tok):
                total_amt = float(tok)
                continue
            acc = match_account(tok, accounts_by_name)
            if acc and paid_acc is None:
                paid_acc = acc
            else:
                desc_parts.append(tok)
        paid_acc = paid_acc or default_cash

        # Parse advance pairs like "墊小明450 小華450" or "墊學校 450"
        adv_tokens = adv_part.replace("墊", " ").split()
        splits: list[dict[str, Any]] = []
        i = 0
        while i < len(adv_tokens):
            tok = adv_tokens[i]
            m_pair = re.fullmatch(r"([^\d]+)(\d+(?:\.\d+)?)", tok)
            if m_pair:
                who = m_pair.group(1).strip()
                val = float(m_pair.group(2))
                splits.append(
                    {"counterparty_group": who, "counterparty_name": who, "amount": val}
                )
                i += 1
            elif i + 1 < len(adv_tokens) and re.fullmatch(r"\d+(?:\.\d+)?", adv_tokens[i + 1]):
                who = tok.strip()
                val = float(adv_tokens[i + 1])
                splits.append(
                    {"counterparty_group": who, "counterparty_name": who, "amount": val}
                )
                i += 2
            else:
                # Could be trailing account token
                acc = match_account(tok, accounts_by_name)
                if acc:
                    paid_acc = acc
                i += 1

        if splits:
            adv_sum = sum(s["amount"] for s in splits)
            if total_amt is None:
                total_amt = adv_sum + (self_amt or 0.0)
            if self_amt is None:
                self_amt = round(total_amt - adv_sum, 2)
            if self_amt < -0.01:
                raise ValueError(f"拆帳總額({adv_sum:,.0f})大於消費總額({total_amt:,.0f})")

            desc = " ".join(desc_parts) or "拆帳消費"
            cat = suggest_category_for_text(db, desc, "expense")
            split_desc = "、".join(f"{s['counterparty_name']}:{s['amount']:,.0f}" for s in splits)
            return {
                "action": "split_expense",
                "occurred_at": when.isoformat(),
                "account_id": paid_acc.id,
                "account_name": paid_acc.name,
                "category_id": cat.id if cat else None,
                "category_label": f"{cat.parent_name}/{cat.name}" if cat else "未分類",
                "total_amount": round(total_amt, 2),
                "personal_amount": round(self_amt, 2),
                "currency": paid_acc.currency,
                "splits": splits,
                "note": desc,
                "preview": f"代墊拆帳（{paid_acc.name} 共{total_amt:,.0f}）：自付 {self_amt:,.0f}（{cat.name if cat else '未分類'}）＋ 代墊 [{split_desc}]",
            }

    # 5. Simple full advance: 墊學校 文具 420 現金 / 代墊 學校 文具 420
    m_adv = re.match(r"^(?:代墊|墊)\s*([^\s\d]+)\s+(.+)$", text)
    if m_adv:
        group = m_adv.group(1).strip()
        rest_tokens = m_adv.group(2).strip().split()
        amt: Optional[float] = None
        paid_acc: Optional[Account] = None
        note_parts: list[str] = []
        for tok in rest_tokens:
            if amt is None and re.fullmatch(r"\d+(?:\.\d+)?", tok):
                amt = float(tok)
                continue
            acc = match_account(tok, accounts_by_name)
            if acc and paid_acc is None:
                paid_acc = acc
            else:
                note_parts.append(tok)
        if amt is None:
            raise ValueError("代墊格式範例：「墊學校 文具 420 現金」")
        paid_acc = paid_acc or default_cash
        note_txt = " ".join(note_parts) or f"代墊 {group}"
        return {
            "action": "advance",
            "occurred_at": when.isoformat(),
            "account_id": paid_acc.id,
            "account_name": paid_acc.name,
            "counterparty_group": group,
            "counterparty_name": group,
            "amount": amt,
            "currency": paid_acc.currency,
            "note": note_txt,
            "preview": f"代墊款：{group} {amt:,.0f}（{paid_acc.name} 墊付 · {note_txt}）",
        }

    # 6. Income or Expense: [收入|+] <desc/cat> <amount> [account]
    tx_type = "expense"
    body = text
    if re.match(r"^(?:收入|\+)\s*", body):
        tx_type = "income"
        body = re.sub(r"^(?:收入|\+)\s*", "", body).strip()

    # Handle glued "line pay" before tokenizing
    body_norm = re.sub(r"line\s+pay", "linepay", body, flags=re.IGNORECASE)
    tokens = body_norm.split()

    amt_val: Optional[float] = None
    chosen_acc: Optional[Account] = None
    desc_tokens: list[str] = []

    for tok in tokens:
        # Support trailing or standalone number (including negative for refunds)
        if amt_val is None and re.fullmatch(r"-?\d+(?:\.\d+)?", tok):
            amt_val = float(tok)
            continue
        # Support glued text+number like "午餐150"
        m_glued = re.fullmatch(r"([^\d-]+)(-?\d+(?:\.\d+)?)", tok)
        if amt_val is None and m_glued:
            desc_tokens.append(m_glued.group(1))
            amt_val = float(m_glued.group(2))
            continue
        acc = match_account(tok, accounts_by_name)
        if acc and chosen_acc is None:
            chosen_acc = acc
        else:
            desc_tokens.append(tok)

    if amt_val is None:
        raise ValueError("找不到金額數字。範例：「午餐 150」、「全聯 520 國旅」、「領錢 5000 玉山」")

    chosen_acc = chosen_acc or default_cash
    note_str = " ".join(desc_tokens).strip()
    cat = suggest_category_for_text(db, note_str, tx_type)

    type_zh = "收入" if tx_type == "income" else "支出"
    return {
        "action": tx_type,
        "occurred_at": when.isoformat(),
        "account_id": chosen_acc.id,
        "account_name": chosen_acc.name,
        "category_id": cat.id if cat else None,
        "category_label": f"{cat.parent_name}/{cat.name}" if cat else "未分類",
        "amount": round(amt_val, 2),
        "currency": chosen_acc.currency,
        "note": note_str or (cat.name if cat else ""),
        "preview": f"{type_zh}：{cat.parent_name + '/' + cat.name if cat else '未分類'} {amt_val:,.0f} {chosen_acc.currency}（{chosen_acc.name}）{(' · ' + note_str) if note_str else ''}",
    }


def _get_or_create_advance_account(db: Session) -> Account:
    acc = db.scalar(select(Account).where(Account.name == "借出代墊"))
    if acc is None:
        acc = Account(
            name="借出代墊",
            account_type="advance_receivable",
            currency="TWD",
            opening_balance=0.0,
            is_active=True,
            sort_order=60,
        )
        db.add(acc)
        db.flush()
    return acc


def commit_parsed_action(db: Session, parsed: dict[str, Any], source: str = "telegram") -> dict[str, Any]:
    """Commit a parsed quick-entry action to SQLite and return created transaction IDs & summary."""
    action = parsed["action"]
    when = datetime.fromisoformat(parsed["occurred_at"])
    created_ids: list[int] = []

    if action == "cash_count":
        res = cash_count_reconcile(
            parsed["account_id"],
            CashCountRequest(
                actual_balance=parsed["actual_balance"],
                counted_at=when,
                note=parsed.get("note"),
            ),
            db,
        )
        if res.get("transaction_id"):
            created_ids.append(res["transaction_id"])
        return {"created_tx_ids": created_ids, "summary": res["message"]}

    if action in ("expense", "income"):
        tx = Transaction(
            occurred_at=when,
            tx_type=action,
            account_id=parsed["account_id"],
            category_id=parsed.get("category_id"),
            amount=parsed["amount"],
            currency=parsed.get("currency", "TWD"),
            invoice_no=parsed.get("invoice_no"),
            note=parsed.get("note"),
            source=source,
        )
        db.add(tx)
        db.commit()
        db.refresh(tx)
        created_ids.append(tx.id)
        return {"created_tx_ids": created_ids, "summary": parsed["preview"]}

    if action == "transfer":
        is_cross = parsed.get("currency") != parsed.get("to_currency")
        tx = Transaction(
            occurred_at=when,
            tx_type="transfer",
            account_id=parsed["account_id"],
            to_account_id=parsed["to_account_id"],
            amount=parsed["amount"],
            currency=parsed.get("currency", "TWD"),
            to_amount=parsed.get("to_amount"),
            to_currency=parsed.get("to_currency"),
            fx_rate=parsed.get("fx_rate"),
            is_cross_currency=is_cross,
            note=parsed.get("note"),
            source=source,
        )
        db.add(tx)
        db.commit()
        db.refresh(tx)
        created_ids.append(tx.id)
        return {"created_tx_ids": created_ids, "summary": parsed["preview"]}

    if action == "advance":
        adv_acc = _get_or_create_advance_account(db)
        tx = Transaction(
            occurred_at=when,
            tx_type="advance_out",
            account_id=parsed["account_id"],
            to_account_id=adv_acc.id,
            amount=parsed["amount"],
            currency=parsed.get("currency", "TWD"),
            to_amount=parsed["amount"],
            to_currency=adv_acc.currency,
            invoice_no=parsed.get("invoice_no"),
            note=f"[代墊:{parsed['counterparty_group']}] {parsed.get('note') or ''}".strip(),
            source=source,
        )
        db.add(tx)
        db.flush()
        created_ids.append(tx.id)
        db.add(
            AdvanceItem(
                source_tx_id=tx.id,
                occurred_at=when,
                counterparty_group=parsed["counterparty_group"],
                counterparty_name=parsed.get("counterparty_name") or parsed["counterparty_group"],
                amount=parsed["amount"],
                settled_amount=0.0,
                status="open",
                note=parsed.get("note"),
            )
        )
        db.commit()
        return {"created_tx_ids": created_ids, "summary": parsed["preview"]}

    if action == "split_expense":
        personal_amt = float(parsed.get("personal_amount", 0.0))
        if personal_amt > 0.01:
            ptx = Transaction(
                occurred_at=when,
                tx_type="expense",
                account_id=parsed["account_id"],
                category_id=parsed.get("category_id"),
                amount=personal_amt,
                currency=parsed.get("currency", "TWD"),
                note=f"{parsed.get('note') or ''}（拆帳自付）".strip(),
                source=source,
            )
            db.add(ptx)
            db.flush()
            created_ids.append(ptx.id)

        adv_acc = _get_or_create_advance_account(db)
        for sp in parsed["splits"]:
            atx = Transaction(
                occurred_at=when,
                tx_type="advance_out",
                account_id=parsed["account_id"],
                to_account_id=adv_acc.id,
                amount=sp["amount"],
                currency=parsed.get("currency", "TWD"),
                to_amount=sp["amount"],
                to_currency=adv_acc.currency,
                note=f"[代墊:{sp['counterparty_group']}/{sp['counterparty_name']}] {parsed.get('note') or ''}".strip(),
                source=source,
            )
            db.add(atx)
            db.flush()
            created_ids.append(atx.id)
            db.add(
                AdvanceItem(
                    source_tx_id=atx.id,
                    occurred_at=when,
                    counterparty_group=sp["counterparty_group"],
                    counterparty_name=sp["counterparty_name"],
                    amount=sp["amount"],
                    settled_amount=0.0,
                    status="open",
                    note=parsed.get("note"),
                )
            )
        db.commit()
        return {"created_tx_ids": created_ids, "summary": parsed["preview"]}

    raise ValueError(f"不支援的操作類型：{action}")
