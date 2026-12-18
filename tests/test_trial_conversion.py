"""A free trial that converts is reported to GA4 as one purchase, from the server.

    ./venv/bin/python tests/test_trial_conversion.py

The storefront reports a trial start as `trial_started`, never as a purchase
(Mark, 2026-12-18: trials are tracked separately from full purchases). The sale
is the first invoice Stripe actually charges, ~30 days later, with no browser
open, so invoice.paid sends it through the GA4 Measurement Protocol. Pinned
here: exactly once per subscription, never for $0 / test-mode / renewals /
webhook retries, never twice for a checkout the page already reported, and
never able to fail the webhook.
"""
import os, sys, tempfile

_fd, _db_path = tempfile.mkstemp(suffix='.db')
os.close(_fd)
os.environ['STORE_DB_PATH'] = _db_path
os.environ.setdefault('KLAVIYO_API_KEY', '')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import store_api

store_api.init_db()
store_api.GA4_API_SECRET = 'test-secret'

posts = []


class _Resp:
    def __init__(self, code):
        self.status_code = code


def _fake_post(url, params=None, json=None, timeout=None, **kw):
    posts.append({'url': url, 'params': params, 'json': json})
    return _Resp(204)


store_api.http_requests.post = _fake_post
fails = []


def check(cond, label):
    print(('PASS ' if cond else 'FAIL ') + label)
    if not cond:
        fails.append(label)


with store_api.get_db() as conn:
    for sub, product in [('sub_trial1', 'FLOWTRACK'), ('sub_upfront', 'SHOWJUDGR')]:
        conn.execute('INSERT INTO subscriptions (stripe_subscription_id, email, product, created_at) '
                     'VALUES (?, ?, ?, ?)', (sub, 'buyer@example.com', product, '2026-12-01'))
    conn.commit()


def inv(iid, sub, amount, reason, livemode=True, new_shape=False, client_id='123456789.1765000000'):
    base = {'id': iid, 'livemode': livemode, 'amount_paid': amount, 'currency': 'usd',
            'billing_reason': reason, 'customer_email': 'buyer@example.com'}
    meta = {'product': 'flowtrack', 'ga_client_id': client_id}
    if new_shape:
        base['parent'] = {'subscription_details': {'subscription': sub, 'metadata': meta}}
    else:
        base['subscription'] = sub
        base['subscription_details'] = {'metadata': meta}
    return base


def run(invoice):
    n = len(posts)
    store_api._handle_invoice_paid(invoice)
    return posts[n:]


check(run(inv('in_test', 'sub_trial1', 6900, 'subscription_cycle', livemode=False)) == [],
      'test-mode invoice: nothing sent')
check(run(inv('in_zero', 'sub_trial1', 0, 'subscription_create')) == [],
      '$0 trial-start invoice: nothing sent')

sent = run(inv('in_conv', 'sub_trial1', 6900, 'subscription_cycle'))
check(len(sent) == 1, 'trial converts (first paid invoice): one purchase sent')
if sent:
    ev = sent[0]['json']['events'][0]
    check(ev['name'] == 'purchase' and ev['params']['value'] == 69 and ev['params']['currency'] == 'USD',
          'purchase valued at the $69 Stripe charged')
    check(ev['params']['transaction_id'] == 'in_conv', 'transaction id is the invoice id')
    check(ev['params']['items'][0]['item_id'] == 'FLOWTRACK', 'product from the store DB')
    check(sent[0]['json']['client_id'] == '123456789.1765000000', 'joins the browser that started the trial')
    check(sent[0]['params'] == {'measurement_id': store_api.GA4_MEASUREMENT_ID, 'api_secret': 'test-secret'},
          'measurement id and API secret passed as query params')
    check('buyer@example.com' not in repr(sent[0]), 'no email sent to GA4')
with store_api.get_db() as conn:
    r = conn.execute('SELECT reported FROM ga_first_payment WHERE stripe_subscription_id = ?',
                     ('sub_trial1',)).fetchone()
check(r is not None and r['reported'] == 1, 'conversion marked reported')

