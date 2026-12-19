"""
scripts/fill-volume-yahoo.py
============================
الوظيفة: يملأ حقل volume في latest.json و daily-data/YYYY-MM-DD.json من Yahoo Finance
لأي سهم حجمه 0 أو فارغ، دون المساس بالأسعار أو ببقية سكربتات المستودع.
"""

import json
import os
import time
import yfinance as yf

LATEST_FILE = "latest.json"
DAILY_DATA_DIR = "daily-data"
BATCH_SIZE = 100
SLEEP_BETWEEN_BATCHES = 1.5


def to_yahoo_symbol(sym: str) -> str:
    # تحويل صيغة رموز NASDAQ/NYSE إلى صيغة Yahoo (مثل BRK.B -> BRK-B)
    return sym.strip().upper().replace(".", "-")


def fetch_volumes_batch(symbols: list[str]) -> dict[str, int]:
    """يجلب أحدث حجم تداول يومي لمجموعة رموز من Yahoo Finance."""
    if not symbols:
        return {}

    yahoo_map = {to_yahoo_symbol(s): s for s in symbols}
    yahoo_syms = list(yahoo_map.keys())
    volumes: dict[str, int] = {}

    try:
        df = yf.download(
            tickers=yahoo_syms,
            period="5d",
            interval="1d",
            group_by="ticker",
            auto_adjust=False,
            progress=False,
            threads=True,
        )
        if df is None or df.empty:
            return {}

        if len(yahoo_syms) == 1:
            ysym = yahoo_syms[0]
            orig_sym = yahoo_map[ysym]
            if "Volume" in df.columns:
                vol_series = df["Volume"].dropna()
                if not vol_series.empty:
                    volumes[orig_sym] = int(vol_series.iloc[-1])
        else:
            for ysym, orig_sym in yahoo_map.items():
                try:
                    if ysym in df.columns.get_level_values(0):
                        sub = df[ysym]
                        if "Volume" in sub.columns:
                            vol_series = sub["Volume"].dropna()
                            if not vol_series.empty:
                                volumes[orig_sym] = int(vol_series.iloc[-1])
                except Exception:
                    continue
    except Exception as e:
        print(f"تحذير: تعذّر جلب دفعة من Yahoo Finance: {e}")

    return volumes


def update_file_records(filepath: str, volume_lookup: dict[str, int]) -> int:
    if not os.path.exists(filepath):
        return 0

    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)

    updated = 0
    for rec in data.get("records", []):
        sym = rec.get("symbol")
        if sym in volume_lookup and volume_lookup[sym] > 0:
            rec["volume"] = volume_lookup[sym]
            updated += 1

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    return updated


def main():
    if not os.path.exists(LATEST_FILE):
        print(f"الملف {LATEST_FILE} غير موجود — لا يوجد شيء لتحديثه.")
        return

    with open(LATEST_FILE, "r", encoding="utf-8") as f:
        latest_data = json.load(f)

    market_date = latest_data.get("date")
    records = latest_data.get("records", [])

    missing_symbols = [
        r["symbol"]
        for r in records
        if not r.get("volume") or r.get("volume") == 0
    ]

    if not missing_symbols:
        print("جميع الأسهم تحتوي على volume صالح مسبقاً. لا حاجة للجلب من Yahoo.")
        return

    print(f"جلب الحجم (volume) من Yahoo Finance لـ {len(missing_symbols)} سهماً (تاريخ {market_date})...")

    all_volumes: dict[str, int] = {}
    total_batches = (len(missing_symbols) + BATCH_SIZE - 1) // BATCH_SIZE

    for i in range(0, len(missing_symbols), BATCH_SIZE):
        batch = missing_symbols[i : i + BATCH_SIZE]
        batch_num = (i // BATCH_SIZE) + 1
        vols = fetch_volumes_batch(batch)
        all_volumes.update(vols)

        if batch_num % 10 == 0 or batch_num == total_batches:
            print(f"التقدم: دفعة {batch_num}/{total_batches} — تم جلب الحجم لـ {len(all_volumes)} سهماً")

        time.sleep(SLEEP_BETWEEN_BATCHES)

    updated_latest = update_file_records(LATEST_FILE, all_volumes)
    daily_filepath = os.path.join(DAILY_DATA_DIR, f"{market_date}.json") if market_date else ""
    updated_daily = update_file_records(daily_filepath, all_volumes) if daily_filepath else 0

    print(f"اكتمل تحديث الحجم: {updated_latest} سهماً في {LATEST_FILE}، و{updated_daily} سهماً في {daily_filepath}")


if __name__ == "__main__":
    main()
