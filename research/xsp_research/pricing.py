"""European futures-option values in index points and forward sensitivities."""
from dataclasses import dataclass
from math import exp, isfinite, log, sqrt
from statistics import NormalDist

NORMAL = NormalDist()


@dataclass(frozen=True)
class Mark:
    price: float
    delta: float
    gamma: float
    vega: float
    theta: float


@dataclass(frozen=True)
class Option:
    strike: float
    years: float
    rate: float
    put: bool = False

    def __post_init__(self):
        if not all(map(isfinite, (self.strike, self.years, self.rate))):
            raise ValueError('Non-finite instrument')
        if self.strike <= 0 or self.years <= 0:
            raise ValueError('A live option requires positive strike and time')

    def mark(self, forward, vol):
        if not all(isfinite(x) and x > 0 for x in (forward, vol)):
            raise ValueError('Expected positive finite forward and volatility')
        sign = -1 if self.put else 1
        width = vol*sqrt(self.years)
        d1 = log(forward/self.strike)/width + width/2
        d2 = d1 - width
        discount = exp(-self.rate*self.years)
        delta = sign*discount*NORMAL.cdf(sign*d1)
        price = forward*delta - sign*discount*self.strike*NORMAL.cdf(sign*d2)
        gamma = discount*NORMAL.pdf(d1)/(forward*width)
        vega = discount*forward*NORMAL.pdf(d1)*sqrt(self.years)
        theta = self.rate*price - gamma*(forward*vol)**2/2
        return Mark(price, delta, gamma, vega, theta)

    def implied(self, forward, premium):
        if not isfinite(forward) or forward <= 0:
            raise ValueError('Invalid forward')
        sign = -1 if self.put else 1
        discount = exp(-self.rate*self.years)
        floor = discount*max(sign*(forward-self.strike), 0)
        ceiling = discount*(self.strike if self.put else forward)
        if not floor < premium < ceiling:
            raise ValueError('No finite positive implied volatility')
        low, high = 0., 1.
        for _ in range(64):
            if self.mark(forward, high).price >= premium:
                break
            high *= 2
        else:
            raise ArithmeticError('Volatility bracket unavailable')
        for _ in range(100):
            trial = (low+high)/2
            error = self.mark(forward, trial).price-premium
            if abs(error) <= 1e-12*max(1., premium):
                return trial
            if error < 0:
                low = trial
            else:
                high = trial
        raise ArithmeticError('Volatility did not converge')

    def interpolate(self, forward, left, right):
        """Use two independent (strike, same-type premium) observations."""
        k1, p1 = left
        k2, p2 = right
        if not 0 < k1 < self.strike < k2:
            raise ValueError('The target must lie strictly between the anchors')
        v1 = Option(k1, self.years, self.rate, self.put).implied(forward, p1)
        v2 = Option(k2, self.years, self.rate, self.put).implied(forward, p2)
        w = log(self.strike/k1)/log(k2/k1)
        return sqrt((1-w)*v1**2 + w*v2**2)


def microprice(bid, ask, bid_size, ask_size):
    if not (0 < bid <= ask and min(bid_size, ask_size) > 0 and
            all(map(isfinite, (bid, ask, bid_size, ask_size)))):
        raise ValueError('Invalid market')
    return (ask*bid_size + bid*ask_size)/(bid_size+ask_size)
