"""Generate a fully anonymized, realistic demo SQLite database for showcasing all features.

Usage:
    python seed_demo.py                           # writes to ../examples/demo_ledger.db
    python seed_demo.py --output ../data/ledger.db --force

Safety:
    - Never overwrites an existing database unless --force is explicitly passed.
    - Contains 100% synthetic demo data (no personal data, tokens, or secrets).
"""

import argparse
import json
import random
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Allow running from ledger-app/backend
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.models import (
    Account,
    AdvanceItem,
    AdvanceSettlement,
    AppSetting,
    Asset,
    AssetTrade,
    Base,
    Category,
    FinancialMilestone,
    InvoiceDraw,
    InvoiceMeta,
    Liability,
    LoanPayment,
    ManualValuation,
    RecurringExpense,
    SyncLog,
    TermDeposit,
    Transaction,
)

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = BASE_DIR / "examples" / "demo_ledger.db"


def build_demo_db(output_path: Path, force: bool = False) -> dict:
    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if output_path.exists():
        if not force:
            raise FileExistsError(
                f"目標資料庫已存在：{output_path}\n"
                "為避免覆蓋真實帳本，請改用 --output 指定其他路徑，或明確加上 --force 參數。"
            )
        output_path.unlink()
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = Path(f"{output_path}{suffix}")
            if sidecar.exists():
                sidecar.unlink()

    engine = create_engine(
        f"sqlite:///{output_path.as_posix()}",
        connect_args={"check_same_thread": False},
        echo=False,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    rng = random.Random(20261128)
    today = date(2026, 11, 28)
    baseline = date(2026, 11, 1)

    with Session() as db:
        # 1. App settings (no Telegram/GAS secrets included)
        db.add(AppSetting(key="baseline_date", value=baseline.isoformat()))

        # 2. Accounts
        accounts_spec = [
            ("現金", "cash", "TWD", 5200.0, 10),
            ("美金現金口袋", "cash", "USD", 400.0, 11),
            ("日幣現金", "cash", "JPY", 35000.0, 12),
            ("玉山銀行", "bank", "TWD", 195000.0, 20),
            ("台灣銀行", "bank", "TWD", 280000.0, 21),
            ("郵局", "bank", "TWD", 72000.0, 22),
            ("line pay", "ewallet", "TWD", 2400.0, 30),
            ("悠遊卡", "ewallet", "TWD", 950.0, 31),
            ("聯邦國旅卡", "credit_card", "TWD", -11800.0, 40),
            ("元大鑽金卡", "credit_card", "TWD", -4200.0, 41),
            ("股票帳戶", "investment", "TWD", 0.0, 50),
            ("定存專用帳戶", "investment", "TWD", 0.0, 51),
            ("黃金存摺中轉", "investment", "TWD", 0.0, 52),
            ("借出代墊", "advance_receivable", "TWD", 0.0, 60),
        ]
        acc_map: dict[str, Account] = {}
        for name, atype, cur, opening, order in accounts_spec:
            acc = Account(
                name=name,
                account_type=atype,
                currency=cur,
                opening_balance=opening,
                opening_date=baseline,
                is_active=True,
                sort_order=order,
            )
            db.add(acc)
            db.flush()
            acc_map[name] = acc

        # 3. Categories
        categories_spec = [
            # Expenses
            ("食品酒水", "早午晚餐", "expense", False),
            ("食品酒水", "酒水飲料", "expense", False),
            ("食品酒水", "水果食材", "expense", False),
            ("食品酒水", "零食點心", "expense", False),
            ("行車交通", "公共交通", "expense", False),
            ("行車交通", "油錢", "expense", False),
            ("行車交通", "高鐵", "expense", False),
            ("行車交通", "計程車租車", "expense", False),
            ("居家物業", "日常用品", "expense", False),
            ("居家物業", "水電瓦斯", "expense", False),
            ("居家物業", "房租家用", "expense", False),
            ("交流通訊", "手機費", "expense", False),
            ("交流通訊", "上網費", "expense", False),
            ("休閒娛樂", "影視娛樂", "expense", False),
            ("休閒娛樂", "運動健身", "expense", False),
            ("休閒娛樂", "旅遊度假", "expense", False),
            ("休閒娛樂", "聚餐派對", "expense", False),
            ("衣服飾品", "衣服褲子", "expense", False),
            ("學習進修", "書報雜誌", "expense", False),
            ("學習進修", "培訓進修", "expense", False),
            ("醫療保健", "藥品費", "expense", False),
            ("金融保險", "貸款還款", "expense", False),
            ("人情往來", "送禮請客", "expense", False),
            ("其他雜項", "代墊費用", "expense", True),
            ("其他雜項", "其他支出", "expense", False),
            # Incomes
            ("職業收入", "工資獎金", "income", False),
            ("職業收入", "兼職外快", "income", False),
            ("理財收入", "股票獲利", "income", False),
            ("理財收入", "利息", "income", False),
            ("理財收入", "信用卡現金回饋", "income", False),
            ("其他收入", "意外收入", "income", False),
        ]
        cat_map: dict[tuple[str, str], Category] = {}
        for parent, name, tx_type, is_adv in categories_spec:
            cat = Category(
                parent_name=parent,
                name=name,
                tx_type=tx_type,
                is_advance_related=is_adv,
                is_active=True,
            )
            db.add(cat)
            db.flush()
            cat_map[(tx_type, name)] = cat

        # 4. Synthetic 24-month transaction history (2024-12 ~ 2026-11)
        tx_count = 0

        def add_tx(
            dt: datetime,
            tx_type: str,
            acc_name: str,
            amount: float,
            cat_name: str | None = None,
            to_acc_name: str | None = None,
            to_amount: float | None = None,
            fx_rate: float | None = None,
            merchant: str | None = None,
            invoice_no: str | None = None,
            note: str | None = None,
            is_reconciled: bool = False,
            source: str = "demo_seed",
        ) -> Transaction:
            nonlocal tx_count
            acc = acc_map[acc_name]
            to_acc = acc_map[to_acc_name] if to_acc_name else None
            cat = cat_map.get((tx_type, cat_name)) if (cat_name and tx_type in ("expense", "income")) else None
            is_cross = bool(to_acc and acc.currency != to_acc.currency)
            tx = Transaction(
                occurred_at=dt,
                tx_type=tx_type,
                account_id=acc.id,
                to_account_id=to_acc.id if to_acc else None,
                category_id=cat.id if cat else None,
                amount=round(amount, 2),
                currency=acc.currency,
                to_amount=round(to_amount, 2) if to_amount is not None else (round(amount, 2) if to_acc and not is_cross else None),
                to_currency=to_acc.currency if to_acc else None,
                fx_rate=fx_rate,
                merchant=merchant,
                invoice_no=invoice_no,
                note=note,
                is_reconciled=is_reconciled,
                is_cross_currency=is_cross,
                source=source,
            )
            db.add(tx)
            db.flush()
            tx_count += 1
            return tx

        meal_merchants = [
            ("早午晚餐", "池上便當", 115, 165, "現金"),
            ("早午晚餐", "八方雲集", 110, 175, "現金"),
            ("早午晚餐", "摩斯漢堡", 160, 235, "line pay"),
            ("早午晚餐", "拉麵小店", 220, 320, "現金"),
            ("早午晚餐", "健康餐盒", 135, 185, "line pay"),
            ("酒水飲料", "路易莎咖啡", 65, 125, "line pay"),
            ("酒水飲料", "50嵐", 55, 85, "現金"),
            ("酒水飲料", "全家超商", 45, 110, "悠遊卡"),
            ("水果食材", "全聯福利中心", 320, 780, "聯邦國旅卡"),
            ("日常用品", "寶雅", 240, 620, "聯邦國旅卡"),
            ("日常用品", "屈臣氏", 180, 480, "元大鑽金卡"),
            ("公共交通", "台北捷運", 30, 85, "悠遊卡"),
            ("油錢", "台灣中油", 450, 950, "聯邦國旅卡"),
            ("書報雜誌", "博客來", 350, 880, "元大鑽金卡"),
            ("影視娛樂", "威秀影城", 320, 560, "聯邦國旅卡"),
            ("零食點心", "7-ELEVEN", 55, 145, "悠遊卡"),
        ]

        # Generate 24 months: 2024-12 through 2026-11
        months: list[tuple[int, int]] = []
        y, m = 2024, 12
        while (y, m) <= (2026, 11):
            months.append((y, m))
            m += 1
            if m > 12:
                m = 1
                y += 1

        for yr, mo in months:
            is_current_month = (yr == 2026 and mo == 11)
            reconciled_flag = not is_current_month

            # Monthly salary on 5th
            salary = 56000.0 if yr == 2024 else (58500.0 if yr == 2025 else 61000.0)
            add_tx(
                datetime(yr, mo, 5, 9, 0),
                "income",
                "玉山銀行",
                salary,
                cat_name="工資獎金",
                merchant="範例科技股份有限公司",
                note=f"{yr}/{mo:02d} 薪資入帳",
                is_reconciled=True,
            )

            # Year-end bonus in Jan
            if mo == 1:
                add_tx(
                    datetime(yr, mo, 20, 10, 0),
                    "income",
                    "玉山銀行",
                    85000.0 if yr == 2025 else 92000.0,
                    cat_name="工資獎金",
                    merchant="範例科技股份有限公司",
                    note=f"{yr} 年度績效與年終獎金",
                    is_reconciled=True,
                )

            # Occasional freelance income
            if mo in (3, 6, 9, 11):
                add_tx(
                    datetime(yr, mo, 18, 15, 30),
                    "income",
                    "台灣銀行",
                    rng.choice([4500.0, 6000.0, 8000.0]),
                    cat_name="兼職外快",
                    note="技術文章撰稿／講座費",
                    is_reconciled=True,
                )

            # Fixed monthly bills
            add_tx(
                datetime(yr, mo, 6, 10, 0),
                "expense",
                "玉山銀行",
                14500.0,
                cat_name="房租家用",
                note="每月房租與家用分攤",
                is_reconciled=True,
            )
            add_tx(
                datetime(yr, mo, 10, 11, 0),
                "expense",
                "聯邦國旅卡",
                899.0,
                cat_name="手機費",
                merchant="中華電信",
                note="行動網路月租費",
                is_reconciled=reconciled_flag,
            )
            add_tx(
                datetime(yr, mo, 12, 14, 0),
                "expense",
                "元大鑽金卡",
                988.0,
                cat_name="運動健身",
                merchant="範例健身房",
                note="健身房月費",
                is_reconciled=reconciled_flag,
            )
            if mo % 2 == 0:
                add_tx(
                    datetime(yr, mo, 15, 9, 30),
                    "expense",
                    "台灣銀行",
                    rng.choice([1280.0, 1540.0, 1890.0]),
                    cat_name="水電瓦斯",
                    merchant="台灣電力公司",
                    note="雙月水電瓦斯帳單",
                    is_reconciled=True,
                )

            # Credit card cashback & bill payment
            add_tx(
                datetime(yr, mo, 16, 10, 0),
                "income",
                "聯邦國旅卡",
                rng.choice([180.0, 240.0, 310.0]),
                cat_name="信用卡現金回饋",
                note="本期刷卡現金回饋折抵",
                is_reconciled=reconciled_flag,
            )
            add_tx(
                datetime(yr, mo, 22, 16, 0),
                "transfer",
                "玉山銀行",
                rng.choice([9800.0, 11200.0, 12600.0]),
                to_acc_name="聯邦國旅卡",
                note="繳交信用卡帳單",
                is_reconciled=True,
            )

            # ATM withdrawal
            add_tx(
                datetime(yr, mo, 8, 18, 20),
                "transfer",
                "玉山銀行",
                5000.0,
                to_acc_name="現金",
                note="ATM 領現",
                is_reconciled=True,
            )

            # Random everyday expenses (10–14 per month)
            max_day = 26 if is_current_month else 28
            sample_count = 14 if is_current_month else 10
            for _ in range(sample_count):
                cat_name, merch, lo, hi, acc_name = rng.choice(meal_merchants)
                day = rng.randint(1, max_day)
                hr = rng.randint(8, 21)
                mn = rng.randint(0, 59)
                amt = round(rng.uniform(lo, hi) / 5) * 5
                add_tx(
                    datetime(yr, mo, day, hr, mn),
                    "expense",
                    acc_name,
                    float(amt),
                    cat_name=cat_name,
                    merchant=merch,
                    note=f"{merch}消費",
                    is_reconciled=(reconciled_flag if acc_name in ("聯邦國旅卡", "元大鑽金卡") else False),
                )

            # Seasonal travel / clothing / dining
            if mo in (2, 7, 10):
                add_tx(
                    datetime(yr, mo, 19, 13, 0),
                    "expense",
                    "聯邦國旅卡",
                    rng.choice([2980.0, 4200.0, 5600.0]),
                    cat_name="旅遊度假",
                    merchant="範例旅宿",
                    note="週末國內輕旅行",
                    is_reconciled=reconciled_flag,
                )

        # Cross-currency FX exchange example
        add_tx(
            datetime(2026, 11, 10, 14, 30),
            "transfer",
            "台灣銀行",
            16050.0,
            to_acc_name="美金現金口袋",
            to_amount=500.0,
            fx_rate=32.1,
            note="換匯買入美金旅遊備用",
            is_reconciled=True,
        )

        # Cash count reconciliation example
        add_tx(
            datetime(2026, 11, 15, 21, 0),
            "balance_adjust",
            "現金",
            -85.0,
            note="現金盤點校正（少記零錢）",
            source="cash_count",
        )

        # 5. Paper Invoice Lottery Center Demo (Draw 11509: 115年09-10月 + winning & non-winning invoices)
        draw_11509 = InvoiceDraw(
            period="11509",
            period_label="115年09-10月",
            special_prize="28630525",
            grand_prize="90028580",
            first_prizes_json=json.dumps(["27435934", "39666605", "02550031"]),
            additional_sixth_json=json.dumps([]),
            claim_start=date(2026, 12, 6),
            claim_end=date(2027, 3, 5),
            source="manual",
        )
        db.add(draw_11509)

        demo_invoices = [
            # Matches last 3 digits of 27435934 -> 六獎 NT$200!
            (datetime(2026, 10, 14, 12, 30), "早午晚餐", "摩斯漢堡", 185.0, "line pay", "AB-41285934", "einvoice_qr", "53123456"),
            # Non-winning 09-10 invoice
            (datetime(2026, 10, 21, 19, 15), "日常用品", "全聯福利中心", 540.0, "聯邦國旅卡", "AB-88210412", "einvoice_qr", "16740494"),
            # Current period 11-12 invoice (awaiting draw)
            (datetime(2026, 11, 18, 12, 20), "早午晚餐", "健康餐盒", 165.0, "現金", "CD-35901128", "einvoice_qr", "82345678"),
            (datetime(2026, 11, 24, 18, 45), "酒水飲料", "星巴克", 145.0, "line pay", "CD-61029384", "einvoice_qr", "16097091"),
        ]
        for dt, cname, merch, amt, aname, inv_no, kind, sban in demo_invoices:
            tx = add_tx(
                dt,
                "expense",
                aname,
                amt,
                cat_name=cname,
                merchant=merch,
                invoice_no=inv_no,
                note=f"電子發票掃描入帳（{merch}）",
                source="web_invoice",
            )
            db.add(
                InvoiceMeta(
                    tx_id=tx.id,
                    invoice_no=inv_no,
                    invoice_kind=kind,
                    seller_ban=sban,
                    is_excluded=False,
                    is_claimed=False,
                )
            )

        # 6. Advances (Open, Partial, and Settled)
        adv_specs = [
            # Open items
            (datetime(2026, 11, 12, 13, 15), "專案", "專案A", 1250.0, 0.0, "open", "聯邦國旅卡", "專案活動海報與文具印刷"),
            (datetime(2026, 11, 19, 20, 10), "朋友", "小明", 650.0, 0.0, "open", "聯邦國旅卡", "週末聚餐拆帳代墊"),
            (datetime(2026, 11, 19, 20, 10), "朋友", "小華", 650.0, 0.0, "open", "聯邦國旅卡", "週末聚餐拆帳代墊"),
            # Partial item
            (datetime(2026, 11, 5, 16, 40), "代買", "同事阿傑", 2400.0, 1000.0, "partial", "現金", "團購咖啡豆與濾紙"),
            # Settled item
            (datetime(2026, 10, 25, 11, 20), "專案", "專案A", 1800.0, 1800.0, "settled", "現金", "十月會議茶點費（已核銷）"),
        ]
        for dt, grp, person, amt, settled_amt, status, paid_acc, note in adv_specs:
            src_tx = add_tx(
                dt,
                "advance_out",
                paid_acc,
                amt,
                to_acc_name="借出代墊",
                note=f"[代墊:{grp}/{person}] {note}",
                source="demo_advance",
            )
            adv_item = AdvanceItem(
                source_tx_id=src_tx.id,
                occurred_at=dt,
                counterparty_group=grp,
                counterparty_name=person,
                amount=amt,
                settled_amount=settled_amt,
                status=status,
                note=note,
            )
            db.add(adv_item)
            db.flush()

            if settled_amt > 0:
                settle_dt = dt + timedelta(days=5)
                stx = add_tx(
                    settle_dt,
                    "advance_settle",
                    "借出代墊",
                    settled_amt,
                    to_acc_name="玉山銀行",
                    note=f"代墊核銷入帳（{grp}/{person}）",
                    is_reconciled=True,
                    source="advance_settlement",
                )
                db.add(
                    AdvanceSettlement(
                        advance_item_id=adv_item.id,
                        settlement_tx_id=stx.id,
                        amount=settled_amt,
                        settled_at=settle_dt.date(),
                    )
                )

        # 7. Investment Portfolio (Assets + Trades)
        def mk_asset(symbol, name, aclass, strategy, inst, cur="TWD", unit="股", archived=False) -> Asset:
            a = Asset(
                symbol=symbol,
                name=name,
                asset_class=aclass,
                strategy=strategy,
                institution=inst,
                currency=cur,
                unit_label=unit,
                is_archived=archived,
            )
            db.add(a)
            db.flush()
            return a

        def mk_trade(asset: Asset, td: date, ttype: str, qty=0.0, px=0.0, total=0.0, exit_tag=None, note=None):
            db.add(
                AssetTrade(
                    asset_id=asset.id,
                    cash_account_id=acc_map["玉山銀行"].id,
                    trade_date=td,
                    trade_type=ttype,
                    quantity=qty,
                    unit_price=px,
                    fee=0.0,
                    tax=0.0,
                    total_amount=total,
                    exit_tag=exit_tag,
                    note=note,
                )
            )

        # Open: 0050 (DCA)
        a_0050 = mk_asset("0050", "元大台灣50", "stock", "dca", "範例證券")
        for td, qty, px in [
            (date(2025, 3, 5), 100, 178.5),
            (date(2025, 6, 5), 100, 184.0),
            (date(2025, 9, 5), 100, 191.5),
            (date(2025, 12, 5), 100, 196.0),
            (date(2026, 3, 5), 100, 202.0),
            (date(2026, 6, 5), 100, 208.5),
            (date(2026, 9, 5), 100, 214.0),
        ]:
            mk_trade(a_0050, td, "buy", qty, px, round(qty * px + 20, 2), note="定期定額")
        mk_trade(a_0050, date(2026, 1, 20), "dividend", 0, 0, 1080.0, note="半年配息")
        mk_trade(a_0050, date(2026, 7, 20), "dividend", 0, 0, 1450.0, note="半年配息")

        # Open: 0056 (Long term)
        a_0056 = mk_asset("0056", "元大高股息", "stock", "long_term", "範例證券")
        mk_trade(a_0056, date(2025, 4, 15), "buy", 2000, 35.8, 71702.0, note="長期存股建倉")
        mk_trade(a_0056, date(2025, 11, 10), "buy", 1000, 36.5, 36552.0, note="逢低加碼")
        mk_trade(a_0056, date(2026, 2, 12), "dividend", 0, 0, 2400.0, note="季配息")
        mk_trade(a_0056, date(2026, 5, 12), "dividend", 0, 0, 2550.0, note="季配息")
        mk_trade(a_0056, date(2026, 8, 12), "dividend", 0, 0, 2550.0, note="季配息")

        # Open: 2330 (Swing + partial open)
        a_2330 = mk_asset("2330", "台積電", "stock", "swing", "範例證券")
        mk_trade(a_2330, date(2025, 5, 10), "buy", 50, 940.0, 47067.0, note="波段買入")
        mk_trade(a_2330, date(2025, 8, 22), "sell", 50, 1045.0, 52020.0, exit_tag="獲利了結", note="波段停利")
        mk_trade(a_2330, date(2026, 9, 18), "buy", 40, 1080.0, 43261.0, note="零股波段持有中")

        # Open: Gold Passbook
        a_gold = mk_asset("GOLD", "台灣銀行黃金存摺", "gold", "gold", "台灣銀行", "TWD", "公克")
        mk_trade(a_gold, date(2025, 10, 1), "buy", 10.0, 3250.0, 32500.0, note="分散避險配置")
        mk_trade(a_gold, date(2026, 5, 1), "buy", 5.0, 3620.0, 18100.0, note="逢回加碼")

        # Archived / Closed: 00878
        a_00878 = mk_asset("00878", "國泰永續高股息", "stock", "dca", "範例證券", archived=True)
        mk_trade(a_00878, date(2024, 12, 10), "buy", 2000, 21.8, 43662.0, note="範例已清倉標的")
        mk_trade(a_00878, date(2025, 3, 15), "dividend", 0, 0, 1000.0, note="季配息")
        mk_trade(a_00878, date(2025, 9, 25), "sell", 2000, 23.4, 46590.0, exit_tag="獲利了結", note="轉換至市值型ETF")

        # 8. Term Deposits
        db.add_all(
            [
                TermDeposit(
                    bank_name="台灣銀行",
                    name="台幣一年期定期存款 #1",
                    currency="TWD",
                    principal=250000.0,
                    cost_fx_rate=1.0,
                    cost_twd=250000.0,
                    annual_rate=1.72,
                    start_date=date(2026, 3, 1),
                    maturity_date=date(2027, 3, 1),
                    term_months=12,
                    auto_renew=True,
                    status="active",
                    linked_account_id=acc_map["台灣銀行"].id,
                    note="緊急預備金核心部位",
                ),
                TermDeposit(
                    bank_name="玉山銀行",
                    name="美金外幣優利定存",
                    currency="USD",
                    principal=3000.0,
                    cost_fx_rate=31.4,
                    cost_twd=94200.0,
                    annual_rate=4.1,
                    start_date=date(2026, 6, 15),
                    maturity_date=date(2027, 6, 15),
                    term_months=12,
                    auto_renew=False,
                    status="active",
                    linked_account_id=acc_map["玉山銀行"].id,
                    note="外幣分散配置",
                ),
                TermDeposit(
                    bank_name="郵局",
                    name="台幣半年期定存（已到期）",
                    currency="TWD",
                    principal=100000.0,
                    cost_fx_rate=1.0,
                    cost_twd=100000.0,
                    annual_rate=1.45,
                    start_date=date(2025, 7, 1),
                    maturity_date=date(2026, 1, 1),
                    term_months=6,
                    auto_renew=False,
                    status="redeemed",
                    redeem_date=date(2026, 1, 2),
                    redeem_fx_rate=1.0,
                    redeem_twd=100000.0,
                    interest_earned=725.0,
                    linked_account_id=acc_map["郵局"].id,
                    note="到期解約轉投入 ETF",
                ),
            ]
        )

        # 9. Demo Liability (Sample Loan + 2 Payments)
        loan = Liability(
            name="範例小額信用貸款（展示用）",
            loan_type="personal_loan",
            principal_total=120000.0,
            remaining_principal=96500.0,
            annual_rate=2.45,
            total_months=36,
            start_date=date(2026, 3, 1),
            is_active=True,
        )
        db.add(loan)
        db.flush()
        db.add_all(
            [
                LoanPayment(
                    liability_id=loan.id,
                    payment_date=date(2026, 10, 5),
                    principal_paid=3260.0,
                    interest_paid=205.0,
                ),
                LoanPayment(
                    liability_id=loan.id,
                    payment_date=date(2026, 11, 5),
                    principal_paid=3268.0,
                    interest_paid=197.0,
                ),
            ]
        )

        # 10. Recurring Expenses
        db.add_all(
            [
                RecurringExpense(name="房租與家用", amount=14500, currency="TWD", billing_cycle="monthly", expense_tier="essential", is_active=True, note="每月固定居住開支"),
                RecurringExpense(name="手機＋居家網路", amount=899, currency="TWD", billing_cycle="monthly", expense_tier="essential", is_active=True, note="通訊費"),
                RecurringExpense(name="健身房會費", amount=988, currency="TWD", billing_cycle="monthly", expense_tier="essential", is_active=True, note="運動健康投資"),
                RecurringExpense(name="影音串流訂閱", amount=390, currency="TWD", billing_cycle="monthly", expense_tier="discretionary", is_active=True, note="娛樂訂閱"),
                RecurringExpense(name="年度旅遊預算", amount=36000, currency="TWD", billing_cycle="yearly", expense_tier="discretionary", is_active=True, note="每年國外／國內旅行基金"),
                RecurringExpense(name="進修課程與書籍", amount=12000, currency="TWD", billing_cycle="yearly", expense_tier="essential", is_active=True, note="自我成長預算"),
            ]
        )

        # 11. Financial Milestones
        db.add_all(
            [
                FinancialMilestone(target_year=2026, target_age=30, title="突破第一個 120 萬淨資產", milestone_type="net_worth", target_net_worth=1200000.0, note="穩固緊急預備金與 ETF 定期定額", sort_order=10),
                FinancialMilestone(target_year=2028, target_age=32, title="累積買房頭期款 (220 萬)", milestone_type="housing", target_net_worth=2200000.0, note="股債與定存平衡配置", sort_order=20),
                FinancialMilestone(target_year=2031, target_age=35, title="被動股息月領 NT$10,000", milestone_type="passive_income", target_net_worth=3800000.0, target_passive_monthly=10000.0, note="股息再投入滾動複利", sort_order=30),
                FinancialMilestone(target_year=2036, target_age=40, title="半退休安全網 (800 萬)", milestone_type="retirement", target_net_worth=8000000.0, target_passive_monthly=25000.0, note="擁有職涯選擇自由", sort_order=40),
            ]
        )

        # 12. Latest Market Prices, FX Rates & Historical Net Worth Snapshots
        price_quotes = [
            ("asset", "0050", 224.5),
            ("asset", "0056", 39.2),
            ("asset", "2330", 1150.0),
            ("asset", "GOLD", 3880.0),
            ("fx_rate", "USD", 32.15),
            ("fx_rate", "JPY", 0.212),
            ("fx_rate", "CNY", 4.45),
        ]
        for ttype, code, val in price_quotes:
            db.add(
                ManualValuation(
                    valuation_date=today,
                    target_type=ttype,
                    target_code=code,
                    unit_price_or_rate=val,
                    is_snapshot=False,
                    note="範例參考報價",
                )
            )

        historical_snaps = [
            (date(2023, 12, 31), 540000.0, 540000.0, 0.0, 80000.0, 150000.0, "2023 年底盤點（範例起點）"),
            (date(2024, 6, 30), 665000.0, 665000.0, 0.0, 145000.0, 200000.0, "2024 半年盤點"),
            (date(2024, 12, 31), 810000.0, 810000.0, 0.0, 210000.0, 250000.0, "2024 年底盤點"),
            (date(2025, 12, 31), 1025000.0, 1025000.0, 0.0, 310000.0, 300000.0, "2025 年底突破百萬"),
            (date(2026, 8, 31), 1160000.0, 1265000.0, 105000.0, 365000.0, 344000.0, "2026 Q3 盤點"),
        ]
        for s_date, nw, assets_tot, liab_tot, port_tot, dep_tot, note in historical_snaps:
            meta = {
                "total_assets_twd": assets_tot,
                "total_liabilities_twd": liab_tot,
                "portfolio_market_twd": port_tot,
                "deposits_total_twd": dep_tot,
                "note": note,
            }
            db.add(
                ManualValuation(
                    valuation_date=s_date,
                    target_type="net_worth_snapshot",
                    target_code="NET_WORTH_TWD",
                    unit_price_or_rate=nw,
                    is_snapshot=True,
                    note=json.dumps(meta, ensure_ascii=False),
                )
            )

        # 13. Sample SyncLog entries
        db.add_all(
            [
                SyncLog(
                    synced_at=datetime(2026, 11, 24, 19, 0),
                    source="web_quick",
                    raw_input="午餐 150 現金",
                    status="ok",
                    summary="支出：食品酒水/早午晚餐 150 TWD（現金）",
                ),
                SyncLog(
                    synced_at=datetime(2026, 11, 24, 18, 46),
                    source="web_invoice",
                    raw_input="CD-61029384",
                    status="ok",
                    summary="電子發票解碼入帳：星巴克 145 TWD",
                ),
            ]
        )

        db.commit()

    engine.dispose()

    # Compact into a clean standalone single-file SQLite DB (no -wal/-shm sidecars)
    conn = sqlite3.connect(str(output_path))
    try:
        conn.execute("PRAGMA journal_mode=DELETE;")
        conn.execute("VACUUM;")
    finally:
        conn.close()

    return {
        "output_path": str(output_path),
        "size_bytes": output_path.stat().st_size,
        "accounts": len(accounts_spec),
        "categories": len(categories_spec),
        "transactions": tx_count,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a sanitized demo SQLite ledger database.")
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Output SQLite file path (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite the output file if it already exists.",
    )
    args = parser.parse_args()
    stats = build_demo_db(args.output, force=args.force)
    print("[OK] Demo database generated:")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
