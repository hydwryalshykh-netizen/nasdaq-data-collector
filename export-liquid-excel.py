from datetime import datetime
import glob
import json
import os
import re
import time
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
import requests

# ================= الإعدادات =================
DAILY_DATA_DIR = "daily-data"
OUTPUT_EXCEL = "rsi-liquid.xlsx"
MIN_VOLUME = (
    1_000_000  # الحد الأدنى لحجم التداول في كل يوم منذ دخول السهم للداتا
)
RSI_PERIOD = 14
# ============================================


def parse_file_date(filepath):
  """
    استخراج التاريخ الحقيقي من اسم الملف وتحويله إلى كائن date
    لضمان الترتيب الزمني الصحيح 100% وتجاهل أي ملفات جانبية غير مؤرخة.
    """
  basename = os.path.splitext(os.path.basename(filepath))[0]
  match = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", basename)
  if not match:
    return None, None
  year, month, day = map(int, match.groups())
  try:
    dt = datetime(year, month, day).date()
    return dt, dt.strftime("%Y-%m-%d")
  except ValueError:
    return None, None


def calculate_wilder_rsi_series(closes, dates, period=14):
  """
    حساب سلسلة Wilder's RSI (14) من أسعار الإغلاق مباشرة.
    تُعتمد كل قيم RSI الناتجة بالكامل بدون قص أي أيام إضافية.
    """
  if len(closes) <= period:
    return []

  deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
  gains = [max(d, 0.0) for d in deltas]
  losses = [max(-d, 0.0) for d in deltas]

  avg_gain = sum(gains[:period]) / period
  avg_loss = sum(losses[:period]) / period

  rsi_points = []

  if avg_loss == 0:
    first_rsi = 100.0
  else:
    rs = avg_gain / avg_loss
    first_rsi = 100.0 - (100.0 / (1.0 + rs))
  rsi_points.append((dates[period], round(first_rsi, 2)))

  for i in range(period, len(deltas)):
    avg_gain = ((avg_gain * (period - 1)) + gains[i]) / period
    avg_loss = ((avg_loss * (period - 1)) + losses[i]) / period

    if avg_loss == 0:
      rsi_val = 100.0
    else:
      rs = avg_gain / avg_loss
      rsi_val = 100.0 - (100.0 / (1.0 + rs))

    rsi_points.append((dates[i + 1], round(rsi_val, 2)))

  return rsi_points


def percentile_linear(sorted_vals, p):
  """حساب المئين الإحصائي بدقة بدون الحاجة لمكتبات خارجية."""
  n = len(sorted_vals)
  if n == 0:
    return 0.0
  if n == 1:
    return float(sorted_vals[0])

  k = (n - 1) * (p / 100.0)
  f = int(k)
  c = min(f + 1, n - 1)
  if f == c:
    return float(sorted_vals[f])
  return float(sorted_vals[f] + (k - f) * (sorted_vals[c] - sorted_vals[f]))


def find_bounce_lows(values, stock_median):
  """
    استخراج قيعان الارتداد الفعلية (Swing Lows):
    النقاط التي هبط إليها RSI ثم انعكس وصعد بعدها (نافذة يومين قبل ويومين بعد)
    بشرط أن تكون في النصف السفلي من حركة السهم نفسه (<= الوسيط).
    """
  bounce_lows = []
  n = len(values)
  for i in range(2, n - 2):
    curr = values[i]
    if curr > stock_median:
      continue

    neighbors = [values[i - 2], values[i - 1], values[i + 1], values[i + 2]]
    if curr <= min(neighbors) and curr < max(neighbors):
      bounce_lows.append(curr)

  return bounce_lows


def analyze_rsi_zones(rsi_points):
  """
    استخراج الأحمر (أقل RSI في الداتا) والأصفر (نطاق 70% من قيعان الارتداد الفعلية)
    وتصنيف الوضع الحالي للسهم.
    """
  if not rsi_points:
    return None

  min_date, min_rsi = min(rsi_points, key=lambda x: x[1])

  values = [val for _, val in rsi_points]
  sorted_all = sorted(values)
  stock_median = percentile_linear(sorted_all, 50)

  bounce_lows = find_bounce_lows(values, stock_median)

  if len(bounce_lows) >= 5:
    target_sample = sorted(bounce_lows)
  else:
    lower_half = [v for v in values if v <= stock_median]
    target_sample = sorted(lower_half) if lower_half else sorted_all

  yellow_low = round(percentile_linear(target_sample, 15), 2)
  yellow_high = round(percentile_linear(target_sample, 85), 2)
  current_rsi = round(values[-1], 2)

  if current_rsi <= min_rsi + 1.0:
    zone = "أحمر"
    priority = 1
  elif current_rsi < yellow_low:
    zone = "تحت الأصفر"
    priority = 2
  elif yellow_low <= current_rsi <= yellow_high:
    zone = "أصفر"
    priority = 3
  else:
    zone = "عادي"
    priority = 4

  return {
      "current_rsi": current_rsi,
      "yellow_low": yellow_low,
      "yellow_high": yellow_high,
      "red_rsi": min_rsi,
      "red_date": min_date,
      "bounce_count": len(bounce_lows),
      "zone": zone,
      "priority": priority,
  }


