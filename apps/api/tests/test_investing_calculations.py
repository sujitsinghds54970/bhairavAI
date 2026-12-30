from collections.abc import Callable
from decimal import Decimal

import pytest

from src.investing.domain.calculations import (
    annualized_volatility,
    bollinger_bands,
    cagr,
    compounded_return,
    current_ratio,
    debt_to_equity,
    earnings_per_share,
    exponential_moving_average,
    maximum_drawdown,
    moving_average_convergence_divergence,
    price_to_book,
    price_to_earnings,
    relative_strength_index,
    return_on_assets,
    return_on_equity,
    simple_moving_average,
    simple_return,
)

D = Decimal


def test_simple_return_from_100_to_110_is_ten_percent() -> None:
    assert simple_return("100", "110") == D("0.1")


def test_compounded_sequential_returns_of_plus_and_minus_ten_percent() -> None:
    assert compounded_return(["0.1", "-0.1"]) == D("-0.01")


def test_cagr_from_100_to_121_over_two_years_is_ten_percent() -> None:
    assert cagr("100", "121", "2") == D("0.1")


def test_maximum_drawdown_from_120_to_90_is_twenty_five_percent() -> None:
    assert maximum_drawdown(["100", "120", "90"]) == D("0.25")


@pytest.mark.parametrize("earnings", ["0", "-1"])
def test_pe_is_undefined_for_zero_or_negative_earnings(earnings: str) -> None:
    assert price_to_earnings("20", earnings) is None


def test_financial_ratios_and_eps_use_decimal_inputs() -> None:
    assert earnings_per_share("500", "100") == D("5")
    assert price_to_earnings("100", "5") == D("20")
    assert price_to_book("30", "10") == D("3")
    assert return_on_equity("15", "100") == D("0.15")
    assert return_on_assets("10", "200") == D("0.05")
    assert debt_to_equity("50", "100") == D("0.5")
    assert current_ratio("200", "100") == D("2")


def test_sma_and_ema_have_explicit_warmup_values() -> None:
    values = ["1", "2", "3", "4"]
    assert simple_moving_average(values, 3) == (None, None, D("2"), D("3"))
    assert exponential_moving_average(values, 3) == (None, None, D("2"), D("3"))


def test_rsi_is_none_during_warmup_and_handles_flat_prices() -> None:
    assert relative_strength_index(["10", "10", "10"], 2) == (None, None, D("50"))


def test_macd_and_bollinger_bands_return_aligned_series() -> None:
    prices = [str(value) for value in range(1, 41)]
    macd = moving_average_convergence_divergence(
        prices,
        fast_period=3,
        slow_period=5,
        signal_period=2,
    )
    bands = bollinger_bands(prices, period=3)

    assert len(macd.line) == len(prices)
    assert len(macd.signal) == len(prices)
    assert len(macd.histogram) == len(prices)
    assert macd.line[3] is None
    assert macd.line[4] is not None
    assert bands.middle[:2] == (None, None)
    assert bands.lower[2] is not None
    assert bands.upper[2] is not None


def test_annualized_volatility_uses_sample_variance() -> None:
    assert annualized_volatility(["0", "0.2"], periods_per_year=1) == D(
        "0.1414213562373095048801688724"
    )


@pytest.mark.parametrize(
    "calculation",
    [
        lambda: simple_return("0", "1"),
        lambda: compounded_return(["-1.01"]),
        lambda: cagr("1", "2", "0"),
        lambda: maximum_drawdown([]),
        lambda: annualized_volatility(["0.1"], 252),
        lambda: simple_moving_average(["1"], 0),
        lambda: price_to_earnings("0", "1"),
    ],
)
def test_invalid_inputs_fail_visibly(calculation: Callable[[], object]) -> None:
    with pytest.raises(ValueError):
        calculation()


def test_float_and_non_finite_inputs_are_rejected() -> None:
    with pytest.raises(ValueError, match="Decimal, int, or decimal string"):
        simple_return(100.0, "110")
    with pytest.raises(ValueError, match="finite"):
        simple_return("NaN", "110")
