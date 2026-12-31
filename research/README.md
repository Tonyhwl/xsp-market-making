# Option execution and path risk

A small Python research library for pricing European options, replaying one synthetic option book with a futures hedge and measuring how execution uncertainty affects Sharpe.

## Run locally

Use Python 3.11 or newer. The library and tests use the standard library. From the extracted project directory run

```sh
python -m unittest discover -s tests -v
python -m xsp_research
python -m xsp_research --csv examples/synthetic.csv --lag 1
```

The first demonstration should report two option fills and 520 cents net. The CSV example contains four invented days and two execution paths. Both examples run offline.

## Use your own panel

Supply a CSV with one row per date and draw for a single strategy and execution setting. Use ISO dates, integer draw IDs, daily net P&L in consistent units and an optional segment identifying consecutive periods. Each date needs the same draws. A segment break prevents lagged covariance from crossing a gap. The CLI reports individual Sharpes, their median, Sharpe of the daily averages and a ratio using the root mean square of individual daily volatilities. Annualisation uses 252 days.

## Scope

- `pricing.py` implements Black-76, forward Greeks, implied-volatility inversion, two-anchor interpolation in log strike and a size-weighted midpoint. Vega uses a unit change in volatility and theta a year of elapsed time at fixed forward.
- `replay.py` models one series, one resting unit per side, queue depletion, cancellation delays, partial futures execution and cash settlement. Only exact-price prints strictly after arrival and before effective cancellation can fill. Prices use option ticks and futures quarter-points. Each hedge call requires a fresh market snapshot. Times use a common integer unit.
- `statistics.py` includes path risk, segmented Bartlett variance, paired date resampling and chronological drawdown.

The public example uses synthetic orders, caller-supplied allocation and nearest-contract hedging. The private study uses a multi-series event engine, fitted market surfaces, historical quote-response estimates, assumed allocation, portfolio controls and cost-aware hedging. Private trading parameters and licensed feeds are omitted. These examples reproduce the public calculations only. They cannot regenerate the private backtest or place trades.
