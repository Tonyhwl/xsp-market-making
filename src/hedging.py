from math import ceil, floor

SECOND = 10**9
STEP = 30 * SECOND
START = 1800 * SECOND
LAST = 21600 * SECOND
END = 23400 * SECOND
STOP = END - STEP
LAG = 5_000_000


def hedge_size(delta, current, rms, fee):
    risk = 5 * max(0.25, rms)
    best = current
    score = risk * abs(delta + current)
    for k in (floor(-delta), ceil(-delta)):
        value = risk * abs(delta + k) + fee * abs(k - current)
        if value < score - 1e-10:
            best, score = k, value
    if abs(delta + best) > 1:
        return (-1 if delta > 0 else 1) * floor(abs(delta) + 0.5)
    return best


class Hedge:
    def __init__(self, session, transactions):
        self.session = session
        self.transactions = transactions
        self.position = self.known = self.request = 0
        self.arrival = self.reason = None
        self.used = {1: 0, -1: 0}
        self.stamp = -1

    def send(self, t, quantity, reason):
        if quantity and not self.request and t + 2 * LAG <= STOP:
            self.request = quantity
            self.arrival = t + LAG
            self.reason = reason

    def execute(self, t, quantity, reason, spent=None):
        q = self.session.mes(t)
        if not q:
            return
        if self.stamp != q["at"]:
            self.stamp = q["at"]
            self.used = {1: 0, -1: 0}
        side = 1 if quantity > 0 else -1
        price = q["ask" if side > 0 else "bid"]
        size = q["as" if side > 0 else "bs"]
        used = self.used[side]
        if spent is not None:
            used = max(used, spent.get(price, 0))
        qty = side * min(abs(quantity), max(0, size - used))
        if qty:
            self.used[side] = used + abs(qty)
            if spent is not None:
                spent[price] = self.used[side]
            self.position += qty
            self.transactions.append(
                dict(time=t, leg="MES", id="MES", qty=qty, px=price, why=reason)
            )

    def advance(self, t):
        if self.request and t >= self.arrival:
            if self.reason:
                self.execute(self.arrival, self.request, self.reason)
                self.reason = None
            if t >= self.arrival + LAG:
                self.known = self.position
                self.request = 0

    def close(self):
        first = STOP + LAG
        spent = {}
        if self.position and self.stamp >= first - SECOND:
            q = self.session.mes(self.stamp + 1)
            if q:
                side = -1 if self.position > 0 else 1
                spent[q["ask" if side > 0 else "bid"]] = self.used[side]
        for t in range(first, END, 2 * LAG):
            if not self.position:
                break
            self.execute(t, -self.position, "close" if t == first else "retry", spent)
