"""Regression tests use constructed observations exclusively."""
from datetime import date
from math import exp, sqrt
from statistics import mean, variance
from unittest import TestCase

from xsp_research.__main__ import example
from xsp_research.pricing import Option, microprice
from xsp_research.replay import Controls, Replay
from xsp_research.statistics import Panel, drawdown, long_variance


class TestPricing(TestCase):
    def setUp(self):
        self.call = Option(120, .2, .018)
        self.put = Option(120, .2, .018, True)

    def test_parity(self):
        a, b = (o.mark(121, .34) for o in (self.call, self.put))
        self.assertAlmostEqual(a.price-b.price, exp(-.018*.2))
        self.assertAlmostEqual(a.delta-b.delta, exp(-.018*.2))
        self.assertAlmostEqual(a.gamma, b.gamma)
        self.assertAlmostEqual(a.vega, b.vega)

    def test_local_sensitivities(self):
        x, v = 121., .26
        m = self.put.mark(x, v)
        step = 1e-4
        lo, hi = (self.put.mark(x+h, v) for h in (-step, step))
        self.assertAlmostEqual((hi.price-lo.price)/(2*step), m.delta, places=6)
        self.assertAlmostEqual((hi.delta-lo.delta)/(2*step), m.gamma, places=6)
        lo, hi = (self.put.mark(x, v+h) for h in (-step, step))
        self.assertAlmostEqual((hi.price-lo.price)/(2*step), m.vega, places=5)
        lo, hi = (Option(120, .2+h, .018, True).mark(x, v) for h in (-step, step))
        self.assertAlmostEqual((lo.price-hi.price)/(2*step), m.theta, places=5)

    def test_round_trip_and_interpolation(self):
        for option in self.call, self.put:
            price = option.mark(119, .29).price
            self.assertAlmostEqual(option.implied(119, price), .29)
        pairs = [(k, Option(k, .2, .018).mark(119, .32).price) for k in (114, 127)]
        self.assertAlmostEqual(self.call.interpolate(119, *pairs), .32)
        self.assertRaises(ValueError, self.call.interpolate, 119, *reversed(pairs))

    def test_bounds(self):
        self.assertRaises(ValueError, self.put.implied, 119, 0)
        self.assertRaises(ValueError, self.call.implied, 120, 121)
        self.assertRaises(ValueError, self.call.mark, 120, float('nan'))
        self.assertRaises(ValueError, Option, 100, 0, .1)
        self.assertRaises(ValueError, microprice, 2, 1, 1, 1)

    def test_size_imbalance(self):
        self.assertAlmostEqual(microprice(80, 84, 7, 3), 82.8)


class TestChronology(TestCase):
    def setUp(self):
        self.b = Replay(Controls(3, 2, 4, 7, 11, 29))

    def test_entry_and_exit(self):
        self.assertEqual(example()['net_cents'], 520)
        self.assertEqual(example()['fills'], 2)

    def test_cancel_in_flight(self):
        self.b.quote(0, 1, 50, 0)
        self.assertFalse(self.b.trade(2, 1, 50, 1, 102))
        self.b.cancel(3, 1)
        self.assertRaises(ValueError, self.b.quote, 4, 1, 49, 1)
        self.assertTrue(self.b.trade(6, 1, 50, 1, 102))
        self.assertEqual(self.b.finish(8, 5400), 364)
        self.assertRaises(ValueError, self.b.finish, 9, 0)

    def test_no_fill_on_cancel_tie(self):
        self.b.quote(0, -1, 52, 0)
        self.b.cancel(3, -1)
        self.b.cancel(5, -1)
        self.assertFalse(self.b.trade(7, -1, 52, 1, 102))
        self.assertEqual(self.b.finish(8, 8000), 0)

    def test_queue(self):
        self.b.quote(0, 1, 50, 2)
        self.assertFalse(self.b.trade(3, 1, 49, 4, 101))
        self.assertFalse(self.b.trade(4, 1, 50, 2, 101))
        self.assertFalse(self.b.trade(5, 1, 50, 1, 101, allocated=False))
        self.assertTrue(self.b.trade(6, 1, 50, 2, 101))
        self.assertEqual(self.b.flows[0].spread, 50)
        self.assertRaises(ValueError, self.b.trade, 5, 1, 50, 1, 101)

    def test_inventory(self):
        for i in range(3):
            self.b.quote(i*4, -1, 80, 0)
            self.assertTrue(self.b.trade(i*4+3, -1, 80, 1, 158))
        self.assertRaises(ValueError, self.b.quote, 14, -1, 81, 0)
        self.b.quote(16, 1, 78, 0)
        self.assertRaises(ValueError, self.b.finish, 17, 0)
        self.assertTrue(self.b.trade(20, 1, 78, 1, 158))
        self.assertEqual(self.b.options, -2)

    def test_partial_hedge(self):
        self.assertEqual(self.b.hedge(2, -3, 120, 121, 1, 3), -2)
        self.assertRaises(ValueError, self.b.hedge, 2, -3, 120, 121, 1, 3)
        self.assertRaises(ValueError, self.b.finish, 3, 0)
        self.assertEqual(self.b.hedge(4, 0, 123, 124, 1, 1), 0)
        self.assertEqual(self.b.finish(6, 0), -522)


class TestStatistics(TestCase):
    def setUp(self):
        self.days = tuple(date(2002, 1, i) for i in range(1, 5))
        self.samples = ((2, 8), (-2, 4), (6, -4), (4, 2))
        self.x = Panel(self.days, (0, 1), self.samples, ('a', 'a', 'b', 'b'))

    def test_risk(self):
        r = self.x.summary()
        paths = list(zip(*self.samples))
        sd = sqrt(mean(variance(x) for x in paths))
        self.assertAlmostEqual(r['typical_path_sd'], sd)
        self.assertAlmostEqual(r['single_path_ratio'], sqrt(252)*2.5/sd)
        self.assertGreater(r['sharpe_on_mean'], r['single_path_ratio'])

    def test_no_gap_covariance(self):
        self.assertAlmostEqual(long_variance([2., 0., 2., 0.], 1, self.x.segments), 2/3)
        self.assertEqual(self.x.paired_interval(self.x, 128, 7), (0, 0))

    def test_degenerate(self):
        self.assertRaises(ValueError, long_variance, [1.], 0, ('a',))
        r = Panel(self.days, (3,), ((5,),)*4, self.x.segments).summary()
        self.assertIsNone(r['median_sharpe'])
        self.assertIsNone(r['adjusted_ratio'])

    def test_bad_data(self):
        row = dict(date='2002-01-01', draw=3, net=1)
        self.assertRaises(ValueError, Panel.from_rows, [row, row])
        self.assertRaises(ValueError, Panel.from_rows, [row, dict(row, date='2002-01-03', draw=5)])
        self.assertRaises(ValueError, drawdown, [[1, 2]])

    def test_overnight_cash(self):
        self.assertEqual(drawdown([[0, 12, 4], [0, -7, 2]]), 15)
