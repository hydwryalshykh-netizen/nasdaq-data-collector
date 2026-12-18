import os
import glob
import json
import requests
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

# ================= الإعدادات القابلة للتعديل =================
DAILY_DATA_DIR = "daily-data"
RSI_STATE_FILE = "rsi-state.json"
OUTPUT_EXCEL = "rsi-liquid.xlsx"
MIN_VOLUME = 1_000_000          # الحد الأدنى لحجم التداول في كل يوم منذ دخول السهم للداتا
RSI_PERIOD = 14                 # فترة مؤشر RSI
YELLOW_UPPER_LIMIT = 35.0       # الحد الأعلى للمنطقة الصفراء
MAX_DISTANCE_FROM_YELLOW = 5.0  # أقصى مسافة فوق الأصفر الأدنى (اجعلها None لإظهار كل الأسهم المليونية)
# ============================================================


def compute_wilder_rsi(closes, period=14):
    """حساب سلسلة RSI-14 بطريقة Wilder القياسية."""
    if len(closes) < period + 1:
        return []

    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(d, 0.0) for d in deltas]
    losses = [max(-d, 0.0) for d in deltas]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    rsi_values = []
    if avg_loss == 0:
        rsi_values.append(100.0)
    else:
        rs = avg_gain / avg_loss
        rsi_values.append(100.0 - (100.0 / (1.0 + rs)))

    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_loss == 0:
            rsi_values.append(100.0)
        else:
            rs = avg_gain / avg_loss
            rsi_values.append(100.0 - (100.0 / (1.0 + rs)))

    return rsi_values


def analyze_rsi_zones(rsi_series):
    """استخراج القاع الأحمر والأصفر الأدنى والأصفر الأعلى من تاريخ RSI للسهم."""
    if not rsi_series:
        return None

    current_rsi = rsi_series[-1]
    red_bottom = min(rsi_series)

    # القيم الواقعة في المنطقة الصفراء (<= 35) والأعلى من القاع الأحمر
    yellow_vals = sorted(set(round(v, 2) for v in rsi_series if red_bottom < v <= YELLOW_UPPER_LIMIT))

    if yellow_vals:
        yellow_low = yellow_vals[0]
        yellow_high = yellow_vals[-1]
    else:
        # في حال لم يسجل السهم نقاطاً أخرى بين القاع و 35
        below_35 = [v for v in rsi_series if v <= YELLOW_UPPER_LIMIT]
        yellow_low = min(below_35) if below_35 else red_bottom
        yellow_high = max(below_35) if below_35 else red_bottom

    return {
        "current_rsi": round(current_rsi, 2),
        "red_bottom": round(red_bottom, 2),
        "yellow_low": round(yellow_low, 2),
        "yellow_high": round(yellow_high, 2),
    }


def load_daily_history():
    """قراءة جميع ملفات daily-data مرتبة زمنياً وحساب استمرارية الحجم >= مليون منذ دخول السهم."""
    files = sorted(glob.glob(os.path.join(DAILY_DATA_DIR, "*.json")))
    if not files:
        raise FileNotFoundError(f"لا توجد ملفات JSON داخل المجلد: {DAILY_DATA_DIR}")

    symbols_history = {}
    latest_market_date = None

    for filepath in files:
        date_str = os.path.splitext(os.path.basename(filepath))[0]
        with open(filepath, "r", encoding="utf-8") as f:
            payload = json.load(f)

        # دعم صيغة dict أو list في ملفات daily-data
        records = payload.values() if isinstance(payload, dict) else payload

        for item in records:
            if not isinstance(item, dict):
                continue
            sym = item.get("symbol") or item.get("ticker")
            close = item.get("close")
            vol = item.get("volume")

            if not sym or close is None or vol is None:
                continue

            if sym not in symbols_history:
                symbols_history[sym] = {
                    "closes": [],
                    "volumes": [],
                    "last_close": close,
                    "last_date": date_str,
                }

            symbols_history[sym]["closes"].append(float(close))
            symbols_history[sym]["volumes"].append(int(vol))
            symbols_history[sym]["last_close"] = float(close)
            symbols_history[sym]["last_date"] = date_str

        latest_market_date = date_str

    return symbols_history, latest_market_date


