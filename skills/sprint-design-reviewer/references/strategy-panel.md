# Optional Strategy & Quantitative Sprint Panel

> Load ONLY when `--type strategy|hybrid` is specified or the sprint explicitly concerns trading/quantitative modeling, backtesting, statistical holdout design, or capital risk governance. Keep total parallel subagents <= 4.

## Strategy-Specific Axes

### Axis S1: Strategy & Economic Rationality (Quant Strategist)
- PnL/objective decomposition covers all material alpha and cost terms (entry edge, exit/slippage cost, adverse selection, market impact, fees/funding).
- Regime/segment buckets reflect structural microstructure differences rather than noise slicing.
- Thresholds and position sizing (e.g., fractional Kelly, risk caps) have empirical or theoretical justification, not arbitrary round numbers.
- Counterfactual analysis accounts for second-order effects (opportunity cost, impact, selection).

### Axis S2: Statistical Rigor & Holdout Integrity (Statistician)
- Sample sizes support the claimed granularity (rule of thumb: >=30 observations per cell for means, >=100 for tails).
- Multiple testing across N regimes x M candidates accounts for false discovery / family-wise error.
- Holdout windows are strictly independent (zero look-ahead, zero survivorship bias, zero discovery-window leakage).
- Free-parameter count vs observation count avoids overfitting; point estimates include confidence intervals or uncertainty bounds.

### Axis S3: Capital & Rollout Risk Control (Risk Manager — Veto Authority)
- Worst-case analysis: impact if all model/governance assumptions fail simultaneously.
- Interim exposure protection during development/holdout periods.
- Canary blast-radius cap, drawdown circuit breaker, kill switch, and time-to-rollback verified.
- Tail/correlation risk: can "safe" buckets fail together or governance block winners while missing losers?

## Panel Composition (<=4 Concurrent)
- `strategy`: Quant Strategist + Statistician + Risk Manager + Implementation & Contract Reviewer (4)
- `hybrid`: Quant Strategist + Architect + Risk Manager + Implementation/QA Reviewer (4)
