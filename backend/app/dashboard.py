from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import get_current_account
from app.dates import Month
from app.deps import get_session
from app.models import Account, TransactionType
from app.schemas import (
    BudgetView,
    CategoryExpense,
    DashboardSummary,
    MonthBucket,
    Trend,
)
from app.services import dashboard as dashboard_service

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _month_or_422(month: str) -> Month:
    """A `YYYY-MM` reference month, or 422 (US27)."""
    try:
        return Month.parse(month)
    except ValueError:
        raise HTTPException(status_code=422, detail="month must be YYYY-MM") from None


@router.get("/summary", response_model=DashboardSummary)
def dashboard_summary(
    month: str | None = None,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> DashboardSummary:
    """The Dashboard overview: Net Worth plus the reference month's Income and
    Expense totals and its category pies — expenses and incomes, both (T11);
    the frontend toggles between them. The month defaults to the current one,
    bucketed in Europe/Rome, the app's single fixed timezone; `?month=YYYY-MM`
    selects another one and the whole summary reflects it (US27, T11). Opening
    Balance Transactions are excluded from the statistics (CONTEXT.md)."""
    ref_month = _month_or_422(month) if month is not None else Month.current()
    income, expenses = dashboard_service.month_income_expenses(
        session, account.id, ref_month
    )
    expense_slices = dashboard_service.amounts_by_category(
        session, account.id, ref_month, TransactionType.EXPENSE
    )
    income_slices = dashboard_service.amounts_by_category(
        session, account.id, ref_month, TransactionType.INCOME
    )
    return DashboardSummary(
        net_worth=dashboard_service.net_worth(session, account.id),
        month=ref_month.iso,
        income=income,
        expenses=expenses,
        expenses_by_category=[CategoryExpense(**slice_) for slice_ in expense_slices],
        incomes_by_category=[CategoryExpense(**slice_) for slice_ in income_slices],
    )


@router.get("/expense-trend", response_model=Trend)
def expense_trend(
    from_month: str,
    to_month: str,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> Trend:
    """Monthly Expense totals over the inclusive month range (US28, T12): one
    bucket per month, zero-filled for months with no expenses, bucketed
    server-side in Europe/Rome. `from_month` must not be after `to_month`; a
    malformed month is 422."""
    return _trend(
        session, account, TransactionType.EXPENSE, from_month, to_month
    )


@router.get("/income-trend", response_model=Trend)
def income_trend(
    from_month: str,
    to_month: str,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> Trend:
    """Monthly Income totals over the inclusive month range — the mirror of
    the expense trend, same shape and rules, so the frontend's trend toggle
    reuses one chart."""
    return _trend(
        session, account, TransactionType.INCOME, from_month, to_month
    )


@router.get("/savings-trend", response_model=Trend)
def savings_trend(
    from_month: str,
    to_month: str,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> Trend:
    """Monthly Savings over the inclusive month range (issue #135): the
    third trend, same shape and range rules as the other two, but each
    bucket is signed — the month's Monthly Spendable minus its
    Discretionary Expenses, negative when the month exceeded its Budget.
    Unlike them the range may run into the future: a month not yet started
    answers with the Budget it will have."""
    start_month, end_month = _range_or_422(from_month, to_month)
    buckets = dashboard_service.savings_trend(
        session, account.id, start_month, end_month
    )
    return Trend(
        from_month=start_month.iso,
        to_month=end_month.iso,
        months=[MonthBucket(**bucket) for bucket in buckets],
    )


def _range_or_422(from_month: str, to_month: str) -> tuple[Month, Month]:
    """An inclusive `YYYY-MM` month range, or 422: a malformed month, or a
    `from_month` after `to_month`."""
    start_month = _month_or_422(from_month)
    end_month = _month_or_422(to_month)
    if start_month > end_month:
        raise HTTPException(status_code=422, detail="from_month must not be after to_month")
    return start_month, end_month


def _trend(
    session: Session,
    account: Account,
    transaction_type: TransactionType,
    from_month: str,
    to_month: str,
) -> Trend:
    """The Expense and Income trend endpoints' shared body: validate the
    range, bucket the given Transaction type's totals server-side in
    Europe/Rome."""
    start_month, end_month = _range_or_422(from_month, to_month)
    buckets = dashboard_service.month_trend(
        session, account.id, start_month, end_month, transaction_type
    )
    return Trend(
        from_month=start_month.iso,
        to_month=end_month.iso,
        months=[MonthBucket(**bucket) for bucket in buckets],
    )


@router.get("/budget", response_model=BudgetView)
def dashboard_budget(
    month: str | None = None,
    account: Account = Depends(get_current_account),
    session: Session = Depends(get_session),
) -> BudgetView:
    """The Budget card (issue #65): the requested Europe/Rome month's
    Monthly Spendable, recurring component totals, Daily Allowance,
    Spendable Today, and Remaining Monthly Spendable (issue #100) —
    defaults to the current month when `?month=YYYY-MM` is absent
    (backward-compatible). When a non-current month is selected, "today"
    in the accrual and spending computation is the last day of that month,
    so `spendable_today` and `remaining_monthly_spendable` reflect the
    full month's final state. Everything is derived, nothing
    stored (ADR-0001). `spendable_today` and
    `remaining_monthly_spendable` are sent raw and possibly negative —
    rendering is the frontend's job."""
    ref_month = _month_or_422(month) if month is not None else Month.current()
    return BudgetView(**dashboard_service.monthly_budget(session, account.id, ref_month))
