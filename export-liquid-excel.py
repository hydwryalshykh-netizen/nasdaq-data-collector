import os
import glob
import json
import requests
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

# ================= الإعدادات =================
DAILY_DATA_DIR = "daily-data"
OUTPUT_EXCEL = "rsi-liquid.xlsx"
MIN_VOLUME = 1_000_000  # الحد الأدنى لحجم التداول في كل يوم منذ دخول السهم للداتا
# ============================================


def load_daily_history():
    """قراءة جميع ملفات daily-data من مفتاح records فقط."""
    files = sorted(glob.glob(os.path.join(DAILY_DATA_DIR, "*.json")))
    if not files:
        raise FileNotFoundError(f"لا توجد ملفات JSON داخل المجلد: {DAILY_DATA_DIR}")

    symbols_history = {}
    latest_market_date = None

    for filepath in files:
        date_str = os.path.splitext(os.path.basename(filepath))[0]
        with open(filepath, "r", encoding="utf-8") as f:
            payload = json.load(f)

        if isinstance(payload, dict) and "records" in payload:
            records = payload["records"]
        elif isinstance(payload, list):
            records = payload
        else:
            records = []

        for item in records:
            if not isinstance(item, dict):
                continue

            sym = item.get("symbol") or item.get("ticker")
            close = item.get("close")
            vol = item.get("volume")

            if not sym or close is None or vol is None:
                continue

            vol_int = int(vol)

            # تتبع تشخيصي خاص لـ NVDA لكشف أي يوم فيه حجم شاذ
            if sym == "NVDA" and vol_int < MIN_VOLUME:
                print(f"⚠️ تنبيه NVDA: بتاريخ {date_str} سُجّل الحجم = {vol_int}")

            # تجاهل السجلات الصفرية الناتجة عن أيام العطل أو السحب الناقص
            if vol_int <= 0:
                continue

            if sym not in symbols_history:
                symbols_history[sym] = {
                    "min_volume": vol_int,
                    "min_vol_date": date_str,
                    "last_close": float(close),
                    "last_date": date_str,
                }
            else:
                if vol_int < symbols_history[sym]["min_volume"]:
                    symbols_history[sym]["min_volume"] = vol_int
                    symbols_history[sym]["min_vol_date"] = date_str
                symbols_history[sym]["last_close"] = float(close)
                symbols_history[sym]["last_date"] = date_str

        latest_market_date = date_str

    if "NVDA" in symbols_history:
        nv = symbols_history["NVDA"]
        print(f"🔎 ملخص NVDA: أدنى حجم = {nv['min_volume']} بتاريخ {nv['min_vol_date']} | آخر يوم = {nv['last_date']}")

    return symbols_history, latest_market_date


def build_rows():
    symbols_history, latest_market_date = load_daily_history()
    rows = []

    for sym, info in symbols_history.items():
        if info["min_volume"] < MIN_VOLUME:
            continue

        rows.append({
            "الرمز": sym,
            "السعر": round(info["last_close"], 4),
            "أدنى حجم مليون": info["min_volume"],
            "آخر_يوم_تداول": info["last_date"],
        })

    # ترتيب تنازلي حسب أدنى حجم تداول
    rows.sort(key=lambda r: r["أدنى حجم مليون"], reverse=True)
    return rows, latest_market_date


def export_to_excel(rows, filename):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "الشركات ذات حجم مليون فما فوق"
    ws.sheet_view.rightToLeft = True

    headers = [
        "الرمز",
        "السعر",
        "أدنى حجم مليون",
        "آخر_يوم_تداول",
    ]

    navy_fill = PatternFill(start_color="1F3864", end_color="1F3864", fill_type="solid")
    white_bold = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    data_font = Font(name="Arial", size=10, bold=False, color="000000")

    thin_side = Side(style="thin", color="D9D9D9")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    center_align = Alignment(horizontal="center", vertical="center")

    for col_idx, title in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=title)
        cell.alignment = center_align
        cell.border = border
        cell.fill = navy_fill
        cell.font = white_bold

    for row_idx, row_data in enumerate(rows, start=2):
        for col_idx, key in enumerate(headers, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=row_data[key])
            cell.font = data_font
            cell.alignment = center_align
            cell.border = border

    col_widths = {
        "A": 15,
        "B": 14,
        "C": 20,
        "D": 18,
    }
    for col_letter, width in col_widths.items():
        ws.column_dimensions[col_letter].width = width

    wb.save(filename)
    print(f"✅ تم إنشاء الملف بنجاح: {filename} ({len(rows)} شركة)")


def send_telegram_document(filepath, caption):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        raise ValueError("متغيرات البيئة TELEGRAM_BOT_TOKEN أو TELEGRAM_CHAT_ID غير موجودة!")

    url = f"https://api.telegram.org/bot{token}/sendDocument"
    with open(filepath, "rb") as doc:
        response = requests.post(
            url,
            data={"chat_id": chat_id, "caption": caption},
            files={"document": (os.path.basename(filepath), doc)},
            timeout=30,
        )

    if response.status_code != 200:
        raise RuntimeError(f"فشل إرسال الملف إلى تلغرام: {response.status_code} - {response.text}")

    print("✅ تم إرسال ملف الإكسل إلى تلغرام بنجاح.")


if __name__ == "__main__":
    rows, latest_date = build_rows()
    export_to_excel(rows, OUTPUT_EXCEL)
    caption = (
        f"📊 الشركات ذات حجم تداول مليون فما فوق يومياً\n"
        f"📅 آخر يوم تداول: {latest_date}\n"
        f"🔢 عدد الشركات المطابقة: {len(rows)}"
    )
    send_telegram_document(OUTPUT_EXCEL, caption)
