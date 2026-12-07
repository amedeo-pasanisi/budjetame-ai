"""Dashboard reporting rules (T10, T11, T12) and the Budget card (issue
#65). Called by the HTTP layer; never from tests.

The Dashboard shows Net Worth — the algebraic sum of every Wallet balance —
and the reference month's category pies and trends, toggled between Expenses
and Incomes on the frontend. All bucketing happens in Europe/Rome, the
app's single fixed timezone (CONTEXT.md). Opening Balance Transactions never
count toward the statistics; Transfers are neither Income nor Expense, so
they never appear either. The Budget card (issue #65) is
fully derived, never stored: the service sums the month's Recurring Income
and Recurring Cost Occurrences into a Monthly Spendable (the pure walker in
app.recurrence owns the math, the pure arithmetic in app.budget the
allowances) and the Discretionary Expenses into the spent figure.
"""

import calendar
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app import budget
from app.dates import Month, from_rome_day, rome_month_bounds, to_rome_month
from app.models import (
    Category,
    RecurringCost,
    RecurringIncome,
    RecurringLink,
    Transaction,
    TransactionType,
)
from app.recurrence import rome_today

from app.services.occurrences import timeline_for
from app.services.wallets import wallet_balances


def net_worth(session: Session, account_id: int) -> Decimal:
    """The algebraic sum of all Wallet balances (ADR-0001). Contact Wallets
    count — their balances are receivables/debts — and a frozen Wallet
    contributes its true Balance, €0 by ADR-0002."""
    return sum(wallet_balances(session, account_id).values(), Decimal("0.00"))


def month_income_expenses(
    session: Session, account_id: int, month: Month
) -> tuple[Decimal, Decimal]:
    """The Account's Income and Expense totals in the given Europe/Rome month.
    Opening Balance Transactions are excluded from the statistics (CONTEXT.md);
    Transfers are neither Income nor Expense so never appear. Returns
    `(income, expenses)` — both €0.00 when the month has none."""
    start, next_start = rome_month_bounds(month)
    rows = session.execute(
        select(Transaction.type, func.sum(Transaction.amount))
        .where(
            Transaction.account_id == account_id,
            Transaction.date >= start,
            Transaction.date < next_start,
            Transaction.type.in_(
                [TransactionType.INCOME.value, TransactionType.EXPENSE.value]
            ),
        )
        .group_by(Transaction.type)
    ).all()
    income = expenses = Decimal("0.00")
    for type_, total in rows:
        if type_ == TransactionType.INCOME.value:
            income = Decimal(total)
        else:
            expenses = Decimal(total)
    return income, expenses


def amounts_by_category(
    session: Session,
    account_id: int,
    month: Month,
    transaction_type: TransactionType,
) -> list[dict]:
    """One category pie (T11): one slice per Category for the given
    Europe/Rome month, largest first, of the month's Expenses (Expense) or
    Incomes (Income). Transactions whose Category was deleted group into an
    "Uncategorized" slice (category_id null — no stored color, the frontend
    renders a neutral one), so the slices always sum to the month's total for
    the pie's side (US26). Opening Balances and Transfers never appear — only
    the given type's Transactions are grouped."""
    start, next_start = rome_month_bounds(month)
    rows = session.execute(
        select(
            Transaction.category_id,
            func.sum(Transaction.amount),
            Category.name,
            Category.icon,
            Category.color,
        )
        .select_from(Transaction)
        .outerjoin(Category, Category.id == Transaction.category_id)
        .where(
            Transaction.account_id == account_id,
            Transaction.type == transaction_type.value,
            Transaction.date >= start,
            Transaction.date < next_start,
        )
        .group_by(Transaction.category_id, Category.name, Category.icon, Category.color)
        .order_by(
            func.sum(Transaction.amount).desc(), Transaction.category_id.nulls_last()
        )
    ).all()
    return [
        {
            "category_id": category_id,
            "name": name or "Uncategorized",
            "icon": icon,
            "color": color,
            "amount": Decimal(amount),
        }
        for category_id, amount, name, icon, color in rows
    ]


def month_trend(
    session: Session,
    account_id: int,
    from_month: Month,
    to_month: Month,
    transaction_type: TransactionType,
) -> list[dict]:
    """Monthly totals of the given Transaction type over the inclusive month
    range, oldest first, with a €0.00 bucket for every month in between so the
    chart is a true trend (US28, T12). Bucketing happens in Europe/Rome via
    `to_rome_month` — the app's single conversion boundary (CONTEXT.md); the
    other type, Opening Balances and Transfers never count."""
    start, _ = rome_month_bounds(from_month)
    _, end_exclusive = rome_month_bounds(to_month)
    rows = session.execute(
        select(Transaction.date, Transaction.amount).where(
            Transaction.account_id == account_id,
            Transaction.type == transaction_type.value,
            Transaction.date >= start,
            Transaction.date < end_exclusive,
        )
    ).all()
    totals: dict[Month, Decimal] = {}
    for transaction_date, amount in rows:
        bucket = to_rome_month(transaction_date)
        totals[bucket] = totals.get(bucket, Decimal("0.00")) + Decimal(amount)
    return [
        {"month": month.iso, "amount": totals.get(month, Decimal("0.00"))}
        for month in _month_range(from_month, to_month)
    ]


def _month_range(from_month: Month, to_month: Month) -> list[Month]:
    """Every Month from `from_month` to `to_month`, inclusive."""
    months: list[Month] = []
    month = from_month
    while month <= to_month:
        months.append(month)
        month = month.next()
    return months


