"""One synchronized checkout burst using separate demo accounts (no payment)."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import json
import math
from pathlib import Path
import secrets
import ssl
import sys
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests/hosting'))
from hosting_support import Site, wait_until_ready


def require(response, status):
    if response.status != status:
        raise ValueError(f'Expected HTTP {status}, received {response.status}')
    return response.json()


def validate_order(order, cart):
    """Compare against independently calculated prices and this buyer's basket."""
    subtotal = sum((Decimal(i['price']) * i['quantity'] for i in cart['items']), Decimal(0))
    units = [(Decimal(i['price']) * (100 - i['discount_percent']) / 100).quantize(
        Decimal('.01'), rounding=ROUND_HALF_UP) for i in cart['items']]
    total = sum((u * i['quantity'] for u, i in zip(units, cart['items'])), Decimal(0))
    for field, value in [('subtotal', subtotal), ('discount', subtotal - total), ('total', total)]:
        if Decimal(order[field]) != value or Decimal(cart[field]) != value:
            raise ValueError(f'Incorrect {field}')
    expected = sorted((i['name'], i['quantity'], u) for i, u in zip(cart['items'], units))
    actual = sorted((i['name'], i['quantity'], Decimal(i['unit_price'])) for i in order['items'])
    if actual != expected:
        raise ValueError('Order items differ from buyer basket')
    if not isinstance(order['id'], int):
        raise ValueError('Missing order identifier')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='https://zvukfest.de3.netrun.io')
    parser.add_argument('--buyers', type=int, choices=(50, 100), required=True)
    parser.add_argument('--p95-ms', type=float, default=3000,
                        help='Chosen checkout acceptance target, not a measured capacity limit')
    parser.add_argument('--timeout', type=float, default=30)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    url = urlsplit(args.url)
    if (url.scheme != 'https' or not url.hostname or url.username or url.password
            or url.path not in ('', '/') or url.query or url.fragment):
        parser.error('--url must be an HTTPS origin')
    if not math.isfinite(args.p95_ms) or args.p95_ms <= 0 or not 1 <= args.timeout <= 120:
        parser.error('Positive finite p95 and timeout between 1 and 120 seconds required')
    base = args.url.rstrip('/')
    run_id = uuid4().hex
    output = args.output or ROOT / f'artifacts/hosting/order-load-{args.buyers}-{run_id}.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    report = dict(timestamp=datetime.now(timezone.utc).isoformat(), run_id=run_id,
                  url=base, buyers=args.buyers, p95_target_ms=args.p95_ms,
                  scope='One POST /api/orders per buyer; no payment, no inventory reservation',
                  stage='preparation', passed=False, accounts=[], results=[])
    def save():
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    save()
    clients = []
    try:
        report['warmup'] = wait_until_ready(base)
        tls = ssl.create_default_context()
        catalogue = require(Site(base, tls_context=tls).request('/api/products'), 200)['items']
        tickets = [t for t in catalogue if t['available'] and Decimal(t['price']) >= 0]
        if not tickets:
            raise ValueError('No available tickets; checkout cancelled')
        preparation_start = time.monotonic()
        # Registration is intentionally outside the measured burst.
        for index in range(args.buyers):
            site = Site(base, timeout=args.timeout, tls_context=tls)
            email = f'order-load-{run_id}-{index}@example.invalid'
            record = {'email': email, 'request_id': str(uuid4()), 'prepared': False}
            report['accounts'].append(record)
            save()  # Includes attempted registrations even if their response is lost.
            require(site.request('/api/orders'), 401)
            page = site.request('/tickets.html')
            if page.status != 200:
                raise ValueError(f'CSRF page returned HTTP {page.status}')
            password = secrets.token_urlsafe(24)
            require(site.request('/api/register', 'POST', dict(
                username=f'Order load {run_id[:8]} {index}', email=email, password=password,
                password_confirm=password, terms=True, privacy=True), csrf=True), 201)
            if require(site.request('/api/orders'), 200)['items']:
                raise ValueError('New account has unexpected orders')
            ticket = tickets[index % len(tickets)]
            cart = require(site.request('/api/cart', 'PUT', {'items': [
                {'product_id': ticket['id'], 'quantity': 1 + index % 3}]}, csrf=True), 200)
            record.update(prepared=True, user_id=cart['user_id'], product_id=ticket['id'])
            clients.append((site, cart, {'request_id': record['request_id'], 'quote': cart['quote']}))
            save()
            print(f'Prepared {index+1}/{args.buyers}', flush=True)
        if len({cart['user_id'] for _, cart, _ in clients}) != args.buyers:
            raise ValueError('Accounts are not isolated')
        report['preparation_seconds'] = round(time.monotonic() - preparation_start, 3)
        report['stage'] = 'checkout'
        save()
        release = [0.0]
        def release_buyers():
            release[0] = time.monotonic()
        gate = threading.Barrier(args.buyers + 1, action=release_buyers, timeout=60)
        def checkout(index):
            site, cart, payload = clients[index]
            result = dict(buyer=index, status=None, verified=False)
            try:
                gate.wait()
            except threading.BrokenBarrierError:
                return {**result, 'error': 'Start barrier failed; request not sent'}
            started = time.monotonic()
            result['start_offset_ms'] = round((started - release[0]) * 1000, 2)
            try:
                response = site.request('/api/orders', 'POST', payload, csrf=True)
                result['status'] = response.status
                result['latency_ms'] = round((time.monotonic() - started) * 1000, 2)
                body = require(response, 201)
                result['order_id'] = body['order']['id']
                validate_order(body['order'], cart)
                if body['cart']['user_id'] != cart['user_id'] or body['cart']['items']:
                    raise ValueError('Wrong user or nonempty cart after checkout')
                result['response_valid'] = True
            except Exception as error:
                result.setdefault('latency_ms', round((time.monotonic() - started) * 1000, 2))
                result['error'] = f'{type(error).__name__}: {error}'
            return result
        with ThreadPoolExecutor(max_workers=args.buyers) as executor:
            futures = [executor.submit(checkout, i) for i in range(args.buyers)]
            waiting_since = time.monotonic()
            try:
                gate.wait()
            except threading.BrokenBarrierError:
                gate.abort()
            report['results'] = [f.result() for f in futures]
        duration = time.monotonic() - (release[0] or waiting_since)
        save()
        # No more load: sequential checks for persistence, ownership and duplicates.
        # Never retry a failed/ambiguous checkout to hide the original failure.
        report['stage'] = 'verification'
        for result, (site, cart, payload) in zip(report['results'], clients):
            try:
                orders = require(site.request('/api/orders'), 200)['items']
                result['persisted_order_ids'] = [o['id'] for o in orders]
                if not result.get('response_valid'):
                    result['outcome'] = 'Checkout failed or ambiguous; inspect persisted_order_ids'
                    continue
                if len(orders) != 1 or orders[0]['id'] != result['order_id']:
                    raise ValueError('Order missing, duplicate or belongs to another buyer')
                validate_order(orders[0], cart)
                retry = require(site.request('/api/orders', 'POST', payload, csrf=True), 200)
                if retry['order']['id'] != result['order_id']:
                    raise ValueError('Idempotent retry created another order')
                after = require(site.request('/api/orders'), 200)['items']
                if after != orders:
                    raise ValueError('Order history changed after retry')
                if require(site.request('/api/cart'), 200)['items']:
                    raise ValueError('Cart was not cleared')
                result['verified'] = True
            except Exception as error:
                result['verification_error'] = f'{type(error).__name__}: {error}'
            finally:
                save()
        ids = [r['order_id'] for r in report['results'] if 'order_id' in r]
        times = sorted(r['latency_ms'] for r in report['results'] if 'latency_ms' in r)
        verified = sum(r['verified'] for r in report['results'])
        report.update(stage='complete', duration_seconds=round(duration, 3),
                      verified_orders=verified, failed_or_unverified=args.buyers-verified,
                      unique_order_ids=len(set(ids)), duplicate_order_ids=len(ids)-len(set(ids)),
                      status_counts=dict(Counter(str(r['status']) for r in report['results'])),
                      mean_ms=round(sum(times)/len(times), 2) if times else None,
                      p95_ms=times[math.ceil(.95*len(times))-1] if times else None,
                      checkout_rps=round(len(times)/duration, 2),
                      start_spread_ms=round(
                          max((r.get('start_offset_ms', 0) for r in report['results']), default=0)
                          - min((r.get('start_offset_ms', 0) for r in report['results']), default=0), 2))
        report['passed'] = (verified == args.buyers and len(set(ids)) == args.buyers
                            and report['p95_ms'] <= args.p95_ms)
    except Exception as error:
        report['error'] = f'{type(error).__name__}: {error}'
    finally:
        # Keep cleanup identifiers, but never credentials, cookies or CSRF tokens.
        save()
    print(json.dumps({k:v for k,v in report.items() if k not in ('accounts','results')}, indent=2))
    print(f'Report and cleanup identifiers: {output}')
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
