# XSP Options Market Making

Single-session replay of same-day XSP options with integer MES futures hedges. Python 3.10+ with standard library dependencies only.

## Execution risk

The [standalone research package](research/) uses Python 3.11+ and synthetic data. It compares the Sharpe ratio of average daily P&L with the distribution of Sharpe ratios across individual execution paths. Averaging fills across simulations can hide the risk faced by a single market maker.

```sh
cd research
python -m xsp_research --csv examples/synthetic.csv --lag 1
python -m unittest discover -s tests
cd ..
```

## Run the session simulator

From the project root, run the synthetic session and verify its ledger.

```sh
python example.py
python example.py | python ledger.py
python -m unittest discover -s tests
```

The example buys one call at $0.31 and sells it at $0.36. The option earns $5.00, the futures hedge loses $1.25 and fees total $0.46. The ledger returns $3.29.

## Replay

```python
from example import synthetic
from src.session import Session
from src.replay import Replay
from ledger import Ledger

data = synthetic()
result = Replay(Session(data)).run()
Ledger.verify(result)
print(result["net"])
```

Use the dictionary in `example.py` as the input schema. Each session needs three quoting inputs. The example values are illustrative.

| Input | Meaning |
| --- | --- |
| entryEdge | Extra dollars required to open a contract |
| gammaSkew | Dollar adjustment per unit of normalised gamma |
| hedgePenalty | Weight on incremental hedge costs |

Event and depth times are integer nanoseconds from 09:30 ET. Option event prices use cents. Calibration quotes, strikes and settlement use index points. MES depth uses futures points. Preserve event order at tied timestamps.

| Event kind | Action |
| --- | --- |
| -1 | Reset a quote window |
| 0 | Reset and evaluate a new quote |
| 1 | Review existing quotes |
| 2 | Process a trade |
| 3 | Process a trade during cancellation |

Supply each 30-second snapshot using only information available at its grid time. Compute the trailing MES RMS move and option trade recency upstream. Settlement enters only at expiry.

## Model

- Estimate the forward by put-call parity and interpolate total variance in log strike. Withhold both legs of the target strike. Use Black-76 for pricing and Greeks.
- Reserve outstanding orders through cancellation. Test gamma and shock under pending fills. A final-half-hour exception allows reducing trades that may increase portfolio risk.
- Hedge after fills and on the grid. Account for futures latency, displayed depth and retries on closure. Unresolved futures positions return a null net result.
- Match exact prices after queue depletion by default. For stochastic allocation call `run(history, draw)`. Supply earlier ISO dates in `history["previous"]` and nonempty `bid` and `ask` curves in `history["table"]`. Each curve contains ascending pairs of age in nanoseconds and survival probability. Improved quotes use an additional 50% transfer draw.

This package uses prepared events. It excludes historical data, fitted settings and live trading connections. The example demonstrates accounting. Historical fills and profitability require separate validation.

## Development

```sh
python -m pip install -r requirements-dev.txt
python -m flake8 .
```
