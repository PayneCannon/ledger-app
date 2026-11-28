"""Offline Taiwan Traditional Cash-Register Invoice (傳統紙本統一發票) OCR parser.

Uses RapidOCR (PP-OCRv6 ONNX, 100% local & offline) as primary engine, with
Windows built-in WinRT Traditional Chinese OCR as a zero-install fallback.

Focused on Option 3 workflow: accurately extract invoice number, invoice date,
and total amount while exposing clean raw OCR lines for optional reference,
without polluting ledger notes with noisy cash-register item codes.
"""
import io
import os
import re
import subprocess
import tempfile
import threading
from datetime import date
from typing import Any, Optional

import cv2
import numpy as np
from PIL import Image, ImageOps

from app.services.invoice_qr import decode_invoice_image_bytes

_RAPID_OCR_LOCK = threading.Lock()
_RAPID_OCR_INFER_LOCK = threading.Lock()
_RAPID_OCR_INSTANCE: Any = None
_RAPID_OCR_LOAD_ERROR: Optional[str] = None

# Non-invoice 2-letter prefixes commonly printed on receipts
_INVALID_INVOICE_PREFIXES = {
    "NO",
    "ID",
    "TX",
    "NT",
    "TW",
    "OK",
    "IN",
    "TO",
    "BY",
    "AT",
    "ON",
    "OR",
    "OF",
    "PM",
    "AM",
    "QR",
}

_LETTER_FIX_MAP = str.maketrans({"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G"})
_DIGIT_FIX_MAP = str.maketrans(
    {
        "O": "0",
        "o": "0",
        "Q": "0",
        "D": "0",
        "I": "1",
        "l": "1",
        "|": "1",
        "Z": "2",
        "z": "2",
        "S": "5",
        "s": "5",
        "G": "6",
        "B": "8",
        "g": "9",
    }
)

_TOTAL_PRIORITY_KEYWORDS = (
    "總計",
    "合計",
    "總額",
    "總金額",
    "消費總計",
    "收銀合計",
    "銷售總計",
    "應付金額",
    "應付",
    "實付",
    "小計",
    "TOTAL",
    "AMOUNT",
)
_TOTAL_EXCLUDE_KEYWORDS = (
    "找零",
    "找贖",
    "找回",
    "收現",
    "實收",
    "付現",
    "統編",
    "統一編號",
    "電話",
    "TEL",
    "FAX",
    "機號",
    "序號",
    "店號",
    "收銀員",
    "交易序號",
    "隨機碼",
    "買受人",
    "賣方",
)


def _get_rapid_ocr() -> Any:
    global _RAPID_OCR_INSTANCE, _RAPID_OCR_LOAD_ERROR
    if _RAPID_OCR_INSTANCE is not None:
        return _RAPID_OCR_INSTANCE
    if _RAPID_OCR_LOAD_ERROR is not None:
        return None
    with _RAPID_OCR_LOCK:
        if _RAPID_OCR_INSTANCE is not None:
            return _RAPID_OCR_INSTANCE
        try:
            from rapidocr import RapidOCR

            _RAPID_OCR_INSTANCE = RapidOCR()
            return _RAPID_OCR_INSTANCE
        except Exception as exc:
            _RAPID_OCR_LOAD_ERROR = str(exc)
            return None


def _run_rapid_ocr_boxes(img_bgr: np.ndarray) -> list[dict[str, Any]]:
    engine = _get_rapid_ocr()
    if engine is None:
        return []
    with _RAPID_OCR_INFER_LOCK:
        res = engine(img_bgr)
    txts = getattr(res, "txts", None) or []
    scores = getattr(res, "scores", None) or []
    boxes = getattr(res, "boxes", None)
    if boxes is None:
        boxes = []

    items: list[dict[str, Any]] = []
    for idx, txt in enumerate(txts):
        s = str(txt).strip()
        if not s:
            continue
        score = float(scores[idx]) if idx < len(scores) else 0.0
        if idx < len(boxes):
            pts = np.asarray(boxes[idx], dtype=float)
            x_min = float(pts[:, 0].min())
            y_min = float(pts[:, 1].min())
            y_max = float(pts[:, 1].max())
            y_center = (y_min + y_max) / 2.0
            height = max(y_max - y_min, 10.0)
        else:
            x_min, y_center, height = 0.0, float(idx * 25), 20.0
        items.append(
            {
                "text": s,
                "score": score,
                "x": x_min,
                "y": y_center,
                "h": height,
            }
        )
    return items


