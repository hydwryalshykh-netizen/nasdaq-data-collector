"""
scripts/fetch-nasdaq-symbols.py

الوظيفة: جلب قائمة كل رموز وأسماء الشركات المُدرجة حالياً في بورصتي NASDAQ و NYSE،
من API الرسمي لـ nasdaq.com بمهلة 3 دقائق (180 ثانية) مع مصدر بديل رسمي (nasdaqtrader.com)
وإعادة محاولة تلقائية، وتوحيدها في ملف symbols-reference.json دون إيقاف جمع السوق.
"""

import os
import json
import time
from datetime import datetime
import requests

NASDAQ_SCREENER_URL = "https://api.nasdaq.com/api/screener/stocks"
NASDAQ_LISTED_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
OTHER_LISTED_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"

HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-US,en;q=0.9",
    "origin": "https://www.nasdaq.com",
    "referer": "https://www.nasdaq.com/",
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
}

OUTPUT_FILE = "symbols-reference.json"
TARGET_EXCHANGES = ["nasdaq", "nyse"]
REQUEST_TIMEOUT = (30, 180)  # 30 ثانية للاتصال الأولي + 180 ثانية (3 دقائق) لقراءة الاستجابة


def fetch_symbols_for_exchange(session: requests.Session, exchange: str, retries: int = 3) -> list:
    """جلب بيانات الأسهم لبورصة محددة من الـ API الرسمي لـ NASDAQ مع مهلة 3 دقائق وإعادة المحاولة"""
    params = {
        "tableonly": "true",
        "limit": "10000",
        "offset": "0",
        "download": "true",
        "exchange": exchange,
    }

    last_err = None
    for attempt in range(1, retries + 1):
        print(
            f"[{datetime.now().isoformat()}] محاولة {attempt}/{retries} (مهلة 3 دقائق): "
            f"جاري الاتصال بـ API لجلب بورصة {exchange.upper()}..."
        )
        try:
            response = session.get(
                NASDAQ_SCREENER_URL,
                headers=HEADERS,
                params=params,
                timeout=REQUEST_TIMEOUT,
            )
            if response.status_code != 200:
                raise RuntimeError(f"رمز الحالة {response.status_code}: {response.text[:200]}")

            data = response.json()
            if "data" not in data or "rows" not in data["data"]:
                raise RuntimeError("بنية الاستجابة غير متوقعة.")

            rows = data["data"]["rows"]
            print(f"[{datetime.now().isoformat()}] نجاح: تم جلب {len(rows)} سهماً من بورصة {exchange.upper()}.")
            return rows

        except Exception as e:
            last_err = e
            print(f"[{datetime.now().isoformat()}] تعذرت المحاولة {attempt} لبورصة {exchange.upper()}: {e}")
            if attempt < retries:
                time.sleep(attempt * 10)

    raise RuntimeError(f"فشل جلب بورصة {exchange.upper()} بعد {retries} محاولات: {last_err}")


def fetch_from_nasdaqtrader_fallback() -> list:
    """مصدر بديل رسمي وسريع من nasdaqtrader.com في حال حظر أو بطء api.nasdaq.com"""
    print(f"[{datetime.now().isoformat()}] تفعيل المصدر البديل الرسمي (nasdaqtrader.com)...")
    records = []

    # 1) أسهم NASDAQ
    r1 = requests.get(NASDAQ_LISTED_URL, timeout=60)
    r1.raise_for_status()
    for line in r1.text.splitlines()[1:]:
        if line.startswith("File Creation Time"):
            continue
        parts = line.split("|")
        if len(parts) >= 4:
            sym = parts[0].strip()
            name = parts[1].strip()
            test_issue = parts[3].strip()
            if sym and test_issue != "Y":
                records.append({
                    "symbol": sym,
                    "name": name,
                    "last_sale": None,
                    "net_change": None,
                    "change_percent": None,
                    "market_cap": 0.0,
                    "country": "United States",
                    "ipo_year": None,
                    "volume": 0,
                    "sector": None,
                    "industry": None,
                })

    # 2) أسهم NYSE (رمز البورصة N في ملف otherlisted.txt)
    r2 = requests.get(OTHER_LISTED_URL, timeout=60)
    r2.raise_for_status()
    for line in r2.text.splitlines()[1:]:
        if line.startswith("File Creation Time"):
            continue
        parts = line.split("|")
        if len(parts) >= 7:
            sym = parts[0].strip()
            name = parts[1].strip()
            exch = parts[2].strip()
            test_issue = parts[6].strip()
            if sym and exch == "N" and test_issue != "Y":
                records.append({
                    "symbol": sym,
                    "name": name,
                    "last_sale": None,
                    "net_change": None,
                    "change_percent": None,
                    "market_cap": 0.0,
                    "country": "United States",
                    "ipo_year": None,
                    "volume": 0,
                    "sector": None,
                    "industry": None,
                })

    unique = {}
    for item in records:
        if item["symbol"] not in unique:
            unique[item["symbol"]] = item

    result = list(unique.values())
    print(f"[{datetime.now().isoformat()}] نجاح المصدر البديل: {len(result)} سهماً (NASDAQ + NYSE).")
    return result


def normalize_symbol_data(raw_rows: list) -> list:
    """تنظيف وتنسيق البيانات وتحويل القيم العددية لمعالجة الشوائب"""
    normalized = []

    for row in raw_rows:
        try:
            symbol = str(row.get("symbol", "")).strip()
            if not symbol:
                continue

            last_sale_raw = str(row.get("lastsale", "0")).replace("$", "").replace(",", "").strip()
            last_sale = float(last_sale_raw) if last_sale_raw and last_sale_raw != "N/A" else None

            pct_change_raw = str(row.get("pctchange", "0%")).replace("%", "").replace(",", "").strip()
            pct_change = float(pct_change_raw) if pct_change_raw and pct_change_raw != "N/A" else None

            market_cap_raw = str(row.get("marketCap", "0")).replace(",", "").strip()
            market_cap = float(market_cap_raw) if market_cap_raw and market_cap_raw != "N/A" else 0.0

            volume_raw = str(row.get("volume", "0")).replace(",", "").strip()
            volume = int(volume_raw) if volume_raw and volume_raw != "N/A" else 0

            sector = str(row.get("sector", "")).strip() or None
            industry = str(row.get("industry", "")).strip() or None

            normalized.append({
                "symbol": symbol,
                "name": str(row.get("name", "")).strip(),
                "last_sale": last_sale,
                "net_change": row.get("netchange"),
                "change_percent": pct_change,
                "market_cap": market_cap,
                "country": str(row.get("country", "")).strip(),
                "ipo_year": row.get("ipoyear"),
                "volume": volume,
                "sector": sector,
                "industry": industry,
            })
        except (ValueError, AttributeError):
            continue

    return normalized


def save_to_file(data: list, filename: str):
    """حفظ البيانات الموحدة بنفس البنية المعتمدة للمستودع"""
    output = {
        "fetched_at": datetime.now().isoformat(),
        "total_symbols": len(data),
        "symbols": data,
    }

    with open(filename, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"[{datetime.now().isoformat()}] تم حفظ {len(data)} سهماً (NASDAQ + NYSE) بملف {filename}")


def main():
    try:
        all_raw_rows = []
        with requests.Session() as session:
            for exchange in TARGET_EXCHANGES:
                rows
