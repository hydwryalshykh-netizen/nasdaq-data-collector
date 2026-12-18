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
REQUEST_TIMEOUT = (5, 10)  # 5 ثوانٍ للاتصال الأولي + 10 ثوانٍ للقراءة


def fetch_symbols_for_exchange(session: requests.Session, exchange: str, retries: int = 1) -> list:
    params = {
        "tableonly": "true",
        "limit": "10000",
        "offset": "0",
        "download": "true",
        "exchange": exchange,
    }
    last_err = None
    for attempt in range(1, retries + 1):
        print(f"[{datetime.now().isoformat()}] محاولة {attempt}/{retries} (مهلة 10 ثوانٍ): {exchange.upper()}...", flush=True)
        try:
            response = session.get(NASDAQ_SCREENER_URL, headers=HEADERS, params=params, timeout=REQUEST_TIMEOUT)
            if response.status_code != 200:
                raise RuntimeError(f"HTTP {response.status_code}: {response.text[:200]}")
            data = response.json()
            if "data" not in data or "rows" not in data["data"]:
                raise RuntimeError("بنية الاستجابة غير متوقعة.")
            rows = data["data"]["rows"]
            print(f"[{datetime.now().isoformat()}] نجاح: {len(rows)} سهماً من {exchange.upper()}.", flush=True)
            return rows
        except Exception as e:
            last_err = e
            print(f"[{datetime.now().isoformat()}] تعذرت المحاولة {attempt} لبورصة {exchange.upper()}: {e}", flush=True)
            if attempt < retries:
                time.sleep(2)
    raise RuntimeError(f"فشل جلب {exchange.upper()} بعد {retries} محاولة: {last_err}")


def fetch_from_nasdaqtrader_fallback() -> list:
    print(f"[{datetime.now().isoformat()}] تفعيل المصدر البديل الرسمي (nasdaqtrader.com)...", flush=True)
    records = []

    r1 = requests.get(NASDAQ_LISTED_URL, timeout=30)
    r1.raise_for_status()
    for line in r1.text.splitlines()[1:]:
        if line.startswith("File Creation Time"):
            continue
        parts = line.split("|")
        if len(parts) >= 4:
            sym, name, test_issue = parts[0].strip(), parts[1].strip(), parts[3].strip()
            if sym and test_issue != "Y":
                records.append({
                    "symbol": sym, "name": name, "last_sale": None, "net_change": None,
                    "change_percent": None, "market_cap": 0.0, "country": "United States",
                    "ipo_year": None, "volume": 0, "sector": None, "industry": None,
                })

    r2 = requests.get(OTHER_LISTED_URL, timeout=30)
    r2.raise_for_status()
    for line in r2.text.splitlines()[1:]:
        if line.startswith("File Creation Time"):
            continue
        parts = line.split("|")
        if len(parts) >= 7:
            sym, name, exch, test_issue = parts[0].strip(), parts[1].strip(), parts[2].strip(), parts[6].strip()
            if sym and exch == "N" and test_issue != "Y":
                records.append({
                    "symbol": sym, "name": name, "last_sale": None, "net_change": None,
                    "change_percent": None, "market_cap": 0.0, "country": "United States",
                    "ipo_year": None, "volume": 0, "sector": None, "industry": None,
                })

    unique = {item["symbol"]: item for item in records}
    result = list(unique.values())
    print(f"[{datetime.now().isoformat()}] نجاح المصدر البديل: {len(result)} سهماً.", flush=True)
    return result


def normalize_symbol_data(raw_rows: list) -> list:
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
    output = {
        "fetched_at": datetime.now().isoformat(),
        "total_symbols": len(data),
        "symbols": data,
    }
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"[{datetime.now().isoformat()}] تم حفظ {len(data)} سهماً بملف {filename}", flush=True)


def main():
    try:
        all_raw_rows = []
        with requests.Session() as session:
            for exchange in TARGET_EXCHANGES:
                rows = fetch_symbols_for_exchange(session, exchange)
                all_raw_rows.extend(rows)
                time.sleep(1)

        unique_rows_dict = {}
        for row in all_raw_rows:
            sym = row.get("symbol")
            if sym and sym not in unique_rows_dict:
                unique_rows_dict[sym] = row

        normalized_data = normalize_symbol_data(list(unique_rows_dict.values()))
        if len(normalized_data) < 3500:
            raise RuntimeError(f"عدد الأسهم أقل من المتوقع: {len(normalized_data)}")

        save_to_file(normalized_data, OUTPUT_FILE)
        print("اكتمل تحديث قائمة السوقين بنجاح.", flush=True)

    except Exception as primary_err:
        print(f"تعذر المصدر الأول (api.nasdaq.com): {primary_err}", flush=True)
        try:
            fallback_data = fetch_from_nasdaqtrader_fallback()
            if len(fallback_data) >= 3500:
                save_to_file(fallback_data, OUTPUT_FILE)
                print("اكتمل التحديث عبر المصدر البديل الرسمي بنجاح.", flush=True)
                return
        except Exception as fallback_err:
            print(f"تعذر المصدر البديل أيضاً: {fallback_err}", flush=True)

        if os.path.exists(OUTPUT_FILE):
            print(f"تنبيه: سيتم الاعتماد على الملف المحلي الحالي {OUTPUT_FILE} دون إيقاف جمع السوق.", flush=True)
            return

        raise RuntimeError(f"فشلت جميع مصادر جلب الرموز: {primary_err}")


if __name__ == "__main__":
    main()
