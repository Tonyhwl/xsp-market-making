from collections import Counter
from math import floor, inf

from .execution import DELAY, Order
from .hedging import LAST, LAG, STEP, STOP, SECOND, Hedge, hedge_size
from .risk import Exposure, breaches
from .session import previous


def cost(q):
    return 2.5 * (q["ask"] - q["bid"]) + 0.08


class Inventory:
    def __init__(self, session):
        self.session = session
        self.transactions = []
        self.hedge = Hedge(session, self.transactions)
        self.positions = Counter()
        self.orders = []
        self.path = []
        self.fills = 0
        self.peak_reserved = 0
        self.staged = None

    def capacity(self, i, side=0):
        counts = Counter(o.side for o in self.orders if o.contract == i)
        counts[side] += 1
        return max(self.positions[i] + counts[1], counts[-1] - self.positions[i])

    def reserve(self, i, side):
        ids = {o.contract for o in self.orders} | set(self.positions) | {i}
        cap = self.capacity(i, side)
        total = cap + sum(self.capacity(k) for k in ids if k != i)
        if cap > 2 or total > 10:
            return False
        self.peak_reserved = max(self.peak_reserved, total)
        return True

    def advance(self, t):
        self.hedge.advance(t)
        self.orders[:] = [o for o in self.orders if o.cancel > t]

    def withdraw(self, i, t, reset=False):
        for o in self.orders:
            if o.contract == i:
                o.withdraw(t, reset)

    def exposure(self, t, q):
        book = Exposure()
        for i, n in self.positions.items():
            mark = self.session.mark(i, t, q)
            if not mark:
                return None
            book += Exposure.option(mark, n)
        return book

    def safe(self, book, order, t, q):
        i, s = order.contract, order.side
        mark = self.session.mark(i, t, q)
        if book is None or not mark:
            return False
        others = [o for o in self.orders if o is not order]
        pending = []
        for o in others:
            m = self.session.mark(o.contract, t, q)
            if not m:
                return False
            pending.append(Exposure.option(m, o.side))
        trade = Exposure.option(mark, s)
        n = self.hedge.known
        lo, hi = sorted((n, n + self.hedge.request))
        if not any(breaches(book, pending, trade, lo, hi)) and not any(
            breaches(book, [], trade, lo, hi)
        ):
            return True
        reserved = sum(o.contract == i and o.side == s for o in others)
        if (
            t < LAST
            or s * self.positions[i] >= 0
            or reserved >= abs(self.positions[i])
            or self.hedge.request
        ):
            return False
        if self.staged and self.staged[0] == self.fills:
            return True
        after = book + trade
        step = -1 if n > 0 else 1
        target = n + step
        if (
            n
            and t + 2 * LAG <= STOP
            and after.shock(n) > 100
            and book.shock(target) <= 100
            and after.shock(target) <= 100
            and not breaches(book, pending, Exposure(step), n, n)[1]
            and not breaches(book, pending, trade, target, target)[1]
        ):
            self.hedge.send(t, step, "preExit")
            self.staged = (self.fills, i, target)
            return False
        return True

    def defer(self, book, t, q, target):
        if not self.staged or self.hedge.request:
            return False
        fills, i, n = self.staged
        if fills != self.fills or n != self.hedge.known or not self.positions[i]:
            return False
        mark = self.session.mark(i, t, q)
        if not mark:
            return False
        after = book + Exposure.option(mark, -1 if self.positions[i] > 0 else 1)
        return book.shock(n) <= 100 and after.shock(n) <= 100 < after.shock(target)

    def sample(self, t, filled):
        h = self.hedge
        active = bool(self.positions or h.position or h.request)
        if not active and not self.orders:
            return
        q = self.session.seen(t)
        book = self.exposure(t, q) if q else None
        if active:
            reason = "fill" if filled else "grid"
            if book:
                rms = self.session.grids.get(t // STEP, {}).get("rms", 0.25)
                target = hedge_size(book.delta, h.known, rms, cost(q))
                if filled or not self.defer(book, t, q, target):
                    h.send(t, target - h.known, reason)
            self.path.append(
                dict(
                    time=t,
                    reason=reason,
                    mes=h.position,
                    delta=book.delta + h.position if book else None,
                    gamma=book.gamma if book else None,
                    weight=book.weight if book else None,
                    shock=book.shock(h.position) if book else None,
                )
            )
        for order in self.orders:
            if order.cancel == inf and not self.safe(book, order, t, q):
                order.withdraw(t)

    def quote(self, e, row):
        t, i = e["t"], e["id"]
        j = t // STEP
        if j not in self.session.fits[i] or t + DELAY >= STOP:
            if e["kind"] == 1:
                self.withdraw(i, t)
            return
        q = self.session.seen(t)
        mark = self.session.mark(i, t, q)
        book = self.exposure(t, q)
        if not mark or book is None:
            self.withdraw(i, t)
            return
        can_open = (
            e.get("recent")
            and t < LAST
            and 0.1 <= abs(mark.delta) <= 0.5
            and all(j in self.session.fits[k] for k in self.positions)
            and sum(map(abs, self.positions.values())) < 10
            and abs(self.positions[i]) < 2
        )
        depth = (q["bs"] - q["as"]) / max(1, q["bs"] + q["as"]) * (1 if mark.delta > 0 else -1)
        mid = (e["b"] + e["a"]) / 2
        raw = 100 * (mark.fair - self.session.residual(i, j))
        ref = max(mid - 0.5, min(mid + 0.5, raw))
        for side in (1, -1):
            old = next(
                (
                    o
                    for o in self.orders
                    if o.contract == i and o.side == side and not o.retired
                ),
                None,
            )
            if old and old.cancel != inf:
                continue
            reducing = self.positions[i] * side < 0
            if reducing or (can_open and side * depth > -1 / 3):
                price = self.price(e, side, book, mark, q, ref, reducing)
                venue = e["bp" if side > 0 else "ap"]
                if price is not None and venue and (not old or old.price == price):
                    if not old and not self.reserve(i, side):
                        continue
                    order = old or Order(i, side, price, venue, row, t + DELAY)
                    if self.safe(book, order, t, q):
                        if not old:
                            snap = previous(self.session.quotes[i], order.arrival, 5 * SECOND)
                            order.check_arrival(snap, e)
                            self.orders.append(order)
                        continue
            if old:
                old.withdraw(t)

    def price(self, e, side, book, mark, q, ref, reducing):
        settings = self.session.quoting
        base = self.hedge.known + self.hedge.request
        rms = self.session.grids[e["t"] // STEP]["rms"]
        fee = cost(q)
        post = book + Exposure.option(mark, side)
        before = hedge_size(book.delta, base, rms, fee)
        after = hedge_size(post.delta, base, rms, fee)
        if not reducing:
            if abs(post.weight) > 1 + 1e-10 and abs(post.weight) >= abs(book.weight):
                return None
            if post.shock(after) > 100 and post.shock(after) >= book.shock(before):
                return None
        skew = side * settings.gamma_skew * max(-1, min(1, book.weight))
        change = abs(after - base) + abs(after) - abs(before - base) - abs(before)
        hurdle = 0.15 + settings.hedge_penalty * fee * change + skew
        hurdle += -0.5 if reducing else 0.5 + settings.entry_edge
        touch = e["b" if side > 0 else "a"]
        ticks = min(
            2 if reducing else 1,
            (e["a"] - e["b"] - 1) // 2,
            floor(side * (ref - touch) - hurdle + 1e-9),
        )
        return touch + side * ticks if ticks >= 0 else None
