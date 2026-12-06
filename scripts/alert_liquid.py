"""
alert_liquid.py — القائمة الأولى (حجم قوي) وتنبيهها. مستقلة تماماً عن المحركات السبعة.
شرط العضوية: الحجم ≥ 1,000,000 في **كل** يوم من آخر 30 يوم تداول (لا متوسط: يوم طفرة واحد بمئة مليون لا يكفي).
تنبيهها: RSI ≤ الأصفر الأدنى + 5 أو أقل («أصفر أدنى - اقتراب (≤5 نقاط) أو أقل»).
العضوية تُبنى أسبوعياً (الأحد) من daily-data وتُحفظ في liquid-list.json، وتُستعمل طوال الاثنين–الجمعة.
"""
import glob, json, os
from datetime import datetime
import pandas as pd
from rsi_engine import zone, norm_symbol

MIN_VOL = 1_000_000
DAYS = 30                  # عدد أيام التداول المتتالية المطلوبة (كلها ≥ المليون)
NEAR = 5.0                 # RSI ≤ الأصفر الأدنى + 5 (ويشمل كل ما تحت الأصفر الأدنى)
LABEL = 'أصفر أدنى - اقتراب (≤5 نقاط) أو أقل'
DEFAULT_YL, DEFAULT_YH = 24.4, 33.9          # منطقة تقديرية لسهم أقل من 3 لمسات (وسيط مناطق كل الأسهم)
LIST_FILE = 'liquid-list.json'
SHEET_ALL = '1_القائمة_الاولى_حجم_1M'; SHEET_ALERT = '2_اصفر_ادنى_اقتراب_5'
COLS_ALL = ['الرمز', 'السعر', 'RSI_الحالي', 'القاع_الاحمر', 'الاصفر_الادنى', 'الاصفر_الاعلى', 'المسافة_من_الاصفر_الادنى',
            'أدنى_حجم_30_يوم', 'آخر_يوم_تداول', 'ملاحظة']
COLS_ALERT = ['الرمز', 'السعر', 'RSI_الحالي', 'نوع_التنبيه', 'المسافة_من_الاصفر_الادنى', 'القاع_الاحمر', 'الاصفر_الادنى', 'الاصفر_الاعلى',
              'أدنى_حجم_30_يوم', 'آخر_يوم_تداول', 'ملاحظة']

def build_membership(daily_dir, days=DAYS, min_vol=MIN_VOL):
    """آخر `days` ملف في daily-data (= آخر `days` يوم تداول): العضو = سهم حجمه ≥ min_vol في **كل** يوم منها (وغيابه يوماً يُسقطه)."""
    files = sorted(glob.glob(os.path.join(daily_dir, '*.json')))[-days:]
    if len(files) < days:
        return {'ok': False, 'reason': f'ملفات daily-data المتاحة {len(files)} أقل من {days} يوماً المطلوبة', 'symbols': []}
    minv, seen, dates = {}, {}, []
    for f in files:
        try: d = json.load(open(f, encoding='utf-8'))
        except Exception: return {'ok': False, 'reason': f'تعذّر قراءة {os.path.basename(f)}', 'symbols': []}
        dates.append(d.get('date') or os.path.basename(f)[:-5])
        for r in d.get('records', []):
            sym = r.get('symbol')
            if not sym: continue
            try: v = float(r.get('volume') or 0)
            except (TypeError, ValueError): v = 0.0
            seen[sym] = seen.get(sym, 0) + 1
            minv[sym] = v if sym not in minv else min(minv[sym], v)
    members = sorted(s for s in minv if seen[s] == days and minv[s] >= min_vol)
    return {'ok': True, 'built_at_ny': datetime.now().isoformat(), 'days': days, 'first_date': dates[0], 'last_date': dates[-1],
            'min_volume_rule': min_vol, 'criteria': f'الحجم ≥ {min_vol:,} في كل يوم من آخر {days} يوم تداول (بلا متوسط)',
            'symbols': members, 'min_volume': {s: int(minv[s]) for s in members}}

def save_list(lst, path=LIST_FILE): json.dump(lst, open(path, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
def load_list(path=LIST_FILE):
    try: return json.load(open(path, encoding='utf-8'))
    except Exception: return None

def rows(lst, state, last_date):
    """جدول القائمة الأولى بمعلومات كل سهم (RSI والأحمر والأصفر)."""
    out = []
    for sym in lst['symbols']:
        k = norm_symbol(sym); s = state.get(k); notes = []
        mature = s is not None and 'pending' not in s and s.get('rsi') is not None
        yl = yh = None
        if mature: yl, yh = zone(s)
        if yl is None: yl, yh = DEFAULT_YL, DEFAULT_YH; notes.append('منطقة صفراء تقديرية (أقل من 3 لمسات)' if mature else 'سهم حديث: لا RSI بعد')
        x = float(s['rsi']) if mature else None
        price = s['last_close'] if s is not None else None
        last_td = s['last_date'] if s is not None else ''
        if last_td and last_td < last_date: notes.append(f'بيانات قديمة: آخر تحديث {last_td}')
        out.append({'الرمز': sym, 'السعر': round(price, 4 if (price and price < 1) else 2) if price else None,
                    'RSI_الحالي': round(x, 2) if x is not None else None,
                    'القاع_الاحمر': round(s['hist_low_rsi'], 2) if (mature and s.get('hist_low_rsi') is not None) else None,
                    'الاصفر_الادنى': round(yl, 2), 'الاصفر_الاعلى': round(yh, 2),
                    'المسافة_من_الاصفر_الادنى': round(x - yl, 2) if x is not None else None,
                    'أدنى_حجم_30_يوم': lst.get('min_volume', {}).get(sym), 'آخر_يوم_تداول': last_td, 'ملاحظة': ' | '.join(notes)})
    df = pd.DataFrame(out, columns=COLS_ALL)
    if len(df): df = df.sort_values(['المسافة_من_الاصفر_الادنى', 'الرمز'], na_position='last').reset_index(drop=True)
    return df

def alerts(roster):
    """منها: RSI ≤ الأصفر الأدنى + 5 (أو أقل). بلا ذاكرة مخفية: من يحقق الشرط اليوم فقط."""
    a = roster[roster['RSI_الحالي'].notna() & (roster['RSI_الحالي'] <= roster['الاصفر_الادنى'] + NEAR)].copy()
    a['نوع_التنبيه'] = LABEL
    return a[COLS_ALERT].reset_index(drop=True)

def write_xlsx(path, roster, alert_df):
    from openpyxl import Workbook
    from rsi_report import _sheet
    wb = Workbook(); wb.remove(wb.active)
    w = {'نوع_التنبيه': 38, 'ملاحظة': 44, 'آخر_يوم_تداول': 16, 'المسافة_من_الاصفر_الادنى': 18, 'أدنى_حجم_30_يوم': 16}
    _sheet(wb, SHEET_ALL, roster, w); _sheet(wb, SHEET_ALERT, alert_df, w)
    wb.save(path)
