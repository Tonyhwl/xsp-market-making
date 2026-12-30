import unittest
from math import exp

from example import synthetic
from ledger import Ledger
from src.execution import Allocation, uniform
from src.hedging import Hedge, hedge_size
from src.pricing import Smile, black76
from src.replay import Replay
from src.risk import Exposure, breaches
from src.session import Session


class PricingTests(unittest.TestCase):
    def test_greeks(self):
        def mark(f=100, vol=0.25):
            return black76(f, 101, 0.25, vol)

        c = mark()
        p = black76(100, 101, 0.25, 0.25, True)
        self.assertAlmostEqual(c.fair - p.fair, -exp(-0.01))
        self.assertAlmostEqual(c.delta - p.delta, exp(-0.01))
        up, down = mark(100.001), mark(99.999)
        self.assertAlmostEqual((up.fair - down.fair) / 0.002, c.delta)
        self.assertAlmostEqual((up.delta - down.delta) / 0.002, c.gamma)
        self.assertAlmostEqual(
            (mark(vol=0.25001).fair - mark(vol=0.24999).fair) / 0.00002, c.vega
        )
        with self.assertRaises(ValueError):
            black76(100, 100, 0, 0.2)

    def test_withheld_strike(self):
        chain = synthetic()["snapshots"][0]["chain"]
        fit = Smile.fit(chain, 1800)[0, 100]
        self.assertAlmostEqual(fit[0], 99.95)
        self.assertAlmostEqual(fit[1], 0.35)
        chain[2].update(call=dict(bid=1, ask=1.01), put=None)
        self.assertEqual(Smile.fit(chain, 1800)[0, 100], fit)
        self.assertNotIn((0, 100), Smile.fit(chain[2:], 1800))

    def test_pending_orders(self):
        b = Exposure()
        order = Exposure(0.9, 2, 0.3, 0.55)
        self.assertEqual(breaches(b, [], order, 0, 0), (False, False))
        self.assertTrue(breaches(b, [order], order, 0, 0)[0])
        self.assertTrue(breaches(b, [], order, 0, 2)[1])
        self.assertTrue(breaches(Exposure(weight=0.7), [], order, 0, 0)[0])

    def test_hedging_costs(self):
        self.assertEqual(hedge_size(0.53, 0, 0.25, 1), 0)
        self.assertEqual(hedge_size(1.1, 0, 0.25, 100), -1)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.data = synthetic()
        self.q, self.p = self.data["events"][:2]

    def replay(self, *events):
        result = Replay(Session(dict(self.data, events=events))).run()
        Ledger.verify(result)
        return result

    def test_example(self):
        r = self.replay(*self.data["events"])
        self.assertEqual([x["qty"] for x in r["transactions"]], [1, -1, -1, 1])
        self.assertEqual(r["transactions"][1]["time"] - self.p["t"], 5_000_000)
        self.assertEqual(r["costs"], 0.46)
        self.assertEqual(r["net"], 3.29)

    def test_cancel_latency(self):
        reset = dict(self.q, kind=-1, t=self.p["t"])
        for dt in (0, 999999, 1000000):
            r = self.replay(self.q, reset, dict(self.p, t=self.p["t"] + dt, kind=3))
            self.assertEqual(r["settled"], int(dt < 1000000))
            self.assertEqual(r["net"], -18.06 if dt < 1000000 else 0)

    def test_arrival_and_ordering(self):
        self.assertEqual(
            self.replay(self.q, dict(self.p, t=self.q["t"] + 1000000))["fills"], 0
        )
        crossed = dict(self.q, t=self.q["t"] + 1, b=27, a=31, kind=-1)
        self.assertEqual(self.replay(self.q, crossed, self.p)["fills"], 0)
        with self.assertRaises(ValueError):
            Session(dict(self.data, events=[self.p, self.q]))

    def test_queue(self):
        q, p = dict(self.q, b=31, a=37), dict(self.p, b=31, a=37, size=2)
        self.assertEqual(self.replay(q, p)["fills"], 0)
        self.assertEqual(self.replay(q, p, dict(p, t=p["t"] + 1, size=1))["fills"], 1)

    def test_transfer(self):
        history = dict(
            previous=["2030-01-01"], table=dict(bid=[[10**9, 0.6]], ask=[[10**9, 0.6]])
        )
        self.data["events"] = [self.q, dict(self.p, price=30)]
        engine = Replay(Session(self.data))
        self.assertEqual(engine.run()["fills"], 0)
        for draw in range(24):
            result = engine.run(history, draw)
            passed = uniform(7, draw, 0, 1) < 0.6 and uniform(7, draw, 1, 3) < 0.5
            self.assertEqual(result["fills"], int(passed))
            Ledger.verify(result)

    def test_invalid_history(self):
        for curve in ([], [[-1, 0]], [[1, 1.1]], [[2, 1], [1, 0]]):
            with self.assertRaises(ValueError):
                Allocation(
                    self.data["day"],
                    dict(previous=["2030-01-01"], table=dict(bid=curve, ask=curve)),
                    0,
                )
        with self.assertRaises(ValueError):
            Allocation(self.data["day"], dict(previous=["2030-01-01"]), 0)
        with self.assertRaises(ValueError):
            Allocation(self.data["day"], dict(previous=[self.data["day"]]), 0)

    def test_explicit_settings(self):
        for key in self.data["quoting"]:
            with self.assertRaises(ValueError):
                Session(dict(self.data, quoting=dict(self.data["quoting"], **{key: None})))
        self.data["quoting"]["entryEdge"] = 100
        self.assertEqual(self.replay(*self.data["events"])["fills"], 0)

    def test_close_depth(self):
        hedge = Hedge(Session(self.data), [])
        hedge.position = 5
        hedge.close()
        self.assertEqual(hedge.position, 1)
        self.assertEqual(len(hedge.transactions), 1)
