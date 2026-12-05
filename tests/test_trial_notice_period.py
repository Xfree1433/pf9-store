"""The day-27 pre-charge notice names the plan's real billing period.

    ./venv/bin/python tests/test_trial_notice_period.py

A yearly plan once got "$399/mo ... then monthly after that" (Sep 2026).
"""
import os, sys, tempfile

os.environ['STORE_DB_PATH'] = os.path.join(tempfile.mkdtemp(), 'store.db')
os.environ.setdefault('KLAVIYO_API_KEY', '')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import store_api

sent = []
store_api._send_email = lambda frm, to, subj, body: sent.append((to, subj, body)) or True
fails = []


def check(cond, label):
    print(('PASS ' if cond else 'FAIL ') + label)
    if not cond:
        fails.append(label)


def sub(amount, interval):
    return {'items': {'data': [{'price': {'unit_amount': amount,
                                          'recurring': {'interval': interval, 'interval_count': 1}}}]}}


def notice(s):
    sent.clear()
    per, after = store_api._trial_price_period(s)
    store_api._send_trial_ending_email('pat@example.com', 'Pat Lee', 'SHOWJUDGR',
                                       store_api._trial_price_display(s), 'December 9, 2026', per, after)
    return sent[-1][2]


yearly = notice(sub(39900, 'year'))
check('$399/yr' in yearly, 'yearly plan shows $399/yr')
check('/mo' not in yearly, 'yearly plan never says /mo')
check('then once a year after that' in yearly, 'yearly plan says once a year')
check('monthly' not in yearly, 'yearly plan never says monthly')

monthly = notice(sub(4900, 'month'))
check('$49/mo' in monthly, 'monthly plan shows $49/mo')
check('then monthly after that' in monthly, 'monthly plan says monthly')

check(store_api._trial_price_period({}) == ('mo', 'monthly'), 'odd shape falls back to monthly')

if fails:
    print(f'\n{len(fails)} FAILED')
    sys.exit(1)
print('\nall trial-notice period checks passed')