check(run(inv('in_conv', 'sub_trial1', 6900, 'subscription_cycle')) == [], 'webhook retry: not sent again')
check(run(inv('in_month2', 'sub_trial1', 6900, 'subscription_cycle')) == [], 'monthly renewal: not a new sale')

check(run(inv('in_up', 'sub_upfront', 39900, 'subscription_create')) == [],
      'charged at checkout: not sent (the page already reported it)')
check(run(inv('in_up2', 'sub_upfront', 39900, 'subscription_cycle')) == [],
      '...and its renewal is not counted as a conversion either')

sent = run(inv('in_new', 'sub_newshape', 2900, 'subscription_cycle', new_shape=True))
check(len(sent) == 1 and sent[0]['json']['events'][0]['params']['items'][0]['item_id'] == 'FLOWTRACK',
      'newer Stripe API invoice shape: found, product from subscription metadata')

sent = run(inv('in_nocid', 'sub_nocid', 6900, 'subscription_cycle', client_id='<script>'))
check(len(sent) == 1 and store_api._GA_CLIENT_ID_RE.match(sent[0]['json']['client_id']) is not None,
      'missing/junk browser id: still counted, with a well-formed stand-in id')

store_api.GA4_API_SECRET = ''
check(run(inv('in_nosecret', 'sub_nosecret', 6900, 'subscription_cycle')) == [],
      'GA4_API_SECRET unset: nothing sent')
store_api.GA4_API_SECRET = 'test-secret'


# The webhook must answer 200 even when the GA4 report blows up.
def _boom(url, **kw):
    raise RuntimeError('GA down')


class _Webhook:
    @staticmethod
    def construct_event(payload, sig, secret):
        return {'type': 'invoice.paid',
                'data': {'object': inv('in_boom', 'sub_boom', 6900, 'subscription_cycle')}}


class _Stripe:
    Webhook = _Webhook

    class error:
        class SignatureVerificationError(Exception):
            pass


real_stripe = store_api.stripe
store_api.stripe = _Stripe
store_api.STRIPE_WEBHOOK_SECRET = 'whsec_test'
store_api.http_requests.post = _boom
from flask import Flask
app = Flask(__name__)
app.register_blueprint(store_api.store_bp)
client = app.test_client()
resp = client.post('/store-api/stripe-webhook', data=b'{}', headers={'Stripe-Signature': 'x'})
check(resp.status_code == 200, 'GA4 failure never fails the webhook')
store_api.http_requests.post = _fake_post


# Checkout start carries the browser's GA id (and the product) onto the subscription.
created = []


class _Session:
    @staticmethod
    def create(**kw):
        created.append(kw)

        class S:
            url = 'https://checkout.stripe.com/x'
            id = 'cs_test_' + 'x' * 30
        return S()


class _Checkout:
    Session = _Session


_Stripe.checkout = _Checkout
_saved_price = store_api.PRICE_MAP.get('FLOWTRACK')
store_api.PRICE_MAP['FLOWTRACK'] = 'price_test'


def start(cid):
    created.clear()
    store_api._VISITOR_HITS.clear()
    client.post('/store-api/create-checkout-session', json={
        'product': 'flowtrack', 'email': 'buyer@example.com', 'name': 'B', 'company': 'C',
        'ga_client_id': cid})
    return created[-1] if created else {}


kw = start('123456789.1765000000')
sd = kw.get('subscription_data') or {}
check(sd.get('metadata', {}).get('ga_client_id') == '123456789.1765000000'
      and sd.get('metadata', {}).get('product') == 'FLOWTRACK',
      'checkout: GA id and product put on the subscription')
check(sd.get('trial_period_days') == store_api.TRIAL_PERIOD_DAYS, 'checkout: free trial still set')
kw = start('"><img src=x>')
check((kw.get('subscription_data') or {}).get('metadata', {}).get('ga_client_id') == '',
      'checkout: junk GA id dropped')
store_api.stripe = real_stripe
store_api.PRICE_MAP['FLOWTRACK'] = _saved_price

if fails:
    print(f'\n{len(fails)} FAILED')
    sys.exit(1)
print('\nall trial-conversion checks passed')
