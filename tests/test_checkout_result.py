"""Drive /checkout-result with Stripe stubbed.

    ./venv/bin/python tests/test_checkout_result.py

login.html sends GA4's `purchase` event only when this route says the Stripe
Checkout session is complete. Dec 1-6 2026 GA logged 97 purchases with no
completed checkout in Stripe, because the page fired on any visit to
login.html?subscribed=<app>. Pinned here: only a complete session answers
complete, nothing personal ever comes back, and junk ids never reach Stripe.
"""
import os, sys, tempfile

_fd, _db_path = tempfile.mkstemp(suffix='.db')
os.close(_fd)
os.environ['STORE_DB_PATH'] = _db_path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import store_api

DONE = 'cs_live_' + 'a' * 40
OPEN = 'cs_live_' + 'b' * 40
EXPIRED = 'cs_live_' + 'c' * 40
TEST_DONE = 'cs_test_' + 'd' * 40
TRIAL = 'cs_live_' + 'e' * 40
CLEARING = 'cs_live_' + 'f' * 40
lookups = []


def _session(status, livemode=True, payment_status='paid', amount_total=6900):
    return {
        'status': status, 'mode': 'subscription', 'livemode': livemode,
        'payment_status': payment_status, 'amount_total': amount_total, 'currency': 'usd',
        'customer_email': 'buyer@example.com',
        'customer_details': {'email': 'buyer@example.com', 'name': 'Buyer'},
        'metadata': {'product': 'flowtrack', 'plan': '', 'name': 'Buyer', 'company': 'Acme'},
    }


class _Stripe:
    class checkout:
        class Session:
            @staticmethod
            def retrieve(sid):
                lookups.append(sid)
                table = {DONE: _session('complete'), OPEN: _session('open'),
                         EXPIRED: _session('expired'), TEST_DONE: _session('complete', False),
                         TRIAL: _session('complete', payment_status='no_payment_required', amount_total=0),
                         CLEARING: _session('complete', payment_status='unpaid')}
                if sid not in table:
                    raise Exception('No such checkout.session')
                return table[sid]


store_api.stripe = _Stripe

from flask import Flask
app = Flask(__name__)
app.register_blueprint(store_api.store_bp)
client = app.test_client()
fails = []


def check(cond, label):
    print(('PASS ' if cond else 'FAIL ') + label)
    if not cond:
        fails.append(label)


def get(sid):
    store_api._VISITOR_HITS.clear()
    return client.get('/store-api/checkout-result', query_string={'session_id': sid})


r = get(DONE)
body = r.get_json()
check(r.status_code == 200 and body.get('complete') is True, 'complete session: complete')
check(body.get('product') == 'FLOWTRACK' and body.get('livemode') is True, 'complete session: product and livemode')
text = r.get_data(as_text=True)
check('buyer@example.com' not in text and 'Buyer' not in text and 'Acme' not in text,
      'complete session: no email, name or company in the answer')
check(r.headers.get('Access-Control-Allow-Origin') == 'https://store.plainspokenfoundrynine.com',
      'CORS limited to the store')

check(body.get('outcome') == 'paid' and body.get('amount') == 69 and body.get('currency') == 'USD',
      'paid session: outcome paid, amount is what Stripe charged')

b = get(TRIAL).get_json()
check(b.get('complete') is True and b.get('outcome') == 'trial' and b.get('amount') == 0,
      'free-trial session: outcome trial, amount 0 (page sends trial_started, not purchase)')
b = get(CLEARING).get_json()
check(b.get('outcome') == 'pending' and b.get('amount') == 0,
      'payment still clearing: outcome pending (page sends nothing)')

check(get(OPEN).get_json() == {'complete': False}, 'open (unpaid) session: not complete')
check(get(EXPIRED).get_json() == {'complete': False}, 'expired session: not complete')
check(get(TEST_DONE).get_json().get('livemode') is False, 'test-mode session: livemode false (page skips it)')
check(get('cs_live_' + 'z' * 40).get_json() == {'complete': False}, 'unknown session: not complete')

n = len(lookups)
for junk in ['', '{CHECKOUT_SESSION_ID}', 'flowtrack-1733270000000', 'cs_live_short', 'cs_live_abc/../x' + 'a' * 20]:
    check(get(junk).get_json() == {'complete': False}, f'junk id {junk!r}: not complete')
check(len(lookups) == n, 'junk ids never reach Stripe')

store_api._VISITOR_HITS.clear()
codes = [client.get('/store-api/checkout-result', query_string={'session_id': DONE}).status_code for _ in range(31)]
check(codes[-1] == 429, 'throttled after 30 lookups in 10 minutes')

if fails:
    print(f'{len(fails)} FAILED')
    sys.exit(1)
print('all passed')
