"""
market_clock.py — ساعة السوق الأمريكي (كل شيء بتوقيت نيويورك، وليس توقيت العراق ولا UTC).
الجلسة 23 ساعة وتتوقف ساعة واحدة 20:00–21:00 نيويورك؛ تم ضبط النافذة لتبدأ بعد الإغلاق الرسمي (16:10) وتمتد حتى 23:59 نيويورك،
مع نافذة احتياطية صباحية (00:00–07:59 نيويورك) لالتقاط آخر جلسة مغلقة إذا لم يكتمل ملفها بعد.
الاستعمال في الـ workflow:
    python scripts/market_clock.py gate [--force] [--date YYYY-MM-DD]
    ← يكتب run=true/false و market_date في GITHUB_OUTPUT
"""
import os, sys
from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo

NY = ZoneInfo('America/New_York')
REOPEN = time(21, 0)                               # بداية جلسة اليوم التالي بعد توقف 20:00–21:00
RUN_FROM, RUN_TO = time(16, 10), time(23, 59)     # نافذة التشغيل بعد إغلاق 16:00 حتى 23:59 نيويورك
MORNING_CATCHUP_END = time(8, 0)                  # نهاية النافذة الاحتياطية الصباحية (00:00 حتى 07:59 نيويورك)
HOLIDAYS = {
    # 2026 (من merge-and-cleanup.py)
    '2026-01-01', '2026-01-19', '2026-02-16', '2026-04-03', '2026-05-25', '2026-06-19', '2026-07-03', '2026-09-07', '2026-11-26', '2026-12-25',
    # 2027 (تقويم NYSE المعلَن — يُرجى التحقق منه)
    '2027-01-01', '2027-01-18', '2027-02-15', '2027-03-26', '2027-05-31', '2027-06-18', '2027-07-05', '2027-09-06', '2027-11-25', '2027-12-24',
}

def ny_now(): return datetime.now(NY)

def is_trading_day(d):
    d = date.fromisoformat(d) if isinstance(d, str) else d
    return d.weekday() < 5 and d.isoformat() not in HOLIDAYS

def last_closed_trading_day(now=None):
    """يرجع آخر يوم تداول مغلق فعلياً بتوقيت نيويورك (إن شُغِّل قبل 16:10 نيويورك فيرجع جلسة الأمس المغلقة)."""
    now = now or ny_now()
    d = now.date() if (is_trading_day(now.date()) and now.time() >= RUN_FROM) else (now.date() - timedelta(days=1))
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d.isoformat()

def market_date(now=None):
    """تاريخ يوم التداول = تاريخ نيويورك لحظة بدء التشغيل (يُثبَّت مرة واحدة ويمرَّر لكل الخطوات، فلا يتغير إن امتد الجمع لما بعد منتصف الليل)."""
    return (now or ny_now()).date().isoformat()

def is_new_session(ts, market_date):
    """هل آخر صفقة في السعر المجلوب (timestamp من Finnhub) حدثت بعد 21:00 نيويورك من يوم التداول؟
    إن كان نعم فالسعر من الجلسة الجديدة وليس إغلاق اليوم — فيُتجاوز اليوم ويُسدّ غداً بـ previous_close."""
    if not ts: return False
    t = datetime.fromtimestamp(ts, NY)
    return t.date().isoformat() > market_date or (t.date().isoformat() == market_date and t.time() >= REOPEN)

def _parse_override_date(raw_date):
    s = (raw_date or '').strip()
    if not s:
        return None
    parts = s.split('-')
    if len(parts) == 3 and len(parts[0]) == 2 and len(parts[2]) == 4:
        s = f"{parts[2]}-{parts[1]}-{parts[0]}"
    return date.fromisoformat(s).isoformat()

def gate(now=None, daily_dir='daily-data', force=False, override_date=None):
    """يرجع (run: bool, market_date: str, reason: str)."""
    now = now or ny_now()
    if override_date:
        d = _parse_override_date(override_date)
        return True, d, f'تشغيل يدوي بتاريخ محدد ({d})'
    if force:
        d = last_closed_trading_day(now)
        return True, d, f'تشغيل يدوي إجباري — آخر جلسة مغلقة ({d})'

    t = now.time()

    # 1) نافذة الفجر الاحتياطية (00:00 - 07:59 نيويورك): تلتقط آخر جلسة مغلقة إذا لم يُحفظ ملفها بعد
    if t < MORNING_CATCHUP_END:
        d = last_closed_trading_day(now)
        if os.path.exists(os.path.join(daily_dir, f'{d}.json')):
            return False, d, f'ملف آخر جلسة مغلقة {d}.json موجود مسبقاً (اكتمل)'
        return True, d, f'{d} {t.strftime("%H:%M")} نيويورك: تشغيل احتياطي صباحي لآخر جلسة مغلقة'

    # 2) خارج النافذة الصباحية وقبل نافذة المساء
    d = market_date(now)
    if t < RUN_FROM:
        return False, d, f'الوقت {t.strftime("%H:%M")} نيويورك خارج نوافذ التشغيل'

    # 3) نافذة المساء بعد الإغلاق (16:10 - 23:59 نيويورك)
    if not is_trading_day(now.date()):
        return False, d, f'{d} ليس يوم تداول (عطلة أسبوعية/رسمية) بتوقيت نيويورك'
    if t > RUN_TO:
        return False, d, f'الوقت {t.strftime("%H:%M")} نيويورك بعد نافذة التشغيل ({RUN_TO.strftime("%H:%M")})'
    if os.path.exists(os.path.join(daily_dir, f'{d}.json')):
        return False, d, f'بيانات {d} موجودة مسبقاً (اكتمل تشغيل اليوم)'
    return True, d, f'{d} {t.strftime("%H:%M")} نيويورك: داخل نافذة التشغيل'

def _out(k, v):
    p = os.environ.get('GITHUB_OUTPUT')
    if p: open(p, 'a').write(f'{k}={v}\n')

def _get_arg_date():
    for i, a in enumerate(sys.argv):
        if a == '--date' and i + 1 < len(sys.argv):
            return sys.argv[i + 1].strip() or None
        if a.startswith('--date='):
            return a.split('=', 1)[1].strip() or None
    return (os.environ.get('CUSTOM_MARKET_DATE') or '').strip() or None

def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'gate'
    if cmd == 'date': print(market_date()); return
    force = '--force' in sys.argv or os.environ.get('FORCE') == '1'
    override_date = _get_arg_date()
    run, d, why = gate(force=force, override_date=override_date)
    print(f'[{ny_now().isoformat()}] gate: run={run} market_date={d} — {why}')
    _out('run', 'true' if run else 'false'); _out('market_date', d)

if __name__ == '__main__': main()