def monthly_budget(session: Session, account_id: int, month: Month | None = None) -> dict:
    """The Budget card (issue #65): the requested Europe/Rome month's
    Budget frame — defaults to the current month when `month` is None.

    Everything derived, nothing stored (ADR-0001). Monthly Spendable sums
    the Recurring Income Occurrences due in the month minus the Recurring
    Cost Occurrences due in it, counted by due date whether paid or not — a
    late-paid Occurrence counts in its due month, not the payment month —
    with the 29–31 clamping, per the pure
    walker. `recurring_incomes_total` and `recurring_costs_total` are the
    component totals (their difference is `monthly_spendable`).

    Spendable Today is the allowance accrued from the 1st through today
    minus the Discretionary Expenses dated in that span: only Expense
    Transactions with no Recurring Cost link drain, and only once their
    date has arrived; one-off Incomes never fill, Transfers and Opening
    Balances never touch it. For the current month, "today" is the actual
    calendar day; for past or future months, "today" is the last day of
    the selected month, so `spendable_today` and
    `remaining_monthly_spendable` are computed against the full month's
    spending.

    Remaining Monthly Spendable is the same subtraction against the whole
    month's frame — Monthly Spendable minus the Discretionary Expenses
    dated 1st through today (or the month's last day) — sent raw and
    possibly negative, the part of the month still spendable once every
    future day's accrual is counted in (CONTEXT.md).
    """
    if month is None:
        month = Month.current()
    is_current = month == Month.current()
    today = rome_today() if is_current else date(
        month.year, month.month,
        calendar.monthrange(month.year, month.month)[1]
    )
    first_day = date(month.year, month.month, 1)
    last_day = date(month.year, month.month, calendar.monthrange(month.year, month.month)[1])
    income, costs = _occurrence_totals(session, account_id, first_day, last_day)
    monthly_spendable = income - costs
    spent = _discretionary_spent(session, account_id, first_day, today)
    return {
        "month": month.iso,
        "monthly_spendable": monthly_spendable,
        "recurring_incomes_total": income,
        "recurring_costs_total": costs,
        "daily_allowance": budget.daily_allowance(monthly_spendable, month),
        "spendable_today": budget.spendable_today(
            monthly_spendable, month, today, spent
        ),
        "remaining_monthly_spendable": monthly_spendable - spent,
    }


def savings_trend(
    session: Session, account_id: int, from_month: Month, to_month: Month
) -> list[dict]:
    """Monthly Savings over the inclusive month range, oldest first (issue
    #135): one signed bucket per month, each the month's Budget read as it
    stood on its last day — Monthly Spendable minus all of its
    Discretionary Expenses (CONTEXT.md). The figure *is* that month's
    Remaining Monthly Spendable, so every bucket comes from
    `monthly_budget` and inherits its rules with nothing restated here:
    the running month is the figure so far, and a month not yet started is
    its Monthly Spendable minus any Discretionary Expense already dated in
    it. Derived on every read, never stored (ADR-0001), so a past month
    moves when its definitions, skips, links or Transactions change."""
    return [
        {
            "month": month.iso,
            "amount": monthly_budget(session, account_id, month)[
                "remaining_monthly_spendable"
            ],
        }
        for month in _month_range(from_month, to_month)
    ]


def _occurrence_totals(
    session: Session, account_id: int, first_day: date, last_day: date
) -> tuple[Decimal, Decimal]:
    """The `(income, costs)` totals of the Occurrences due inside the
    month's window, summed per definition over the pure walker: every due
    date in `[first_day, last_day]` (both edges included), the amount once
    per due date, paid or not (issue #65)."""
    income_total = Decimal("0.00")
    cost_total = Decimal("0.00")
    for income in session.scalars(
        select(RecurringIncome).where(RecurringIncome.account_id == account_id)
    ).all():
        income_total += _due_amount(session, income, first_day, last_day)
    for cost in session.scalars(
        select(RecurringCost).where(RecurringCost.account_id == account_id)
    ).all():
        cost_total += _due_amount(session, cost, first_day, last_day)
    return income_total, cost_total


def _due_amount(
    session: Session,
    definition: RecurringCost | RecurringIncome,
    first_day: date,
    last_day: date,
) -> Decimal:
    """One definition's contribution to the Monthly Spendable: its amount
    per Occurrence due inside the window. The Occurrence Timeline owns
    which Occurrences exist and count: a Skipped one never does (ADR-0016)
    — the user does not have to pay it, so the Budget must not pretend the
    money leaves (or arrives) — and a frozen definition's sequence ends at
    its freeze date (ADR-0028), so the months before it keep their
    Occurrences while nothing counts from that day on. The Budget
    re-derives on every read, exactly like every other input (ADR-0001)."""
    timeline = timeline_for(session, definition)
    return definition.amount * Decimal(len(timeline.due_in(first_day, last_day)))


def _discretionary_spent(
    session: Session, account_id: int, first_day: date, today: date
) -> Decimal:
    """The Discretionary Expenses dated from the 1st through today: Expense
    Transactions with no Recurring Cost link (CONTEXT.md) — the only thing
    that drains Spendable Today, and only once its date has arrived (an
    Expense dated later in the month doesn't drain until then)."""
    end_exclusive = from_rome_day((today + timedelta(days=1)).isoformat())
    total = session.scalar(
        select(func.sum(Transaction.amount)).where(
            Transaction.account_id == account_id,
            Transaction.type == TransactionType.EXPENSE.value,
            ~exists().where(
                RecurringLink.transaction_id == Transaction.id,
                RecurringLink.recurring_cost_id.is_not(None),
            ),
            Transaction.date >= from_rome_day(first_day.isoformat()),
            Transaction.date < end_exclusive,
        )
    )
    return total if total is not None else Decimal("0.00")
