"""
scripts/audit-data-health.py
============================
الوظيفة: فحص جميع ملفات daily-data/ و latest.json لاكتشاف أي يوم يحتوي على:
- تصفير حجم التداول (volume == 0)
- نقص في الأسعار أو الأسهم القيادية
- نقص حاد في عدد الأسهم مقارنة بالمتوسط
- فجوات في أيام التداول المفقودة
يرسل تقريراً مختصراً إلى تيليجرام ويطبعه في سجل GitHub Actions.
"""

import glob
import json
import os
from datetime import datetime, timedelta
import requests

DAILY_DATA_DIR = "daily-data"
LATEST_FILE = "latest.json"

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

# أسهم قيادية مرجعية للتحقق السريع من سلامة الأسعار والفوليوم
BENCHMARK_SYMBOLS = {"AAPL", "MSFT", "NVDA", "AMZN", "AMD", "META", "GOOGL", "TSLA"}

# عطلات السوق الرسمية (2026) لتجنب اعتبارها أياماً مفقودة
HOLIDAYS = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
    "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
}


def send_telegram(text: str):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            data={"chat_id": TELEGRAM_CHAT_ID, "text": text[:3900]},
            timeout=30,
        )
    except Exception as e:
        print(f"تحذير: فشل إرسال تقرير تيليجرام: {e}")


def check_missing_dates(dates: list[str]) -> list[str]:
    if len(dates) < 2:
        return []
    start = datetime.strptime(dates[0], "%Y-%m-%d")
    end = datetime.strptime(dates[-1], "%Y-%m-%d")
    existing = set(dates)
    missing = []
    cur = start
    while cur <= end:
        d_str = cur.strftime("%Y-%m-%d")
        if cur.weekday() < 5 and d_str not in HOLIDAYS and d_str not in existing:
            missing.append(d_str)
        cur += timedelta(days=1)
    return missing


def audit_single_file(filepath: str, expected_count: int) -> list[str]:
    issues = []
    filename = os.path.basename(filepath)
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        return [f"ملف تالف لا يمكن قراءته ({e})"]

    records = data.get("records", [])
    total = len(records)
    if total == 0:
        return ["الملف فارغ (0 سجلات)"]

    # 1. فحص اكتمال عدد السجلات
    if expected_count > 0 and total < expected_count * 0.85:
        issues.append(f"نقص عدد الأسهم ({total:,} بدل ~{expected_count:,})")

    # 2. فحص نسبة الفوليوم الصفري أو المفقود
    zero_vol = sum(1 for r in records if not r.get("volume") or r.get("volume") == 0)
    zero_vol_pct = (zero_vol / total) * 100
    if zero_vol_pct > 25:
        issues.append(f"خلل بالفوليوم ({zero_vol_pct:.0f}% من الأسهم حجمها 0)")

    # 3. فحص الأسعار الفارغة
    null_close = sum(1 for r in records if not r.get("close") or r.get("close") <= 0)
    null_close_pct = (null_close / total) * 100
    if null_close_pct > 15:
        issues.append(f"أسعار إغلاق مفقودة ({null_close_pct:.0f}%)")

    # 4. فحص الأسهم القيادية
    by_sym = {r.get("symbol"): r for r in records}
    bad_benchmarks = []
    for b in BENCHMARK_SYMBOLS:
        rec = by_sym.get(b)
        if rec:
            if not rec.get("close") or rec.get("close") <= 0 or not rec.get("volume") or rec.get("volume") <= 0:
                bad_benchmarks.append(b)
    if bad_benchmarks:
        issues.append(f"بيانات ناقصة في أسهم قيادية ({', '.join(sorted(bad_benchmarks))})")

    return issues


def main():
    files = sorted(glob.glob(os.path.join(DAILY_DATA_DIR, "????-??-??.json")))
    if not files:
        print("لا توجد ملفات في daily-data/ للفحص.")
        return

    # حساب الوسيط لعدد السجلات كمرجع للمقارنة
    counts = []
    for fp in files:
        try:
            with open(fp, "r", encoding="utf-8") as f:
                counts.append(len(json.load(f).get("records", [])))
        except Exception:
            pass
    counts.sort()
    median_count = counts[len(counts) // 2] if counts else 0

    dates = [os.path.basename(fp).replace(".json", "") for fp in files]
    missing_dates = check_missing_dates(dates)

    broken_days: dict[str, list[str]] = {}
    for fp in files:
        date_str = os.path.basename(fp).replace(".json", "")
        day_issues = audit_single_file(fp, median_count)
        if day_issues:
            broken_days[date_str] = day_issues

    # فحص latest.json
    latest_issue = None
    if not os.path.exists(LATEST_FILE):
        latest_issue = "ملف latest.json غير موجود"
    else:
        with open(LATEST_FILE, "r", encoding="utf-8") as f:
            latest_data = json.load(f)
        if latest_data.get("date") != dates[-1]:
            latest_issue = f"latest.json بتاريخ {latest_data.get('date')} بينما أحدث ملف هو {dates[-1]}"

    # بناء التقرير النهائي
    lines = [
        f"🔍 تقرير فحص صحة البيانات ({len(files)} يوم تداول: من {dates[0]} إلى {dates[-1]})",
        f"المرجع الطبيعي لعدد الأسهم: ~{median_count:,} سهم",
        "----------------------------------------",
    ]

    if not broken_days and not missing_dates and not latest_issue:
        lines.append("✅ جميع الأيام سليمة 100% — الأسعار والفوليوم وعدد الأسهم مكتملة بالكامل.")
    else:
        if missing_dates:
            lines.append(f"⚠️ أيام تداول مفقودة ({len(missing_dates)}): {', '.join(missing_dates)}")
        if latest_issue:
            lines.append(f"⚠️ تنبيه latest.json: {latest_issue}")
        if broken_days:
            lines.append(f"❌ أيام تحتاج إعادة جلب بمحرك ياهو الاحتياطي ({len(broken_days)}):")
            for d, errs in broken_days.items():
                lines.append(f"  • {d}: {' | '.join(errs)}")

    report = "\n".join(lines)
    print(report)
    send_telegram(report)


if __name__ == "__main__":
    main()
