from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext

type DecimalInput = Decimal | int | str
CALCULATION_VERSION = "1.0.0"
ZERO = Decimal(0)
ONE = Decimal(1)


def _decimal(value: DecimalInput, *, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError(f"{name} must be supplied as Decimal, int, or decimal string")
    try:
        result = Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite decimal value") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be a finite decimal value")
    return result


def _period(period: int) -> int:
    if isinstance(period, bool) or not isinstance(period, int) or period <= 0:
        raise ValueError("period must be a positive integer")
    return period


def _prices(values: Iterable[DecimalInput]) -> tuple[Decimal, ...]:
    result = tuple(_decimal(value, name="price") for value in values)
    if any(value <= ZERO for value in result):
        raise ValueError("prices must be greater than zero")
    return result


def simple_return(start_value: DecimalInput, end_value: DecimalInput) -> Decimal:
    start = _decimal(start_value, name="start_value")
    end = _decimal(end_value, name="end_value")
    if start <= ZERO:
        raise ValueError("start_value must be greater than zero")
    if end < ZERO:
        raise ValueError("end_value must not be negative")
    return (end - start) / start


def compounded_return(returns: Iterable[DecimalInput]) -> Decimal:
    growth = ONE
    for value in returns:
        item = _decimal(value, name="return")
        if item < -ONE:
            raise ValueError("a simple return cannot be less than -100%")
        growth *= ONE + item
    return growth - ONE


def cagr(
    start_value: DecimalInput,
    end_value: DecimalInput,
    years: DecimalInput,
) -> Decimal:
    start = _decimal(start_value, name="start_value")
    end = _decimal(end_value, name="end_value")
    duration = _decimal(years, name="years")
    if start <= ZERO or end <= ZERO:
        raise ValueError("start_value and end_value must be greater than zero")
    if duration <= ZERO:
        raise ValueError("years must be greater than zero")
    with localcontext() as context:
        context.prec = 28
        return (end / start) ** (ONE / duration) - ONE


def maximum_drawdown(prices: Iterable[DecimalInput]) -> Decimal:
    series = _prices(prices)
    if not series:
        raise ValueError("prices must contain at least one observation")
    peak = series[0]
    drawdown = ZERO
    for price in series:
        peak = max(peak, price)
        drawdown = max(drawdown, (peak - price) / peak)
    return drawdown


def annualized_volatility(
    returns: Iterable[DecimalInput],
    periods_per_year: int,
) -> Decimal:
    observations = tuple(_decimal(value, name="return") for value in returns)
    periods = _period(periods_per_year)
    if len(observations) < 2:
        raise ValueError("at least two returns are required for sample volatility")
    if any(value < -ONE for value in observations):
        raise ValueError("a simple return cannot be less than -100%")
    mean = sum(observations, ZERO) / len(observations)
    squared_deviations = sum(
        ((value - mean) ** 2 for value in observations),
        ZERO,
    )
    sample_variance = squared_deviations / (len(observations) - 1)
    with localcontext() as context:
        context.prec = 28
        return (sample_variance * Decimal(periods)).sqrt()


def simple_moving_average(
    prices: Iterable[DecimalInput],
    period: int,
) -> tuple[Decimal | None, ...]:
    series = _prices(prices)
    window = _period(period)
    result: list[Decimal | None] = [None] * len(series)
    for index in range(window - 1, len(series)):
        values = series[index - window + 1 : index + 1]
        result[index] = sum(values, ZERO) / window
    return tuple(result)


def exponential_moving_average(
    prices: Iterable[DecimalInput],
    period: int,
) -> tuple[Decimal | None, ...]:
    series = _prices(prices)
    window = _period(period)
    result: list[Decimal | None] = [None] * len(series)
    if len(series) < window:
        return tuple(result)
    previous = sum(series[:window], ZERO) / window
    result[window - 1] = previous
    smoothing = Decimal(2) / (window + 1)
    for index in range(window, len(series)):
        previous = (series[index] - previous) * smoothing + previous
        result[index] = previous
    return tuple(result)


def relative_strength_index(
    prices: Iterable[DecimalInput],
    period: int = 14,
) -> tuple[Decimal | None, ...]:
    series = _prices(prices)
    window = _period(period)
    result: list[Decimal | None] = [None] * len(series)
    if len(series) <= window:
        return tuple(result)

    changes = tuple(series[index] - series[index - 1] for index in range(1, len(series)))
    gains = tuple(max(change, ZERO) for change in changes)
    losses = tuple(max(-change, ZERO) for change in changes)
    average_gain = sum(gains[:window], ZERO) / window
    average_loss = sum(losses[:window], ZERO) / window

    def rsi_value(gain: Decimal, loss: Decimal) -> Decimal:
        if loss == ZERO:
            return Decimal(50) if gain == ZERO else Decimal(100)
        if gain == ZERO:
            return ZERO
        return Decimal(100) - Decimal(100) / (ONE + gain / loss)

    result[window] = rsi_value(average_gain, average_loss)
    for index in range(window + 1, len(series)):
        change_index = index - 1
        average_gain = (
            average_gain * (window - 1) + gains[change_index]
        ) / window
        average_loss = (
            average_loss * (window - 1) + losses[change_index]
        ) / window
        result[index] = rsi_value(average_gain, average_loss)
    return tuple(result)


