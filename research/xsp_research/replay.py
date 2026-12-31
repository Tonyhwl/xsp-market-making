"""Single-series, integer-tick replay with external decisions and cash in cents."""
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Controls:
    limit: int
    submit_delay: int
    cancel_delay: int
    maker_fee: int
    future_fee: int
    expiry_fee: int

    def __post_init__(self):
        fields = (self.limit, self.submit_delay, self.cancel_delay, self.maker_fee,
                  self.future_fee, self.expiry_fee)
        if not all(type(x) is int and x >= 0 for x in fields) or not self.limit:
            raise ValueError('Expected positive limit and non-negative integer delays and fees')


@dataclass
class Order:
    side: int
    price: int
    arrival: int
    ahead: int
    cancel_at: int | None = None


@dataclass(frozen=True)
class Flow:
    time: int
    leg: str
    quantity: int
    cash: int
    fee: int
    spread: int = 0


class Replay:
    """One synthetic XSP series and its MES hedge. The caller supplies time units."""

    def __init__(self, controls):
        self.controls = controls
        self.time = -1
        self.last_hedge = -1
        self.options = self.futures = 0
        self.orders = {}
        self.flows = []
        self.closed = False

    def _advance(self, t):
        if self.closed or type(t) is not int or t < self.time or t < 0:
            raise ValueError('Closed or non-chronological event')
        self.time = t
        self.orders = {key: order for key, order in self.orders.items()
                       if order.cancel_at is None or t < order.cancel_at}

    def quote(self, t, side, price_ticks, ahead):
        self._advance(t)
        if type(side) is not int or abs(side) != 1 or side in self.orders:
            raise ValueError('One outstanding order per side')
        if type(price_ticks) is not int or price_ticks <= 0 or type(ahead) is not int or ahead < 0:
            raise ValueError('Invalid price or queue')
        other = self.orders.get(-side)
        if other and side*(price_ticks-other.price) >= 0:
            raise ValueError('Self-cross')
        if abs(self.options+side) > self.controls.limit:
            raise ValueError('Inventory not available')
        self.orders[side] = Order(side, price_ticks, t+self.controls.submit_delay, ahead)

    def cancel(self, t, side):
        self._advance(t)
        order = self.orders.get(side)
        if not order:
            raise ValueError('Missing order')
        if order.cancel_at is None:
            order.cancel_at = t+self.controls.cancel_delay

    def trade(self, t, side, price_ticks, quantity, midpoint_half_ticks, allocated=True):
        """Side refers to the resting order. The external allocation flag is explicit."""
        self._advance(t)
        if type(side) is not int or abs(side) != 1 or type(allocated) is not bool:
            raise ValueError('Invalid side or allocation')
        if not all(type(v) is int and v > 0 for v in (price_ticks, quantity, midpoint_half_ticks)):
            raise ValueError('Invalid print')
        order = self.orders.get(side)
        if order is None or order.arrival >= t or price_ticks != order.price:
            return False
        consumed = min(order.ahead, quantity)
        order.ahead -= consumed
        if not allocated or quantity == consumed:
            return False
        del self.orders[side]
        self.options += side
        spread = side*50*(midpoint_half_ticks-2*price_ticks)
        self.flows.append(Flow(t, 'option', side, -side*price_ticks*100,
                               self.controls.maker_fee, spread))
        return True

    def target(self, forward_delta):
        """Nearest integral MES hedge, with ties rounded to even."""
        if not isfinite(forward_delta) or abs(forward_delta) > 1:
            raise ValueError('Unexpected delta')
        return round(-2*self.options*forward_delta)

    def hedge(self, t, target, bid_quarters, ask_quarters, bid_size, ask_size):
        """One new market snapshot per call, with no implicit liquidity refresh."""
        self._advance(t)
        fields = (target, bid_quarters, ask_quarters, bid_size, ask_size)
        if not all(type(v) is int for v in fields) or min(bid_size, ask_size) < 0:
            raise ValueError('Invalid hedge snapshot')
        if not 0 < bid_quarters <= ask_quarters:
            raise ValueError('Crossed or missing futures quote')
        if t <= self.last_hedge:
            raise ValueError('A hedge needs a new snapshot')
        self.last_hedge = t
        request = target-self.futures
        executed = max(-bid_size, min(ask_size, request))
        if executed:
            price = ask_quarters if executed > 0 else bid_quarters
            self.futures += executed
            self.flows.append(Flow(t, 'future', executed, -executed*price*125,
                                   abs(executed)*self.controls.future_fee))
        return request-executed

    def finish(self, t, payoff_cents):
        self._advance(t)
        if self.orders or self.futures:
            raise ValueError('Unresolved order or futures balance')
        if type(payoff_cents) is not int or payoff_cents < 0:
            raise ValueError('Settlement must be cents per contract')
        if self.options:
            self.flows.append(Flow(t, 'expiry', -self.options, self.options*payoff_cents,
                                   abs(self.options)*self.controls.expiry_fee))
            self.options = 0
        self.closed = True
        return sum(f.cash-f.fee for f in self.flows)
