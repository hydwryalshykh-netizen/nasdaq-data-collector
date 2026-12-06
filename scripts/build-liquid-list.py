"""
build-liquid-list.py — يبني «القائمة الأولى» (الحجم ≥ 1M في كل يوم من آخر 30 يوم تداول) من daily-data ويحفظها في liquid-list.json.
يعمل كل أحد (عطلة السوق) عبر liquid-weekly.yml، وتُستعمل طوال الاثنين–الجمعة. يرسل ملخص التغيّر + ملف القائمة إلى تيليجرام.
"""
import os, sys, json
import requests
import alert_liquid as AL

TOK = os.environ.get('TELEGRAM_BOT_TOKEN', ''); CHAT = os.environ.get('TELEGRAM_CHAT_ID', '')
def tg_text(t):
    if not TOK: print(t); return
    requests.post(f'https://api.telegram.org/bot{TOK}/sendMessage', data={'chat_id': CHAT, 'text': t[:3900]}, timeout=30)
def tg_file(p, c):
    if not TOK: print('[ملف]', p); return
    with open(p, 'rb') as f: requests.post(f'https://api.telegram.org/bot{TOK}/sendDocument', data={'chat_id': CHAT, 'caption': c[:1000]}, files={'document': f}, timeout=120)

def main(root='.'):
    daily = os.path.join(root, 'daily-data'); out = os.path.join(root, AL.LIST_FILE)
    old = AL.load_list(out); lst = AL.build_membership(daily)
    if not lst['ok']:
        msg = f'❌ تعذّر بناء القائمة الأولى: {lst["reason"]}'; print(msg); tg_text(msg); sys.exit(1)
    AL.save_list(lst, out)
    new = set(lst['symbols']); prev = set(old['symbols']) if old and old.get('ok', True) else set()
    added, removed = sorted(new - prev), sorted(prev - new)
    cap = (f'📋 تحديث القائمة الأولى (الأحد) — {lst["last_date"]}\nالأسهم: {len(new):,} (الحجم ≥ 1M في كل يوم من {lst["first_date"]} إلى {lst["last_date"]})\n'
           + (f'أُضيف {len(added)} | أُزيل {len(removed)}' if prev else 'قائمة جديدة'))
    print(cap)
    try:
        state_path = os.path.join(root, 'rsi-state.json')
        state = json.load(open(state_path, encoding='utf-8')) if os.path.exists(state_path) else {}
        state.pop('__meta__', None)
        roster = AL.rows(lst, state, lst['last_date']); xl = os.path.join(root, 'rsi-liquid-list.xlsx')
        AL.write_xlsx(xl, roster, AL.alerts(roster)); tg_file(xl, cap)
    except Exception as e:
        print('تعذّر إرسال ملف القائمة:', e); tg_text(cap)

if __name__ == '__main__': main(os.environ.get('REPO_ROOT', '.'))
