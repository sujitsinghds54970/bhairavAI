# Investing Power Financial Formula Library

Status: **Implemented as a deterministic, isolated calculation library; not yet
connected to an API, database, market-data provider, or user interface.**

Implementation: `apps/api/src/investing/domain/calculations.py`
Version: `1.0.0`

## Conventions

- Monetary and price inputs use `Decimal`, integer, or decimal-string values.
  Binary floating-point inputs are rejected.
- Prices must be positive. Price series must already be ordered, in one
  currency, and adjusted consistently for splits and other corporate actions.
- Inputs are not silently dropped or imputed. Invalid, non-finite, or missing
  observations must be rejected at the calling data boundary.
- A `None` result means the ratio is undefined under the documented denominator
  rule; it is not a zero.
- Periodic return units are fractional: `0.10` means 10%. Valuation ratios are
  expressed as multiples; other ratios are fractions.
- Output precision uses the active Python `Decimal` context (28 digits for
  exponentiation and square roots in this implementation). No monetary display
  rounding is performed here.
- This library does not resolve timestamps, time zones, currencies, data
  provenance, or corporate actions. Callers must validate those inputs before
  calculation and retain source timestamps and calculation-version metadata.

## Return and risk calculations

| Calculation | Formula and assumptions | Invalid or insufficient input |
|---|---|---|
| Simple return | `(end - start) / start`; same currency and adjustment basis. | Start must be positive; end cannot be negative. |
| Compounded return | `product(1 + r_i) - 1`; an empty sequence returns zero. | Each simple return must be at least `-1`. |
| CAGR | `(end / start) ** (1 / years) - 1`; assumes positive endpoints and a positive elapsed duration in years. | Non-positive endpoint or duration raises `ValueError`. |
| Maximum drawdown | Maximum observed `(running_peak - price) / running_peak`; reports a non-negative magnitude, not a signed return. | Requires at least one positive price. |
| Annualized volatility | `sample_stddev(periodic_returns) * sqrt(periods_per_year)`; sample variance uses denominator `n - 1`. | Requires at least two returns, a positive annualization count, and returns no lower than `-1`. |

`periods_per_year` is supplied by the caller; the library does not assume a
trading calendar or infer a market's sessions.

## Technical indicators

| Indicator | Initialization and warm-up |
|---|---|
| SMA | Arithmetic mean of the current window; values before the first full window are `None`. |
| EMA | Seeded with the first full-window SMA, then `EMA_t = alpha * price_t + (1 - alpha) * EMA_(t-1)`, `alpha = 2 / (period + 1)`. Values before the seed are `None`. |
| RSI | Wilder-smoothed gains and losses; the first value requires `period` price changes. Flat prices produce 50; zero average loss with positive gain produces 100; zero average gain with positive loss produces 0. Warm-up values are `None`. |
| MACD | Difference between fast and slow EMAs; signal is an EMA of the MACD line. Defaults are 12, 26, and 9 periods. Each output is aligned to the input series and is `None` during its own warm-up. |
| Bollinger Bands | Window SMA plus/minus `k` times the **population** standard deviation of that window. Default window is 20 and `k` is 2. Warm-up values are `None`. |

All indicator periods must be positive integers. MACD also requires the fast
period to be less than the slow period. Bollinger standard deviations must be
positive.

## Fundamental calculations

| Calculation | Formula | Undefined handling |
|---|---|---|
| EPS | `net_income / weighted_average_shares` | Share count must be positive. |
| P/E | `price / EPS` | Returns `None` for zero or negative EPS; negative-earnings multiples are not presented as ordinary positive valuation multiples. |
| P/B | `price / book_value_per_share` | Returns `None` for zero or negative book value per share. |
| ROE | `net_income / average_equity` | Returns `None` for non-positive average equity. |
| ROA | `net_income / average_assets` | Returns `None` for non-positive average assets. |
| Debt-to-equity | `total_debt / total_equity` | Debt cannot be negative; returns `None` for non-positive equity. |
| Current ratio | `current_assets / current_liabilities` | Assets cannot be negative; returns `None` for non-positive liabilities. |

These formulas do not establish the accounting period, source standard, share
class, diluted-share methodology, or restatement policy. A future data adapter
must preserve these inputs and their source metadata.

## Reference checks

The focused test suite asserts:

- 100 to 110 yields a simple return of 10%.
- Sequential returns of +10% and -10% compound to -1%.
- 100 to 121 over two years yields 10% CAGR.
- A fall from a peak of 120 to 90 is a 25% maximum drawdown.
- P/E is undefined for zero or negative EPS.
- Invalid denominators, non-finite values, binary floats, and insufficient
  volatility observations fail explicitly.

No investment recommendation, forecast, or trade decision may treat these
calculations as a substitute for verified source data or independent risk
controls.
