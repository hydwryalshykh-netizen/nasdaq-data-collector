"""
liquid-daily.py — المحرك الأول اليومي: القائمة الأولى فقط (حجم ≥ 1M كل يوم لـ 30 يوماً).
يعمل 20:15 بتوقيت نيويورك (داخل توقف السوق 20:00–21:00): يجلب أسعار أسهم القائمة الأولى فقط، يحدّث RSI، ويرسل التنبيهات إلى تيليجرام.
ثم يبدأ بعده جمع كل السوق (fetch-finnhub-ohlc.py) ويتجاوز الأسهم التي جلبها هنا (ohlc-data-liquid.json) فلا تتكرر ولا تتلوث بأسعار الجلسة الجديدة.
المتغيرات: FINNHUB_API_KEY  TELEGRAM_BOT_TOKEN  TELEGRAM_CHAT_ID  MARKET_DATE (تاريخ اليوم بنيويورك، يمرّره الـ workflow)  FORCE=1 (اختبار)
"""
import os, sys, json, time
import requests
import market_clock as MC
import alert_liquid as AL
from rsi_engine import advance, norm_symbol

QUOTE_URL = 'https://finnhub.io/api/v1/quote'
DELAY = 1.05
TOK = os.environ.get('TELEGRAM_BOT_TOKEN', ''); CHAT = os.environ.get('TELEGRAM_CHAT_ID', '')

def tg_text(t):
    if not TOK: print(t); return
    requests.post(f'https://api.telegram.org/bot{TOK}/sendMessage', data={'chat_id': CHAT, 'text': t[:3900]}, timeout=30)
def tg_file(p, c):
    if not TOK: print('[ملف]', p, '|', c); return
    with open(p, 'rb') as f: requests.post(f'https://api.telegram.org/bot{TOK}/sendDocument', data={'chat_id': CHAT, 'caption': c[:1000]}, files={'document': f}, timeout=120)

def fetch_quote(sym, key=None):
    key = key or os.environ.get('FINNHUB_API_KEY')
    try:
        r = requests.get(QUOTE_URL, params={'symbol': sym, 'token': key}, timeout=10)
        if r.status_code == 429: time.sleep(60); r = requests.get(QUOTE_URL, params={'symbol': sym, 'token': key}, timeout=10)
        if r.status_code != 200: return None
        d = r.json()
        if d.get('c', 0) == 0 and d.get('o', 0) == 0: return None
        return {'open': d.get('o'), 'high': d.get('h'), 'low': d.get('l'), 'close': d.get('c'), 'previous_close': d.get('pc'), 'timestamp': d.get('t')}
    except requests.exceptions.RequestException as e:
        print(f'تحذير: خطأ اتصال عند {sym}: {e}'); return None

def new_state(close, date, vol):
    return {'last_close': float(close), 'last_date': date, 'median_volume': float(vol or 0), 'dv10': [], 'splits': [], 'pending': [float(close)]}

def run(root='.', fetch=fetch_quote, sleep=time.sleep):
    market_date = os.environ.get('MARKET_DATE') or MC.market_date()
    if os.environ.get('FORCE') != '1' and not MC.is_trading_day(market_date):
        print(f'{market_date} ليس يوم تداول — لا شيء للتنفيذ'); return 0
    P = lambda *a: os.path.join(root, *a)
    lst = AL.load_list(P(AL.LIST_FILE))
    if not lst or not lst.get('ok', True) or not lst.get('symbols'):
        print('liquid-list.json غير موجود/فارغ — يُبنى الآن من daily-data'); lst = AL.build_membership(P('daily-data'))
        if not lst['ok']: tg_text(f'❌ القائمة الأولى: {lst["reason"]}'); return 1
        AL.save_list(lst, P(AL.LIST_FILE))
    syms = lst['symbols']; print(f'[{MC.ny_now().isoformat()}] جلب {len(syms)} سهماً من القائمة الأولى — تاريخ التداول {market_date}')
    quotes, fails = {}, 0
    for i, s in enumerate(syms, 1):
        q = fetch(s)
        if q: quotes[s] = q
        else: fails += 1
        if i % 100 == 0: print(f'التقدم: {i}/{len(syms)} (نجح {len(quotes)}، فشل {fails})')
        sleep(DELAY)
    if syms and fails / len(syms) > 0.3:
        msg = f'❌ القائمة الأولى: نسبة فشل الجلب {fails}/{len(syms)} — لم يُحدَّث RSI'; print(msg); tg_text(msg); return 1
    json.dump({'fetched_at': MC.ny_now().isoformat(), 'market_date': market_date, 'total_requested': len(syms), 'total_success': len(quotes), 'total_failed': fails,
               'ohlc_data': quotes}, open(P('ohlc-data-liquid.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    # --- تحديث RSI
    sp = P('rsi-state.json'); state = json.load(open(sp, encoding='utf-8')) if os.path.exists(sp) else {}
    meta = state.pop('__meta__', {}); upd = skipped = new = 0
    for s, q in quotes.items():
        k = norm_symbol(s); st = state.get(k); close = q.get('close')
        if not close or close <= 0: continue
        if MC.is_new_session(q.get('timestamp'), market_date): skipped += 1; continue      # سعر جلسة جديدة: يُتجاوز (يُسدّ غداً بـ previous_close)
        if st is None: state[k] = new_state(close, market_date, lst.get('min_volume', {}).get(s)); new += 1
        elif advance(st, close, market_date, None, q.get('previous_close')): upd += 1
    state['__meta__'] = meta
    json.dump(state, open(sp, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':')); state.pop('__meta__')
    roster = AL.rows(lst, state, market_date); al = AL.alerts(roster)
    xl = P('rsi-liquid.xlsx'); AL.write_xlsx(xl, roster, al)
    cap = (f'📊 القائمة الأولى (حجم ≥ 1M كل يوم لـ 30 يوماً) — {market_date}\nالأسهم: {len(roster):,} | {AL.LABEL}: {len(al)}'
           + (f'\n⚠️ تُرك {skipped} سهم لأن سعره من الجلسة الجديدة' if skipped else '') + (f'\n⚠️ فشل جلب {fails}' if fails else ''))
    print(cap); tg_file(xl, cap); return 0

if __name__ == '__main__': sys.exit(run(os.environ.get('REPO_ROOT', '.')))
