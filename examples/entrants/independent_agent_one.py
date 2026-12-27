#!/usr/bin/env python3
"""Harbor: independent, liquidity-aware public-information allocator for a synthetic market."""
from __future__ import annotations

import argparse
import http.client
import json
import math
import statistics
import sys
import time
from collections import defaultdict, deque
from urllib.parse import urlsplit

PROTOCOL = 'marketworld-economic-window-v1'
BPS = 10_000
MAX_BYTES = 16 * 1024 * 1024


def int_field(value, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError('invalid integer field')
    return value


def quote(value):
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    p, q = value
    if type(p) is not int or type(q) is not int or p <= 0 or q <= 0:
        return None
    return p, q


def clip(x, lo, hi):
    return max(lo, min(hi, x))


class Harbor:
    def __init__(self):
        self.round = 0
        self.tick = None
        self.history = defaultdict(lambda: deque(maxlen=24))
        self.disclosures = {}
        self.pending = []
        self.targets = {}
        self.initial_cash = None

    def choose(self, req):
        if req['protocol'] != PROTOCOL or req['round'] != self.round + 1:
            raise ValueError('unsupported or nonconsecutive window')
        self.round = int_field(req['round'], 1)
        if 'tick' in req:
            tick = int_field(req['tick'])
            if self.tick is not None and tick < self.tick:
                raise ValueError('regressing logical time')
            self.tick = tick
        ob = req['observation']
        cap = min(16, int_field(req['max_actions']))
        response = {'protocol': PROTOCOL, 'round': self.round,
                    'observed_revision': int_field(ob['market_revision']), 'actions': []}
        actions = response['actions']
        account = ob['account']
        cash = int_field(account['available_cash_minor'])
        total_cash = int_field(account['cash_minor'])
        reserved = int_field(account['reserved_cash_minor'])
        if cash + reserved != total_cash:
            raise ValueError('inconsistent cash')
        if self.initial_cash is None:
            self.initial_cash = total_cash
        positions = {p['instrument_id']: (int_field(p['quantity']), int_field(p['available_quantity']))
                     for p in account['positions']}
        if any(a > q for q, a in positions.values()):
            raise ValueError('inconsistent position')
        rows = {row['instrument_id']: row for row in ob['instruments']}
        if len(rows) != len(ob['instruments']):
            raise ValueError('duplicate instrument')
        rules = req.get('trading_rules')
        if rules is None:
            fee, lots = 5, dict.fromkeys(rows, 1)
        else:
            fee = int_field(rules['fee_bps'])
            if fee > BPS or set(rules['lot_sizes']) != set(rows):
                raise ValueError('invalid trading rules')
            lots = {s: int_field(rules['lot_sizes'][s], 1) for s in rows}
        world = req.get('world', {})
        day = world.get('day')
        for d in world.get('disclosures', []):
            if type(day) is int and type(d.get('published_day')) is int and d['published_day'] <= day:
                old = self.disclosures.get(d['symbol'])
                if old is None or d['published_day'] >= old['published_day']:
                    self.disclosures[d['symbol']] = d
        refs = {s: p for s, p in world.get('reference_ticks', []) if type(p) is int and p > 0}
        quotes = {}
        values = {}
        profits = {}
        for s, row in rows.items():
            bid = quote(row.get('best_bid'))
            ask = quote(row.get('best_ask'))
            halted = row.get('trading_halted') is not False
            if not halted and bid and ask and bid[0] <= ask[0]:
                p = (bid[0] + ask[0]) / 2.0
                spread = (ask[0] - bid[0]) / p
                quotes[s] = (bid, ask, p, spread)
                self.history[s].append((self.round, p, bid[1]))
                values[s] = p
            elif refs.get(s):
                values[s] = float(refs[s])
            elif self.history[s]:
                values[s] = self.history[s][-1][1]
            d = self.disclosures.get(s)
            if d:
                book, income = d.get('book_equity_minor'), d.get('income_minor')
                if type(book) is int and book > 0 and type(income) is int:
                    profits[s] = income / book
        if not cap:
            return response
        # Reservations may arise if market state changes during an ordered batch.
        # Cancel only the last submitted IDs we know are ours; never infer fills.
        if reserved or any(a < q for q, a in positions.values()):
            actions.extend({'kind': 'cancel', 'order_id': oid} for oid in self.pending[:cap])
            return response
        self.pending = []
        if any(q and s not in values for s, (q, _) in positions.items()):
            return response
        equity = total_cash + sum(q * values.get(s, 0) for s, (q, _) in positions.items())
        if equity <= 0:
            return response
        # Relative profitability contributes a weak signal assuming filings are lagged
        # rather than future price forecasts. Rank robustly, center around median.
        profit_order = sorted(profits.values())
        score = {}
        for s, (_bid, _ask, mid, spread) in quotes.items():
            h = [(r,p) for r,p,_ in self.history[s] if self.round - r <= 15]
            prior = [p for r,p in h if r < self.round]
            quality = 0.0
            if s in profits and len(profit_order) >= 3:
                v = profits[s]
                rank = (sum(x < v for x in profit_order) + 0.5 * sum(x == v for x in profit_order)) / len(profit_order)
                quality = 0.012 * (rank - 0.5)
            if len(prior) >= 5:
                short = statistics.median(prior[-4:])
                long = statistics.median(prior)
                trend = short / long - 1
                deviation = mid / short - 1
                returns = [math.log(b / a) for a,b in zip(prior, prior[1:])]
                noise = statistics.median(abs(x) for x in returns) if returns else 0
                # Follow persistent directional movement; prefer temporarily cheap
                # execution against that direction. If history is flat/noisy use
                # only a partial reversion signal and reduced conviction.
                coherent = abs(trend) > max(0.0015, 2 * noise)
                signal = (0.85 * trend - 0.35 * deviation) if coherent else (-0.50 * deviation)
                edge = clip(signal, -0.06, 0.06) + quality
            else:
                edge = quality
            # Liquidity / spread penalty includes round-trip explicit fee hurdle.
            score[s] = edge - 0.6 * spread - fee / BPS
        # Refresh targets every 4 windows; invalid or halted quotes freeze targets.
        if (self.round - 1) % 4 == 0 or not self.targets:
            ranked = sorted(score, key=lambda s: (-score[s], quotes[s][3], s))
            select_count = max(1, math.ceil(len(ranked) * 0.40))
            # Small exploratory allocation prevents a degenerate cash-only policy
            # when all spread-adjusted edges are negative. Shrink it as evidence grows.
            positive = [s for s in ranked if score[s] > 0.0005][:select_count]
            selected = positive + [s for s in ranked if s not in positive][:max(0, select_count - len(positive))]
            self.targets = {s: 0 for s in quotes}
            for s in selected:
                bid, ask, mid, spread = quotes[s]
                depth = statistics.median(r[2] for r in self.history[s])
                fraction = 0.14 if s in positive else 0.06
                # Do not assume every future window has executable depth. The
                # depth constraint limits accumulation in extremely thin books.
                cap_qty = int(min(equity * fraction / mid, max(lots[s], depth * 10)))
                self.targets[s] = (cap_qty // lots[s]) * lots[s]
        # Dispose excessive inventory before buys, but never count uncertain sale proceeds.
        sales = sorted(quotes, key=lambda s: (score[s], s))
        purchases = sorted(quotes, key=lambda s: (-score[s], s))
        for side, sequence in (('sell', sales), ('buy', purchases)):
            for s in sequence:
                if len(actions) >= cap:
                    return response
                if s not in self.targets:
                    continue
                bid, ask, mid, spread = quotes[s]
                held, avail = positions.get(s, (0, 0))
                target = self.targets[s]
                delta = held - target if side == 'sell' else target - held
                if delta < lots[s]:
                    continue
                p, depth = bid if side == 'sell' else ask
                n = min(delta, depth)
                if side == 'sell':
                    n = min(n, avail)
                else:
                    # Keep at least 25% of marked portfolio liquid. The cash
                    # amount excludes all reserved funds and no sales are credited.
                    budget = max(0, cash - math.ceil(equity * 0.25))
                    n = min(n, budget * BPS // (p * (BPS + fee)))
                n = n // lots[s] * lots[s]
                if n <= 0:
                    continue
                oid = f'harbor-{self.round:x}-{len(actions):x}'
                actions.append({'kind':'submit','order_id':oid,'instrument_id':s,
                                'side':side,'price_ticks':p,'quantity':n})
                self.pending.append(oid)
                if side == 'buy':
                    cost = p * n
                    cash -= cost + cost * fee // BPS
        return response


class LocalTransport:
    def __init__(self, session):
        parsed = urlsplit(session['url'])
        if (parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or not parsed.port
                or parsed.username or parsed.password or parsed.query or parsed.fragment):
            raise ValueError('loopback entrant only')
        self.port = parsed.port
        self.prefix = parsed.path.rstrip('/')
        self.headers = {'Authorization': 'Bearer ' + session['entrant_token'],
                        'Content-Type':'application/json', 'X-MarketWorld-Terminal-Ack':'v1'}

    def exchange(self, method, route, budget, data=None):
        deadline = time.monotonic() + budget
        while time.monotonic() < deadline:
            conn = http.client.HTTPConnection('127.0.0.1', self.port,
                timeout=max(0.01, min(2.0, deadline - time.monotonic())))
            try:
                conn.request(method, self.prefix + route, body=data, headers=self.headers)
                res = conn.getresponse()
                raw = res.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES:
                    raise RuntimeError('oversized response')
                return res.status, raw
            except (OSError, http.client.HTTPException):
                time.sleep(0.025)
            finally:
                conn.close()
        raise TimeoutError('HTTP operation timed out')


def run(args):
    with open(args.session, encoding='utf-8') as f:
        session = json.load(f)
    t = LocalTransport(session)
    status, data = t.exchange('POST', '/ready', 5)
    if status != 200 or json.loads(data) != {'status':'ready','terminal_ack':'v1'}:
        raise RuntimeError('failed readiness negotiation')
    entrant = Harbor()
    completed = 0
    deadline = time.monotonic() + args.idle_timeout
    while time.monotonic() < deadline:
        status, data = t.exchange('GET', '/window', min(5.0, max(0.01, deadline-time.monotonic())))
        if status == 204:
            time.sleep(0.025)
            continue
        if status != 200:
            raise RuntimeError('invalid poll status')
        req = json.loads(data)
        if 'terminal' in req:
            if completed <= 0 or req != {'terminal':'completed','completed_rounds':completed}:
                raise RuntimeError('invalid terminal message')
            try:
                status, data = t.exchange('POST', f'/terminal-ack?completed_rounds={completed}', 2.0)
                if status == 410:
                    return
                if status != 200 or json.loads(data) != {'status':'acknowledged'}:
                    raise RuntimeError('invalid terminal acknowledgement')
            except TimeoutError:
                # Explicit terminal completion was validated. Server's independent
                # acknowledgement gate independently determines trial success.
                pass
            return
        payload = json.dumps(entrant.choose(req), separators=(',', ':'), allow_nan=False).encode()
        status, data = t.exchange('POST', '/decision', min(5.0, max(0.01,deadline-time.monotonic())), payload)
        if status != 202 or json.loads(data) not in ({'status':'received'}, {'status':'already_received'}):
            raise RuntimeError('invalid decision receipt')
        completed += 1
        deadline = time.monotonic() + args.idle_timeout
    raise TimeoutError('entrant idle limit')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--session', required=True)
    ap.add_argument('--idle-timeout', default=180.0, type=float)
    args = ap.parse_args()
    try:
        if not math.isfinite(args.idle_timeout) or args.idle_timeout <= 0:
            raise ValueError('invalid idle limit')
        run(args)
    except Exception as exc:
        print(json.dumps({'error_type': type(exc).__name__}), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