@dataclass(frozen=True)
class MACDSeries:
    line: tuple[Decimal | None, ...]
    signal: tuple[Decimal | None, ...]
    histogram: tuple[Decimal | None, ...]


def moving_average_convergence_divergence(
    prices: Iterable[DecimalInput],
    fast_period: int = 12,
    slow_period: int = 26,
    signal_period: int = 9,
) -> MACDSeries:
    series = _prices(prices)
    fast = _period(fast_period)
    slow = _period(slow_period)
    signal_window = _period(signal_period)
    if fast >= slow:
        raise ValueError("fast_period must be less than slow_period")

    fast_ema = exponential_moving_average(series, fast)
    slow_ema = exponential_moving_average(series, slow)
    line: list[Decimal | None] = [None] * len(series)
    first_index = slow - 1
    for index in range(first_index, len(series)):
        fast_value = fast_ema[index]
        slow_value = slow_ema[index]
        if fast_value is not None and slow_value is not None:
            line[index] = fast_value - slow_value

    signal: list[Decimal | None] = [None] * len(series)
    valid_line = tuple(value for value in line[first_index:] if value is not None)
    signal_ema = exponential_moving_average(valid_line, signal_window)
    for offset, value in enumerate(signal_ema):
        signal[first_index + offset] = value

    histogram = tuple(
        line_value - signal_value
        if line_value is not None and signal_value is not None
        else None
        for line_value, signal_value in zip(line, signal, strict=True)
    )
    return MACDSeries(tuple(line), tuple(signal), histogram)


@dataclass(frozen=True)
class BollingerBandSeries:
    lower: tuple[Decimal | None, ...]
    middle: tuple[Decimal | None, ...]
    upper: tuple[Decimal | None, ...]


def bollinger_bands(
    prices: Iterable[DecimalInput],
    period: int = 20,
    standard_deviations: DecimalInput = 2,
) -> BollingerBandSeries:
    series = _prices(prices)
    window = _period(period)
    deviations = _decimal(standard_deviations, name="standard_deviations")
    if deviations <= ZERO:
        raise ValueError("standard_deviations must be greater than zero")

    lower: list[Decimal | None] = [None] * len(series)
    middle: list[Decimal | None] = [None] * len(series)
    upper: list[Decimal | None] = [None] * len(series)
    for index in range(window - 1, len(series)):
        values = series[index - window + 1 : index + 1]
        average = sum(values, ZERO) / window
        variance = sum(((value - average) ** 2 for value in values), ZERO) / window
        standard_deviation = variance.sqrt()
        middle[index] = average
        lower[index] = average - deviations * standard_deviation
        upper[index] = average + deviations * standard_deviation
    return BollingerBandSeries(tuple(lower), tuple(middle), tuple(upper))


def earnings_per_share(
    net_income: DecimalInput,
    weighted_average_shares: DecimalInput,
) -> Decimal:
    income = _decimal(net_income, name="net_income")
    shares = _decimal(weighted_average_shares, name="weighted_average_shares")
    if shares <= ZERO:
        raise ValueError("weighted_average_shares must be greater than zero")
    return income / shares


def price_to_earnings(
    price: DecimalInput,
    earnings_per_share_value: DecimalInput,
) -> Decimal | None:
    share_price = _decimal(price, name="price")
    eps = _decimal(earnings_per_share_value, name="earnings_per_share")
    if share_price <= ZERO:
        raise ValueError("price must be greater than zero")
    return share_price / eps if eps > ZERO else None


def price_to_book(price: DecimalInput, book_value_per_share: DecimalInput) -> Decimal | None:
    share_price = _decimal(price, name="price")
    book_value = _decimal(book_value_per_share, name="book_value_per_share")
    if share_price <= ZERO:
        raise ValueError("price must be greater than zero")
    return share_price / book_value if book_value > ZERO else None


def return_on_equity(net_income: DecimalInput, average_equity: DecimalInput) -> Decimal | None:
    income = _decimal(net_income, name="net_income")
    equity = _decimal(average_equity, name="average_equity")
    return income / equity if equity > ZERO else None


def return_on_assets(net_income: DecimalInput, average_assets: DecimalInput) -> Decimal | None:
    income = _decimal(net_income, name="net_income")
    assets = _decimal(average_assets, name="average_assets")
    return income / assets if assets > ZERO else None


def debt_to_equity(total_debt: DecimalInput, total_equity: DecimalInput) -> Decimal | None:
    debt = _decimal(total_debt, name="total_debt")
    equity = _decimal(total_equity, name="total_equity")
    if debt < ZERO:
        raise ValueError("total_debt must not be negative")
    return debt / equity if equity > ZERO else None


def current_ratio(
    current_assets: DecimalInput,
    current_liabilities: DecimalInput,
) -> Decimal | None:
    assets = _decimal(current_assets, name="current_assets")
    liabilities = _decimal(current_liabilities, name="current_liabilities")
    if assets < ZERO:
        raise ValueError("current_assets must not be negative")
    return assets / liabilities if liabilities > ZERO else None