def _run_windows_ocr_lines(pil_img: Image.Image) -> list[str]:
    """Fallback to Windows built-in WinRT OCR (zh-Hant-TW) if RapidOCR is unavailable."""
    if os.name != "nt":
        return []
    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".png") as tmp:
            tmp_path = tmp.name
        pil_img.save(tmp_path, format="PNG")
        ps_script = (
            "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
            "$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | "
            "Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
            "$_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; "
            "function Await($WinRtTask, $ResultType) { "
            "$asTask = $asTaskGeneric.MakeGenericMethod($ResultType); "
            "$netTask = $asTask.Invoke($null, @($WinRtTask)); "
            "$netTask.Wait(-1) | Out-Null; $netTask.Result }; "
            "[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null; "
            "[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime] | Out-Null; "
            "[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null; "
            f"$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{tmp_path}')) ([Windows.Storage.StorageFile]); "
            "$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]); "
            "$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder]); "
            "$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]); "
            "$lang = [Windows.Globalization.Language]::new('zh-Hant-TW'); "
            "$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang); "
            "if ($null -eq $ocr) { $ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }; "
            "$res = Await ($ocr.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult]); "
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "$res.Lines | ForEach-Object { $_.Text }"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    except Exception:
        return []
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    return []


def _group_boxes_into_lines(boxes: list[dict[str, Any]], img_height: int) -> list[dict[str, Any]]:
    """Cluster OCR boxes sharing a horizontal row into clean left-to-right text lines."""
    if not boxes:
        return []
    sorted_boxes = sorted(boxes, key=lambda b: (b["y"], b["x"]))
    rows: list[list[dict[str, Any]]] = []

    for box in sorted_boxes:
        placed = False
        for row in reversed(rows[-4:]):
            avg_y = sum(r["y"] for r in row) / len(row)
            avg_h = sum(r["h"] for r in row) / len(row)
            if abs(box["y"] - avg_y) <= max(avg_h * 0.6, 12.0):
                row.append(box)
                placed = True
                break
        if not placed:
            rows.append([box])

    lines: list[dict[str, Any]] = []
    for row in rows:
        row.sort(key=lambda r: r["x"])
        avg_y = sum(r["y"] for r in row) / len(row)
        text = " ".join(r["text"] for r in row).strip()
        lines.append(
            {
                "text": text,
                "y_ratio": avg_y / max(img_height, 1),
                "avg_score": sum(r["score"] for r in row) / len(row),
            }
        )
    return lines


def _extract_invoice_no(lines: list[dict[str, Any]]) -> tuple[Optional[str], bool]:
    """Return (invoice_no, was_fuzzy_corrected)."""
    # Pass 1: exact 2 uppercase letters + optional separator + 8 digits
    strict_candidates: list[tuple[float, str]] = []
    for ln in lines:
        txt = ln["text"].upper()
        for m in re.finditer(r"(?<![A-Z0-9])([A-Z]{2})[\s\-–—_.:]*?(\d{8})(?!\d)", txt):
            prefix, digits = m.group(1), m.group(2)
            if prefix in _INVALID_INVOICE_PREFIXES:
                continue
            # Prefer matches in upper 55% of receipt
            priority = 0.0 if ln["y_ratio"] <= 0.55 else 1.0
            strict_candidates.append((priority + ln["y_ratio"] * 0.1, f"{prefix}{digits}"))

    if strict_candidates:
        strict_candidates.sort(key=lambda x: x[0])
        return strict_candidates[0][1], False

    # Pass 2: fuzzy OCR correction (e.g. 'AB-1234567O' or 'A8-12345678')
    fuzzy_candidates: list[tuple[float, str]] = []
    for ln in lines:
        txt = ln["text"].upper()
        # Require an explicit separator or clear 10-char token to avoid matching phone/BAN numbers
        for m in re.finditer(
            r"(?<![A-Z0-9])([A-Z012568]{2})[\s\-–—_.:]+([0-9OQDILSZGB]{8})(?![A-Z0-9])",
            txt,
        ):
            raw_prefix, raw_digits = m.group(1), m.group(2)
            # At least 1 char in prefix should already be a letter, and at least 6 digits in tail
            if sum(ch.isalpha() for ch in raw_prefix) < 1:
                continue
            if sum(ch.isdigit() for ch in raw_digits) < 6:
                continue
            prefix = raw_prefix.translate(_LETTER_FIX_MAP)
            digits = raw_digits.translate(_DIGIT_FIX_MAP)
            if re.match(r"^[A-Z]{2}$", prefix) and re.match(r"^\d{8}$", digits):
                if prefix in _INVALID_INVOICE_PREFIXES:
                    continue
                priority = 0.0 if ln["y_ratio"] <= 0.55 else 1.0
                fuzzy_candidates.append((priority + ln["y_ratio"] * 0.1, f"{prefix}{digits}"))

    if fuzzy_candidates:
        fuzzy_candidates.sort(key=lambda x: x[0])
        return fuzzy_candidates[0][1], True

    return None, False


def _extract_invoice_date(lines: list[dict[str, Any]]) -> tuple[date, Optional[str]]:
    """Extract invoice date from ROC or AD formatted lines; returns (date, warning_or_none)."""
    today = date.today()
    min_year = 2015
    max_year = today.year + 1

    full_text = "\n".join(ln["text"] for ln in lines)
    # Strip bi-monthly invoice period headers like "115年09-10月" / "115年 09~10月" so they are never misparsed as a month-day date!
    text_without_period_header = re.sub(
        r"(?<!\d)1\d{2}\s*年\s*\d{1,2}\s*[-~～、]\s*\d{1,2}\s*月",
        " ",
        full_text,
    )

    # 1. AD date: 2026-11-28, 2026/11/28, 2026.11.28, 2026年11月28日
    for pat in (
        r"(?<!\d)(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?(?!\d)",
        r"(?<!\d)(20\d{2})\s*[/\-\.]\s*(\d{1,2})\s*[/\-\.]\s*(\d{1,2})(?!\d)(?!\s*月)",
    ):
        for m in re.finditer(pat, text_without_period_header):
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if min_year <= y <= max_year:
                try:
                    return date(y, mo, d), None
                except ValueError:
                    pass

    # 2. ROC date: 115年11月28日, 115/11/28, 115-11-28, 115.11.28
    for pat in (
        r"(?<!\d)(1\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?(?!\d)",
        r"(?<!\d)(1\d{2})\s*[/\-\.]\s*(\d{1,2})\s*[/\-\.]\s*(\d{1,2})(?!\d)(?!\s*月)",
    ):
        for m in re.finditer(pat, text_without_period_header):
            roc_y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            y = roc_y + 1911
            if min_year <= y <= max_year:
                try:
                    return date(y, mo, d), None
                except ValueError:
                    pass

    # 3. Period header fallback: e.g. '115年11-12月' or '一一五年十一、十二月'
    m_period = re.search(r"(?<!\d)(1\d{2})\s*年\s*(\d{1,2})\s*[-~～、]\s*(\d{1,2})\s*月", full_text)
    if m_period:
        roc_y = int(m_period.group(1))
        m1 = int(m_period.group(2))
        m2 = int(m_period.group(3))
        y = roc_y + 1911
        if min_year <= y <= max_year and 1 <= m1 <= 12:
            if today.year == y and m1 <= today.month <= m2:
                return today, "發票日期字跡較模糊，已先帶入今日日期（屬本期），請核對。"
            try:
                return date(y, m1, 1), f"發票僅辨識出期別（{roc_y}年{m1:02d}-{m2:02d}月），已先帶入期初日，請核對實際消費日。"
            except ValueError:
                pass

    return today, "未能從發票辨識出日期，已先帶入今日日期，請手動核對。"


def _parse_money_numbers(text: str) -> list[float]:
    """Extract plausible TWD receipt amounts from a single OCR line."""
    # Remove dates, times, and 8+ digit sequences (BAN, invoice numbers, barcodes, phones)
    cleaned = re.sub(r"\b\d{4}[/\-\.]\d{1,2}[/\-\.]\d{1,2}\b", " ", text)
    cleaned = re.sub(r"\b\d{1,2}:\d{2}(:\d{2})?\b", " ", cleaned)
    cleaned = re.sub(r"[A-Z]{2}[\s\-]?\d{8}", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(?<!\d)\d{8,}(?!\d)", " ", cleaned)

    nums: list[float] = []
    for m in re.finditer(r"(?:NT\$|\$)?\s*(\d{1,3}(?:,\d{3})+|\d{1,6})(?:\.(\d{1,2}))?\s*(?:元|TX|tx)?", cleaned):
        raw = m.group(1).replace(",", "")
        if m.group(2):
            raw = f"{raw}.{m.group(2)}"
        try:
            val = float(raw)
        except ValueError:
            continue
        if 1 <= val <= 500_000:
            nums.append(val)
    return nums


def _extract_total_amount(lines: list[dict[str, Any]]) -> tuple[float, Optional[str]]:
    """Extract total amount prioritizing explicit total/subtotal rows."""
    # Tier 1: Explicit total keyword line (excluding change/paid/BAN lines)
    tier1_matches: list[tuple[int, float, float]] = []  # (kw_rank, y_ratio, amount)
    for idx, ln in enumerate(lines):
        upper = ln["text"].upper()
        if any(ex in upper for ex in _TOTAL_EXCLUDE_KEYWORDS):
            continue
        for kw_rank, kw in enumerate(_TOTAL_PRIORITY_KEYWORDS):
            if kw in upper:
                nums = _parse_money_numbers(ln["text"])
                # Also peek at immediate next line if keyword had no number on the same row
                if not nums and idx + 1 < len(lines):
                    next_upper = lines[idx + 1]["text"].upper()
                    if not any(ex in next_upper for ex in _TOTAL_EXCLUDE_KEYWORDS):
                        nums = _parse_money_numbers(lines[idx + 1]["text"])
                if nums:
                    tier1_matches.append((kw_rank, -ln["y_ratio"], nums[-1]))
                break

    if tier1_matches:
        # Prefer highest-priority keyword (總計/合計), then lowest on receipt
        tier1_matches.sort(key=lambda x: (x[0], x[1]))
        return round(tier1_matches[0][2], 2), None

    # Tier 2: Sum lines tagged with TX (common on traditional cash register receipts)
    tx_amounts: list[float] = []
    for ln in lines:
        upper = ln["text"].upper()
        if any(ex in upper for ex in _TOTAL_EXCLUDE_KEYWORDS):
            continue
        if re.search(r"\d\s*TX\b", upper):
            m_tx = re.findall(r"(?:NT\$|\$)?\s*(\d{1,3}(?:,\d{3})+|\d{1,5})\s*TX\b", upper)
            for raw in m_tx:
                try:
                    v = float(raw.replace(",", ""))
                    if 1 <= v <= 200_000:
                        tx_amounts.append(v)
                except ValueError:
                    pass
    if tx_amounts:
        return round(sum(tx_amounts), 2), "未找到「合計」字樣，已依 TX 金額加總估算，請核對總金額。"

    # Tier 3: Look for '$' prefixed numbers in lower 65% of receipt
    dollar_amounts: list[float] = []
    for ln in lines:
        if ln["y_ratio"] < 0.35:
            continue
        upper = ln["text"].upper()
        if any(ex in upper for ex in _TOTAL_EXCLUDE_KEYWORDS):
            continue
        for m in re.finditer(r"(?:NT\$|\$)\s*(\d{1,3}(?:,\d{3})+|\d{1,6})", upper):
            try:
                v = float(m.group(1).replace(",", ""))
                if 1 <= v <= 500_000:
                    dollar_amounts.append(v)
            except ValueError:
                pass
    if dollar_amounts:
        return round(max(dollar_amounts), 2), "未找到明確「合計」字樣，已推測較大金額，請務必核對。"

    return 0.0, "未能辨識出合計金額，請手動輸入金額。"


def _extract_buyer_ban(lines: list[dict[str, Any]]) -> str:
    for ln in lines:
        m = re.search(r"(?:買受人|買方統編|買方統一編號|買方)[：:\s]*(\d{8})(?!\d)", ln["text"])
        if m and m.group(1) != "00000000":
            return m.group(1)
    return ""


def _prepare_ocr_image(pil_img: Image.Image) -> np.ndarray:
    rgb = np.array(pil_img)
    h, w = rgb.shape[:2]
    max_side = max(h, w)
    if max_side > 2200:
        scale = 2200.0 / max_side
        rgb = cv2.resize(rgb, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _enhance_bgr_for_ocr(bgr: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    return cv2.cvtColor(enhanced, cv2.COLOR_GRAY2BGR)


def decode_traditional_invoice_image_bytes(image_bytes: bytes) -> dict[str, Any]:
    """Decode a Taiwan traditional paper receipt offline via RapidOCR (fallback: Windows OCR)."""
    try:
        pil_img = Image.open(io.BytesIO(image_bytes))
        pil_img = ImageOps.exif_transpose(pil_img).convert("RGB")
    except Exception as exc:
        raise ValueError(f"無法讀取圖片檔案：{exc}") from exc

    bgr = _prepare_ocr_image(pil_img)
    ocr_engine = "rapidocr"
    best_lines: list[dict[str, Any]] = []
    best_inv_no: Optional[str] = None
    best_fuzzy = False
    best_amount = 0.0
    best_amount_warn: Optional[str] = None

    def _evaluate_candidate(img_mat: np.ndarray) -> tuple[list[dict[str, Any]], Optional[str], bool, float, Optional[str]]:
        boxes = _run_rapid_ocr_boxes(img_mat)
        lines = _group_boxes_into_lines(boxes, img_mat.shape[0])
        inv_no, is_fuzzy = _extract_invoice_no(lines)
        amt, amt_warn = _extract_total_amount(lines)
        return lines, inv_no, is_fuzzy, amt, amt_warn

    if _get_rapid_ocr() is not None:
        # Pass 1: original resized BGR
        lines, inv_no, is_fuzzy, amt, amt_warn = _evaluate_candidate(bgr)
        best_lines, best_inv_no, best_fuzzy, best_amount, best_amount_warn = (
            lines,
            inv_no,
            is_fuzzy,
            amt,
            amt_warn,
        )

        # Pass 2: CLAHE contrast enhanced if missing invoice_no or total_amount
        if not best_inv_no or best_amount <= 0:
            enh = _enhance_bgr_for_ocr(bgr)
            l2, i2, f2, a2, aw2 = _evaluate_candidate(enh)
            if (i2 and not best_inv_no) or (a2 > 0 and best_amount <= 0) or (len(l2) > len(best_lines) and not best_inv_no):
                if i2:
                    best_inv_no, best_fuzzy = i2, f2
                if a2 > 0 and best_amount <= 0:
                    best_amount, best_amount_warn = a2, aw2
                if len(l2) >= len(best_lines):
                    best_lines = l2

        # Pass 3: Try rotations if invoice number still missing (e.g. horizontal photo of vertical strip)
        if not best_inv_no:
            enh = _enhance_bgr_for_ocr(bgr)
            for rot in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE, cv2.ROTATE_180):
                rotated = cv2.rotate(enh, rot)
                lr, ir, fr, ar, awr = _evaluate_candidate(rotated)
                if ir:
                    best_lines, best_inv_no, best_fuzzy = lr, ir, fr
                    if ar > 0:
                        best_amount, best_amount_warn = ar, awr
                    break
    else:
        ocr_engine = "windows_ocr"
        win_lines = _run_windows_ocr_lines(pil_img)
        total_n = max(len(win_lines), 1)
        best_lines = [
            {"text": t, "y_ratio": i / total_n, "avg_score": 0.8}
            for i, t in enumerate(win_lines)
        ]
        best_inv_no, best_fuzzy = _extract_invoice_no(best_lines)
        best_amount, best_amount_warn = _extract_total_amount(best_lines)

    raw_text = "\n".join(ln["text"] for ln in best_lines).strip()
    if not raw_text:
        raise ValueError(
            "圖片中未偵測到電子發票 QR Code，且離線 OCR 也無法辨識文字；請保持發票平整、對焦清晰後重拍。"
        )

    if not best_inv_no:
        raise ValueError(
            "未偵測到電子發票 QR Code，且傳統發票 OCR 無法辨識出 10 碼發票字軌（如 AB-12345678）。"
            "請確認發票上方字軌清晰完整，或直接手動輸入發票號碼。"
        )

    inv_date, date_warn = _extract_invoice_date(best_lines)
    buyer_ban = _extract_buyer_ban(best_lines)

    warnings: list[str] = []
    if best_fuzzy:
        warnings.append("發票字軌曾套用 OCR 英數字防呆校正，請核對字軌與紙本完全一致。")
    if date_warn:
        warnings.append(date_warn)
    if best_amount_warn:
        warnings.append(best_amount_warn)

    return {
        "invoice_no": best_inv_no,
        "invoice_date": inv_date.isoformat(),
        "random_code": "",
        "sales_amount": best_amount,
        "total_amount": best_amount,
        "buyer_ban": buyer_ban,
        "seller_ban": "",
        "items": [],
        "summary_note": f"傳統發票 {best_inv_no}",
        "has_right_qr": False,
        "raw_qrs": [],
        "invoice_kind": "traditional_ocr",
        "ocr_engine": ocr_engine,
        "ocr_raw_text": raw_text,
        "ocr_warnings": warnings,
    }


def decode_any_invoice_image_bytes(image_bytes: bytes) -> dict[str, Any]:
    """Unified offline invoice decoder: try Taiwan E-Invoice Dual QR first, then fallback to Traditional OCR."""
    try:
        qr_res = decode_invoice_image_bytes(image_bytes)
        return {
            **qr_res,
            "invoice_kind": "einvoice_qr",
            "ocr_engine": None,
            "ocr_raw_text": "",
            "ocr_warnings": [],
        }
    except ValueError:
        return decode_traditional_invoice_image_bytes(image_bytes)
