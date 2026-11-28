"""Offline Taiwan E-Invoice (財政部電子發票證明聯) Dual QR Code decoder.

Supports decoding directly from raw image bytes using zxing-cpp + OpenCV
with multi-pass image enhancement, plus pure payload parsing of Left + Right QR strings.
"""
import base64
import io
import re
from datetime import date
from typing import Any, Optional

import cv2
import numpy as np
import zxingcpp
from PIL import Image, ImageOps

LEFT_QR_PATTERN = re.compile(r"^[A-Z]{2}\d{8}\d{7}.{4}[0-9A-Fa-f]{8}[0-9A-Fa-f]{8}")


def _decode_item_name(raw_name: str, encoding_flag: str) -> str:
    s = raw_name.strip()
    if not s:
        return ""
    if encoding_flag == "2":
        # Base64 encoded item name
        try:
            padded = s + "=" * ((4 - len(s) % 4) % 4)
            raw_bytes = base64.b64decode(padded)
            for enc in ("utf-8", "big5", "cp950"):
                try:
                    return raw_bytes.decode(enc).strip()
                except UnicodeDecodeError:
                    continue
        except Exception:
            return s
    return s


def _parse_item_triplets(tokens: list[str], encoding_flag: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    i = 0
    while i + 2 < len(tokens):
        name = _decode_item_name(tokens[i], encoding_flag)
        qty_raw = tokens[i + 1].strip()
        price_raw = tokens[i + 2].strip()
        try:
            qty = float(qty_raw)
            unit_price = float(price_raw)
        except ValueError:
            i += 1
            continue
        if name:
            items.append(
                {
                    "name": name,
                    "qty": int(qty) if qty.is_integer() else round(qty, 2),
                    "unit_price": round(unit_price, 2),
                    "subtotal": round(qty * unit_price, 2),
                }
            )
        i += 3
    return items


def parse_tw_einvoice_qrs(qr_texts: list[str]) -> dict[str, Any]:
    """Parse one or two Taiwan e-invoice QR strings (Left QR + optional Right QR)."""
    cleaned = [t.strip() for t in qr_texts if t and t.strip()]
    left_qr: Optional[str] = None
    right_qr: Optional[str] = None

    for t in cleaned:
        if LEFT_QR_PATTERN.match(t) and len(t) >= 77:
            left_qr = t
        elif t.startswith("**"):
            right_qr = t

    if not left_qr:
        raise ValueError(
            "未偵測到符合台灣電子發票格式（左 QR Code 77 碼標準表頭）的內容。"
            "請確認照片包含發票下方的左右兩個 QR Code 且光線清晰。"
        )

    invoice_no = left_qr[0:10].upper()
    roc_date_str = left_qr[10:17]
    random_code = left_qr[17:21]
    sales_hex = left_qr[21:29]
    total_hex = left_qr[29:37]
    buyer_ban = left_qr[37:45]
    seller_ban = left_qr[45:53]

    try:
        roc_year = int(roc_date_str[0:3])
        month = int(roc_date_str[3:5])
        day = int(roc_date_str[5:7])
        invoice_date = date(roc_year + 1911, month, day)
    except ValueError as exc:
        raise ValueError(f"發票日期格式異常: {roc_date_str}") from exc

    sales_amount = int(sales_hex, 16)
    total_amount = int(total_hex, 16)
    final_amount = total_amount if total_amount > 0 else sales_amount

    # Parse product line items from left_qr[77:] + right_qr[2:]
    encoding_flag = "1"
    raw_item_tokens: list[str] = []

    tail = left_qr[77:]
    if tail:
        parts = tail.split(":")
        # Expected structure after 77 chars:
        # ['', '**********', left_cnt, total_cnt, enc_flag, name1, qty1, price1, ...]
        # Find the '**********' marker or first non-empty token
        star_idx = -1
        for idx, p in enumerate(parts):
            if p.startswith("***"):
                star_idx = idx
                break
        if star_idx >= 0 and star_idx + 4 <= len(parts):
            encoding_flag = parts[star_idx + 3].strip() or "1"
            raw_item_tokens.extend(parts[star_idx + 4 :])
        elif len(parts) > 5:
            encoding_flag = parts[4].strip() or "1"
            raw_item_tokens.extend(parts[5:])

    if right_qr:
        r_body = right_qr[2:]
        if r_body.startswith(":"):
            r_body = r_body[1:]
        r_parts = r_body.split(":")
        # If the last token of left QR was split mid-name and right QR continues without leading colon
        if raw_item_tokens and len(raw_item_tokens) % 3 != 0 and not right_qr[2:].startswith(":"):
            raw_item_tokens[-1] = raw_item_tokens[-1] + r_parts[0]
            raw_item_tokens.extend(r_parts[1:])
        else:
            raw_item_tokens.extend(r_parts)

    items = _parse_item_triplets([t for t in raw_item_tokens if t != ""], encoding_flag)

    if items:
        item_summary = "、".join(
            f"{it['name']}x{it['qty']}" if it["qty"] != 1 else it["name"]
            for it in items[:6]
        )
        if len(items) > 6:
            item_summary += f" 等共{len(items)}項"
    else:
        item_summary = f"電子發票 {invoice_no}"

    return {
        "invoice_no": invoice_no,
        "invoice_date": invoice_date.isoformat(),
        "random_code": random_code,
        "sales_amount": sales_amount,
        "total_amount": final_amount,
        "buyer_ban": "" if buyer_ban == "00000000" else buyer_ban,
        "seller_ban": seller_ban,
        "items": items,
        "summary_note": item_summary,
        "has_right_qr": right_qr is not None,
        "raw_qrs": cleaned,
    }


def _extract_qrs_with_zxing(img: np.ndarray) -> list[str]:
    results = zxingcpp.read_barcodes(img, formats=zxingcpp.BarcodeFormat.QRCode)
    return [r.text for r in results if r.text]


def _extract_qrs_with_cv2(img: np.ndarray) -> list[str]:
    detector = cv2.QRCodeDetector()
    try:
        ok, decoded_info, _, _ = detector.detectAndDecodeMulti(img)
        if ok and decoded_info:
            return [s for s in decoded_info if s]
    except Exception:
        pass
    try:
        val, _, _ = detector.detectAndDecode(img)
        if val:
            return [val]
    except Exception:
        pass
    return []


def decode_invoice_image_bytes(image_bytes: bytes) -> dict[str, Any]:
    """Decode a Taiwan e-invoice photo completely offline from raw bytes."""
    try:
        pil_img = Image.open(io.BytesIO(image_bytes))
        pil_img = ImageOps.exif_transpose(pil_img).convert("RGB")
    except Exception as exc:
        raise ValueError(f"無法讀取圖片檔案：{exc}") from exc

    rgb = np.array(pil_img)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    # Build progressive preprocessing candidates (fast first, then enhanced)
    h, w = gray.shape
    candidates: list[np.ndarray] = [rgb, gray]

    # CLAHE contrast boost for dim / shadowy receipt photos
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    candidates.append(enhanced)

    # Bottom half crop (Taiwan e-invoice QR codes are typically in the lower half)
    if h >= 400:
        bottom = enhanced[int(h * 0.35) :, :]
        candidates.append(bottom)
        # Upscale small QR regions
        if w < 1400:
            candidates.append(cv2.resize(bottom, None, fx=1.6, fy=1.6, interpolation=cv2.INTER_CUBIC))

    # Adaptive threshold for uneven lighting / crumpled paper
    blur = cv2.GaussianBlur(enhanced, (3, 3), 0)
    thresh = cv2.adaptiveThreshold(
        blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 8
    )
    candidates.append(thresh)

    # Sharpened grayscale
    kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]])
    candidates.append(cv2.filter2D(enhanced, -1, kernel))

    found_texts: set[str] = set()
    has_left = False
    has_right = False

    for img_variant in candidates:
        for txt in _extract_qrs_with_zxing(img_variant):
            t = txt.strip()
            if t:
                found_texts.add(t)
                if LEFT_QR_PATTERN.match(t):
                    has_left = True
                elif t.startswith("**"):
                    has_right = True
        if has_left and has_right:
            break

    # Fallback: try OpenCV QRCodeDetector & 90-degree rotations if left QR still missing
    if not has_left:
        for rot in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE):
            rotated = cv2.rotate(enhanced, rot)
            for txt in _extract_qrs_with_zxing(rotated) + _extract_qrs_with_cv2(rotated):
                t = txt.strip()
                if t:
                    found_texts.add(t)
                    if LEFT_QR_PATTERN.match(t):
                        has_left = True
                    elif t.startswith("**"):
                        has_right = True
            if has_left and has_right:
                break

    if not found_texts:
        raise ValueError("圖片中無法辨識出任何 QR Code，請嘗試靠近對焦並保持光線均勻後重拍。")

    return parse_tw_einvoice_qrs(list(found_texts))
