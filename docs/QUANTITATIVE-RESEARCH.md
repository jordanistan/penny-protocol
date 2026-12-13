# Quantitative research method

1. **Data.** Only real public quotes (live) or operator-supplied real history (replay). Missing data is never filled in.
2. **Costs.** Every result includes spread, fees, slippage, precision rounding and observed depth.
3. **Benchmarks.** Cash, BTC buy-and-hold, DCA (sandboxes) and Codex's equal-weight five-product hold (replay) on matching timestamps.
4. **Out-of-sample.** `validation.py` uses chronological splits and rolling/anchored walk-forward windows; each test window is replayed from a fresh $100.
5. **Uncertainty.** Wilson intervals for proportions; a seeded percentile bootstrap for mean window return; minimum sample sizes (30 returns for Sharpe/Sortino, 3 windows, 30 forecasts for calibration).
6. **Calibration.** Before any probability can drive an EV decision, it must be recorded before the outcome and scored with Brier score, ECE and reliability bins (`validation.calibration_report`). No calibrated model exists yet, so `protocol.py` rejects any `confidence` that lacks calibration evidence.
7. **Metrics.** `metrics.py`: return, drawdown, Sharpe, Sortino, profit factor, win rate, win/loss ratio, expectancy, fees, turnover, exposure, realized and unrealized P&L.
8. **Multiple testing.** Eight strategies compete; the best one will look good by chance. Promotion requires out-of-sample evidence and beating benchmarks, and failures stay on the leaderboard.

EV = P(win)·gain − P(loss)·loss − costs (`metrics.expected_value`); it never derives P(win).
