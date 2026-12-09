from dataclasses import dataclass

MONITOR_INTERVAL_SECONDS = 20 * 60
SUMMARY_HOUR = 8
MAX_CRITICAL_ALERTS_PER_CATEGORY_PER_DAY = 3
PATIENT_COUNT_DECLINE_THRESHOLD = 0.15
STAFF_ABSENCE_THRESHOLD = 0.20
REVENUE_DROP_THRESHOLD = 0.20
LARGE_EXPENSE_THRESHOLD_INR = 50_000
EXPENSE_SPIKE_MULTIPLIER = 3.0


@dataclass(frozen=True)
class HealthAnomaly:
    category: str
    title: str
    message: str
    severity: str
    metric: str
    change_percent: float | None
    recommended_action: str


def detect_anomalies(
    *,
    patient_count: int,
    previous_week_patient_count: int,
    absent_staff: int,
    active_staff: int,
    revenue: float,
    seven_day_average: float,
    expenses: list[float],
    normal_daily_expense: float,
    max_shift_absence_percent: float | None = None,
) -> list[HealthAnomaly]:
    anomalies: list[HealthAnomaly] = []
    if previous_week_patient_count > 0:
        decline = (
            previous_week_patient_count - patient_count
        ) / previous_week_patient_count
        if decline > PATIENT_COUNT_DECLINE_THRESHOLD:
            anomalies.append(
                HealthAnomaly(
                    "patient_count",
                    "Patient footfall decline",
                    f"Patient footfall is down {decline:.0%} compared to the same day last week.",
                    "critical",
                    "patient_count",
                    -decline * 100,
                    "Check booking and website availability, then consider a local "
                    "outreach campaign.",
                )
            )
    absent_percent = (
        max_shift_absence_percent
        if max_shift_absence_percent is not None
        else absent_staff / active_staff * 100
        if active_staff > 0
        else 0
    )
    if absent_percent > STAFF_ABSENCE_THRESHOLD * 100:
        anomalies.append(
            HealthAnomaly(
                "staff_absence",
                "High staff absence",
                f"Staff absence is {absent_percent:.0f}% for an active shift.",
                "warning",
                "staff_absence",
                absent_percent,
                "Confirm shift coverage and contact absent staff to avoid service disruption.",
            )
        )
    if seven_day_average > 0:
        revenue_drop = (seven_day_average - revenue) / seven_day_average
        if revenue_drop > REVENUE_DROP_THRESHOLD:
            anomalies.append(
                HealthAnomaly(
                    "revenue_drop",
                    "Daily collections decline",
                    f"Daily collections are down {revenue_drop:.0%} against the 7-day average.",
                    "critical",
                    "revenue",
                    -revenue_drop * 100,
                    "Review outlet collections and payment-system availability today.",
                )
            )
    for amount in expenses:
        multiple_of_average = (
            amount / normal_daily_expense if normal_daily_expense > 0 else None
        )
        if amount > LARGE_EXPENSE_THRESHOLD_INR or (
            multiple_of_average is not None
            and multiple_of_average > EXPENSE_SPIKE_MULTIPLIER
        ):
            change_percent = (
                (multiple_of_average - 1) * 100
                if multiple_of_average is not None
                else None
            )
            reason = (
                f"{multiple_of_average:.1f}x the normal daily average"
                if multiple_of_average is not None
                else "above the ₹50,000 review threshold"
            )
            anomalies.append(
                HealthAnomaly(
                    "expense_spike",
                    "Unusual expense transaction",
                    f"A ₹{amount:,.0f} expense is {reason}.",
                    "critical",
                    "expense",
                    change_percent,
                    "Review the transaction details and confirm it is authorized.",
                )
            )
            break
    return anomalies