def load_daily_history():
  """قراءة جميع ملفات daily-data مرتبة زمنياً حسب التاريخ الحقيقي."""
  raw_files = glob.glob(os.path.join(DAILY_DATA_DIR, "*.json"))
  if not raw_files:
    raise FileNotFoundError(f"لا توجد ملفات JSON داخل المجلد: {DAILY_DATA_DIR}")

  dated_files = []
  for fp in raw_files:
    dt_obj, norm_date = parse_file_date(fp)
    if dt_obj is not None:
      dated_files.append((dt_obj, norm_date, fp))
    else:
      print(f"ℹ️ تجاهل ملف غير مؤرخ: {os.path.basename(fp)}")

  # ترتيب زمني حقيقي من الأقدم للأحدث
  dated_files.sort(key=lambda x: x[0])

  symbols_history = {}
  latest_market_date = None

  for _, date_str, filepath in dated_files:
    with open(filepath, "r", encoding="utf-8") as f:
      payload = json.load(f)

    if isinstance(payload, dict) and "records" in payload:
      records = payload["records"]
    elif isinstance(payload, list):
      records = payload
    else:
      records = []

    seen_in_day = set()

    for item in records:
      if not isinstance(item, dict):
        continue

      sym = item.get("symbol") or item.get("ticker")
      close = item.get("close")
      vol = item.get("volume")

      if not sym or close is None or vol is None:
        continue

      sym = str(sym).strip().upper()
      if sym in seen_in_day:
        continue

      vol_int = int(vol)
      close_float = float(close)

      if sym == "NVDA" and vol_int < MIN_VOLUME:
        print(f"⚠️ تنبيه NVDA: بتاريخ {date_str} سُجّل الحجم = {vol_int}")

      # تجاهل السجلات الصفرية الناتجة عن أيام العطل أو السحب الناقص
      if vol_int <= 0 or close_float <= 0:
        continue

      seen_in_day.add(sym)

      if sym not in symbols_history:
        symbols_history[sym] = {
            "min_volume": vol_int,
            "min_vol_date": date_str,
            "last_close": close_float,
            "last_date": date_str,
            "dates": [date_str],
            "closes": [close_float],
        }
      else:
        if vol_int < symbols_history[sym]["min_volume"]:
          symbols_history[sym]["min_volume"] = vol_int
          symbols_history[sym]["min_vol_date"] = date_str
        symbols_history[sym]["last_close"] = close_float
        symbols_history[sym]["last_date"] = date_str
        symbols_history[sym]["dates"].append(date_str)
        symbols_history[sym]["closes"].append(close_float)

    latest_market_date = date_str

  # طباعة تشخيصية للتحقق من MU و NVDA
  for check_sym in ("NVDA", "MU"):
    if check_sym in symbols_history:
      info = symbols_history[check_sym]
      last_5 = list(zip(info["dates"][-5:], info["closes"][-5:]))
      print(
          f"🔎 {check_sym}: آخر سعر = {info['last_close']} بتاريخ"
          f" {info['last_date']} | آخر 5 جلسات: {last_5}"
      )

  return symbols_history, latest_market_date


def build_rows():
  symbols_history, latest_market_date = load_daily_history()
  rows = []

  for sym, info in symbols_history.items():
    if info["min_volume"] < MIN_VOLUME:
      continue

    rsi_points = calculate_wilder_rsi_series(
        info["closes"], info["dates"], period=RSI_PERIOD
    )
    zones = analyze_rsi_zones(rsi_points)

    if zones is None:
      continue

    rows.append({
        "الرمز": sym,
        "السعر": round(info["last_close"], 4),
        "RSI الحالي": zones["current_rsi"],
        "أصفر أدنى": zones["yellow_low"],
        "أصفر أعلى": zones["yellow_high"],
        "أدنى RSI (أحمر)": zones["red_rsi"],
        "تاريخ الأحمر": zones["red_date"],
        "عدد الارتدادات": zones["bounce_count"],
        "الحالة": zones["zone"],
        "أدنى حجم مليون": info["min_volume"],
        "آخر_يوم_تداول": info["last_date"],
        "_priority": zones["priority"],
    })

  rows.sort(key=lambda r: (r["_priority"], -r["أدنى حجم مليون"]))
  return rows, latest_market_date


