# Trading strategies

All strategies are **experimental and unvalidated**. None is presented as profitable. Doing nothing is always allowed.

| Strategy | Where | Rule | Exit |
|---|---|---|---|
| Main momentum | `engine.py` (main wallet) | 12-sample mid rise ≥ 0.8%, spread ≤ 0.3% | +3% / −2.5% net or 60 cycles |
| cash | sandbox benchmark | Never trades | — |
| btc_hold | sandbox benchmark | Buy BTC once with all cash | Never |
| dca | sandbox benchmark | $10 BTC every 120 observations | Never |
| momentum | sandbox | 0.8% rise over 12 observations | Momentum turns negative or stop |
| mean_reversion | sandbox | z-score ≤ −2 vs 20-observation mean | Back at the mean or stop |
| breakout | sandbox | Above the prior 20-observation high | Below the prior 10-observation low or stop |
| trend | sandbox | 5-observation mean above the 20-observation mean | Cross under or stop |
| volatility_squeeze | sandbox | Range < 0.5% over 20, then a new high | Below the 20-observation mean or stop |
| Penny compound growth | all | Sizing uses current equity (10%), so gains and losses compound through realized returns: B(n) = B(0)·∏(1+r) | — |
| Statistical arbitrage | **not implemented** | Needs pair research and aligned cross-product data | — |

Shared Guardian limits: 10% of equity per entry, 3 positions, $5 minimum, 0.3% spread cap, 2% daily-loss halt, 10% drawdown halt, 10 entries per day, −2.5% stop. Fees default to 0.6% and slippage to 0.1% per side, as illustrative assumptions.

Promotion into the main wallet needs the checklist in `competition.promotion_report`, the owner's approval and a reviewed code change.