def load_rsi_state_if_available():
    """قراءة rsi-state.json إن وُجد لمطابقة حسابات update-rsi.py مباشرة."""
    if not os.path.exists(RSI_STATE_FILE):
        return {}
    try:
        with open(RSI_STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("symbols", data) if isinstance(data, dict) else {}
    except Exception:
        return {}


def build_rows():
    symbols_history, latest_market_date = load_daily_history()
    rsi_state = load_rsi_state_if_available()
    rows = []

    for sym, info in symbols_history.items():
        vols = info["volumes"]
        if not vols:
            continue

        # الشرط الأساسي: كل يوم منذ دخول السهم للداتا يجب أن يكون حجمه >= 1,000,000
        min_vol = min(vols)
        if min_vol < MIN_VOLUME:
            continue

        # استخراج بيانات RSI من rsi-state.json إن توفرت حقولها، وإلا حسابها من السلسلة التاريخية
        state_entry = rsi_state.get(sym, {}) if isinstance(rsi_state, dict) else {}
        if all(k in state_entry for k in ("current_rsi", "red_bottom", "yellow_low", "yellow_high")):
            curr_rsi = round(float(state_entry["current_rsi"]), 2)
            red_b = round(float(state_entry["red_bottom"]), 2)
            yel_l = round(float(state_entry["yellow_low"]), 2)
            yel_h = round(float(state_entry["yellow_high"]), 2)
        else:
            rsi_series = compute_wilder_rsi(info["closes"], RSI_PERIOD)
            zones = analyze_rsi_zones(rsi_series)
            if not zones:
                continue
            curr_rsi = zones["current_rsi"]
            red_b = zones["red_bottom"]
            yel_l = zones["yellow_low"]
            yel_h = zones["yellow_high"]

        distance = round(curr_rsi - yel_l, 2)

        if MAX_DISTANCE_FROM_YELLOW is not None and distance > MAX_DISTANCE_FROM_YELLOW:
            continue

        rows.append({
            "الرمز": sym,
            "السعر": round(info["last_close"], 4),
            "RSI_الحالي": curr_rsi,
            "المسافة_من_الاصفر_الادنى": distance,
            "القاع_الاحمر": red_b,
            "الاصفر_الادنى": yel_l,
            "الاصفر_الاعلى": yel_h,
            "أدنى حجم مليون": min_vol,
            "آخر_يوم_تداول": info["last_date"],
        })

    # الترتيب تصاعدياً حسب المسافة من الأصفر الأدنى (مطابق لملف rsi-liquid.xlsx)
    rows.sort(key=lambda r: r["المسافة_من_الاصفر_الادنى"])
    return rows, latest_market_date


def export_to_excel(rows, filename):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "الشركات ذات حجم مليون فما فوق"
    ws.sheet_view.rightToLeft = True

    headers = [
        "الرمز",
        "السعر",
        "RSI_الحالي",
        "المسافة_من_الاصفر_الادنى",
        "القاع_الاحمر",
        "الاصفر_الادنى",
        "الاصفر_الاعلى",
        "أدنى حجم مليون",
        "آخر_يوم_تداول",
    ]

    # الألوان والخطوط المطابقة لملفك
    navy_fill = PatternFill(start_color="1F3864", end_color="1F3864", fill_type="solid")
    red_fill = PatternFill(start_color="F4B6B6", end_color="F4B6B6", fill_type="solid")
    yellow_fill = PatternFill(start_color="FFE699", end_color="FFE699", fill_type="solid")

    white_bold = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    black_bold = Font(name="Arial", size=10, bold=True, color="000000")
    data_font = Font(name="Arial", size=10, bold=False, color="000000")

    thin_side = Side(style="thin", color="D9D9D9")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    center_align = Alignment(horizontal="center", vertical="center")

    # كتابة صف العناوين
    for col_idx, title in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=title)
        cell.alignment = center_align
        cell.border = border
        if title == "القاع_الاحمر":
            cell.fill = red_fill
            cell.font = black_bold
        elif title in ("الاصفر_الادنى", "الاصفر_الاعلى"):
            cell.fill = yellow_fill
            cell.font = black_bold
        else:
            cell.fill = navy_fill
            cell.font = white_bold

    # كتابة صفوف البيانات
    for row_idx, row_data in enumerate(rows, start=2):
        for col_idx, key in enumerate(headers, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=row_data[key])
            cell.font = data_font
            cell.alignment = center_align
            cell.border = border

    # ضبط عرض الأعمدة
    col_widths = {
        "A": 14,
        "B": 12,
        "C": 13,
        "D": 22,
        "E": 15,
        "F": 15,
        "G": 15,
        "H": 17,
        "I": 16,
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