def export_to_excel(rows, filename):
  wb = openpyxl.Workbook()
  ws = wb.active
  ws.title = "الشركات ذات حجم مليون فما فوق"
  ws.sheet_view.rightToLeft = True

  headers = [
      "الرمز",
      "السعر",
      "RSI الحالي",
      "أصفر أدنى",
      "أصفر أعلى",
      "أدنى RSI (أحمر)",
      "تاريخ الأحمر",
      "عدد الارتدادات",
      "الحالة",
      "أدنى حجم مليون",
      "آخر_يوم_تداول",
  ]

  navy_fill = PatternFill(
      start_color="1F3864", end_color="1F3864", fill_type="solid"
  )
  red_fill = PatternFill(
      start_color="FFC7CE", end_color="FFC7CE", fill_type="solid"
  )
  orange_fill = PatternFill(
      start_color="FCE4D6", end_color="FCE4D6", fill_type="solid"
  )
  yellow_fill = PatternFill(
      start_color="FFF2CC", end_color="FFF2CC", fill_type="solid"
  )

  white_bold = Font(name="Arial", size=10, bold=True, color="FFFFFF")
  data_font = Font(name="Arial", size=10, bold=False, color="000000")
  red_font = Font(name="Arial", size=10, bold=True, color="9C0006")
  yellow_font = Font(name="Arial", size=10, bold=True, color="9C6500")

  thin_side = Side(style="thin", color="D9D9D9")
  border = Border(
      left=thin_side, right=thin_side, top=thin_side, bottom=thin_side
  )
  center_align = Alignment(horizontal="center", vertical="center")

  for col_idx, title in enumerate(headers, start=1):
    cell = ws.cell(row=1, column=col_idx, value=title)
    cell.alignment = center_align
    cell.border = border
    cell.fill = navy_fill
    cell.font = white_bold

  for row_idx, row_data in enumerate(rows, start=2):
    status = row_data["الحالة"]
    row_fill = None
    row_font = data_font

    if status == "أحمر":
      row_fill = red_fill
      row_font = red_font
    elif status == "تحت الأصفر":
      row_fill = orange_fill
      row_font = red_font
    elif status == "أصفر":
      row_fill = yellow_fill
      row_font = yellow_font

    for col_idx, key in enumerate(headers, start=1):
      cell = ws.cell(row=row_idx, column=col_idx, value=row_data[key])
      cell.font = row_font
      cell.alignment = center_align
      cell.border = border
      if row_fill:
        cell.fill = row_fill

  col_widths = {
      "A": 13,
      "B": 13,
      "C": 14,
      "D": 14,
      "E": 14,
      "F": 18,
      "G": 16,
      "H": 16,
      "I": 15,
      "J": 19,
      "K": 17,
  }
  for col_letter, width in col_widths.items():
    ws.column_dimensions[col_letter].width = width

  wb.save(filename)
  print(f"✅ تم إنشاء الملف بنجاح: {filename} ({len(rows)} شركة)")


def send_telegram_document(filepath, caption, max_retries=5):
  token = os.environ.get("TELEGRAM_BOT_TOKEN")
  chat_id = os.environ.get("TELEGRAM_CHAT_ID")

  if not token or not chat_id:
    raise ValueError(
        "متغيرات البيئة TELEGRAM_BOT_TOKEN أو TELEGRAM_CHAT_ID غير موجودة!"
    )

  url = f"https://api.telegram.org/bot{token}/sendDocument"

  for attempt in range(1, max_retries + 1):
    try:
      with open(filepath, "rb") as doc:
        response = requests.post(
            url,
            data={"chat_id": chat_id, "caption": caption},
            files={"document": (os.path.basename(filepath), doc)},
            timeout=60,
        )

      if response.status_code == 200:
        print("✅ تم إرسال ملف الإكسل إلى تلغرام بنجاح.")
        return

      print(
          f"⚠️ محاولة {attempt}/{max_retries} فشلت بكود {response.status_code}:"
          f" {response.text}"
      )
    except requests.exceptions.RequestException as e:
      print(f"⚠️ انقطع الاتصال في المحاولة {attempt}/{max_retries}: {e}")

    if attempt < max_retries:
      wait_sec = attempt * 3
      print(f"⏳ إعادة المحاولة بعد {wait_sec} ثوانٍ...")
      time.sleep(wait_sec)

  raise RuntimeError(
      f"فشل إرسال الملف إلى تلغرام بعد {max_retries} محاولات متتالية."
  )


if __name__ == "__main__":
  rows, latest_date = build_rows()
  export_to_excel(rows, OUTPUT_EXCEL)

  red_count = sum(1 for r in rows if r["الحالة"] == "أحمر")
  below_yellow_count = sum(1 for r in rows if r["الحالة"] == "تحت الأصفر")
  yellow_count = sum(1 for r in rows if r["الحالة"] == "أصفر")

  caption = (
      "📊 تحليل RSI ومناطق الارتداد للشركات عالية السيولة\n"
      f"📅 آخر يوم تداول: {latest_date}\n"
      f"🔢 إجمالي الشركات: {len(rows)}\n"
      f"🔴 منطقة حمراء: {red_count}\n"
      f"🟠 تحت الأصفر: {below_yellow_count}\n"
      f"🟡 منطقة صفراء: {yellow_count}"
  )
  send_telegram_document(OUTPUT_EXCEL, caption)
