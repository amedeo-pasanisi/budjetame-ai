/** Dashboard cards: the Budget card (issues #66, #100) — the big Spendable
 * Today, the "Y this month (X per day)" frame line, the "X left this month"
 * line, the 0 + "X over today's budget" note when the bucket is negative
 * (the month's own over-note replaces it when the whole frame is blown), the
 * hide-when-no-Recurring-definitions rule — plus the
 * category pie and the trend, each toggling between Expenses and Incomes.
 * Loading and error states never look like an empty card. The API client is
 * mocked; the cards only render what the endpoints return — no computation
 * on the client. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'

import { DashboardScreen } from './DashboardScreen'
import { todayInRome } from './transactions'
import type { BudgetView, CategoryExpense, RecurringCost, RecurringIncome } from './api'

vi.mock('./api', async () => {
  const { formatEuros, formatSignedEuros, formatMonth, formatShortMonth } = await import('./api/format')
  class ApiError extends Error {
    status: number

    constructor(message: string, status: number) {
      super(message)
      this.status = status
    }
  }
  return {
    TOKEN_KEY: 'budjetame.token',
    ApiError,
    apiErrorMessage: (error: unknown, conflict: string, fallback: string) =>
      error instanceof ApiError
        ? error.status === 409
          ? conflict
          : fallback
        : fallback,
    formatEuros,
    formatSignedEuros,
    formatMonth,
    formatShortMonth,
    fetchDashboardSummary: vi.fn(),
    fetchTrend: vi.fn(),
    fetchBudget: vi.fn(),
    fetchRecurringCosts: vi.fn(),
    fetchRecurringIncomes: vi.fn(),
  }
})

import {
  fetchBudget,
  fetchDashboardSummary,
  fetchRecurringCosts,
  fetchRecurringIncomes,
  fetchTrend,
} from './api'

const fetchDashboardSummaryMock = vi.mocked(fetchDashboardSummary)
const fetchTrendMock = vi.mocked(fetchTrend)
const fetchBudgetMock = vi.mocked(fetchBudget)
const fetchRecurringCostsMock = vi.mocked(fetchRecurringCosts)
const fetchRecurringIncomesMock = vi.mocked(fetchRecurringIncomes)

/** The card always shows the current Europe/Rome month (issue #66). */
const currentMonth = todayInRome().slice(0, 7)

/** A positive Budget: 500 € monthly spendable (2,100 € income − 850 €
 * costs), 16,60 € per day, 49,80 € in the bucket — the card renders
 * these values back as-is. */
const budget: BudgetView = {
  month: currentMonth,
  monthly_spendable: '500.00',
  recurring_incomes_total: '2100.00',
  recurring_costs_total: '850.00',
  daily_allowance: '16.60',
  spendable_today: '49.80',
  remaining_monthly_spendable: '333.40',
}

const createdAt = '2026-08-20T10:00:00Z'

const cost: RecurringCost = {
  id: 1,
  name: 'Rent',
  amount: '850.00',
  interval_value: 1,
  interval_unit: 'months',
  start_date: '2026-09-01',
  next_due_date: '2026-09-01',
  next_unpaid_occurrence_date: '2026-09-01',
  backlog_count: 0,
  freeze_date: null,
  frozen: false,
  created_at: createdAt,
}

const income: RecurringIncome = {
  id: 1,
  name: 'Salary',
  amount: '2100.00',
  interval_value: 1,
  interval_unit: 'months',
  start_date: '2026-09-01',
  next_due_date: '2026-09-27',
  next_unpaid_occurrence_date: '2026-09-27',
  backlog_count: 0,
  freeze_date: null,
  frozen: false,
  created_at: createdAt,
}

/** The two pies: one slice each, distinct enough that no assertion can
 * collide with the Budget card's euros. */
const expenseSlice: CategoryExpense = {
  category_id: 1,
  name: 'Food',
  icon: '🍕',
  color: '#ef4444',
  amount: '100.00',
}

const incomeSlice: CategoryExpense = {
  category_id: 2,
  name: 'Salary',
  icon: '💰',
  color: '#10b981',
  amount: '200.00',
}

/** The trend card's default range: five months before the current one. */
function monthsAgo(count: number): string {
  const [year, month] = currentMonth.split('-').map(Number)
  const total = year * 12 + (month - 1) - count
  return `${String(Math.floor(total / 12)).padStart(4, '0')}-${String((total % 12) + 1).padStart(2, '0')}`
}

const trendFromMonth = monthsAgo(5)

beforeEach(() => {
  // The summary and trend echo the requested months so the dashboard's
  // loaded-state guards pass; the numbers are distinct so no assertion
  // collides with the Budget card's euros.
  fetchDashboardSummaryMock.mockImplementation(async (_token, month) => ({
    month: month ?? '',
    net_worth: '1000.00',
    income: '3000.00',
    expenses: '1500.00',
    expenses_by_category: [expenseSlice],
    incomes_by_category: [incomeSlice],
  }))
  fetchTrendMock.mockImplementation(async (_token, _kind, fromMonth, toMonth) => ({
    from_month: fromMonth,
    to_month: toMonth,
    months: [],
  }))
  fetchBudgetMock.mockResolvedValue(budget)
  // An account with definitions by default: the card only hides when both
  // lists are proven empty.
  fetchRecurringCostsMock.mockResolvedValue([cost])
  fetchRecurringIncomesMock.mockResolvedValue([income])
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('Dashboard Budget card', () => {
  it('renders the big Spendable Today and the frame line with recurring breakdown from the endpoint', async () => {
    renderWithIntl(<DashboardScreen />)

    expect(await screen.findByText('€49.80')).toBeInTheDocument()
    expect(
      screen.getByText('€500.00 this month (€2,100.00 income − €850.00 costs)'),
    ).toBeInTheDocument()
    expect(screen.getByText('€16.60 per day')).toBeInTheDocument()
    expect(fetchBudgetMock).toHaveBeenCalledWith('', currentMonth)
  })

  it('renders the Remaining Monthly Spendable line from the endpoint', async () => {
    renderWithIntl(<DashboardScreen />)

    expect(await screen.findByText('€333.40 left this month')).toBeInTheDocument()
  })

  it('shows 0 and an "over today\'s budget" note when the bucket is negative', async () => {
    fetchBudgetMock.mockResolvedValue({ ...budget, spendable_today: '-12.34' })
    renderWithIntl(<DashboardScreen />)

    expect(await screen.findByText('€0.00')).toBeInTheDocument()
    expect(screen.getByText("€12.34 over today's budget")).toBeInTheDocument()
  })

  it("shows the month's overage instead of the bucket note when the month is negative", async () => {
    fetchBudgetMock.mockResolvedValue({
      ...budget,
      spendable_today: '-433.40',
      remaining_monthly_spendable: '-100.00',
    })
    renderWithIntl(<DashboardScreen />)

    expect(
      await screen.findByText("€100.00 over this month's budget"),
    ).toBeInTheDocument()
    // The bucket's own over-note is transient — future accruals repay part
    // of it — so when the whole month is blown the month's bottom line
    // replaces it, never both. The big number still floors at 0.
    expect(screen.getByText('€0.00')).toBeInTheDocument()
    expect(screen.queryByText("€433.40 over today's budget")).not.toBeInTheDocument()
    expect(screen.queryByText(/left this month/)).not.toBeInTheDocument()
  })

  it('keeps the bucket note when only the bucket is negative', async () => {
    fetchBudgetMock.mockResolvedValue({
      ...budget,
      spendable_today: '-33.40',
      remaining_monthly_spendable: '300.00',
    })
    renderWithIntl(<DashboardScreen />)

    expect(await screen.findByText("€33.40 over today's budget")).toBeInTheDocument()
    expect(screen.getByText('€300.00 left this month')).toBeInTheDocument()
  })

  it('is hidden when the account has no Recurring definitions at all', async () => {
    fetchRecurringCostsMock.mockResolvedValue([])
    fetchRecurringIncomesMock.mockResolvedValue([])
    renderWithIntl(<DashboardScreen />)

    await screen.findByText('Net Worth')
    // The card must not render — not even an all-zero shell.
    await waitFor(() => {
      expect(screen.queryByText('Spendable Today')).not.toBeInTheDocument()
    })
    expect(screen.queryByText(/per day/)).not.toBeInTheDocument()
  })

  it('stays visible when only one side has definitions', async () => {
    fetchRecurringCostsMock.mockResolvedValue([])
    fetchRecurringIncomesMock.mockResolvedValue([income])
    renderWithIntl(<DashboardScreen />)

    expect(await screen.findByText('€49.80')).toBeInTheDocument()
  })

  it('shows an error state on a failed load — never an empty Budget', async () => {
    fetchBudgetMock.mockRejectedValue(new Error('network down'))
    renderWithIntl(<DashboardScreen />)

    expect(await screen.findByText('Could not load the budget.')).toHaveAttribute('role', 'alert')
    expect(screen.queryByText(/per day/)).not.toBeInTheDocument()
    expect(screen.queryByText('€0.00')).not.toBeInTheDocument()
  })

  it('stays visible when the definitions check itself fails', async () => {
    fetchRecurringCostsMock.mockRejectedValue(new Error('network down'))
    fetchRecurringIncomesMock.mockRejectedValue(new Error('network down'))
    renderWithIntl(<DashboardScreen />)

    // A failed load must never look like an empty Budget: the card renders
    // the data it has instead of hiding.
    expect(await screen.findByText('€49.80')).toBeInTheDocument()
  })

  it('shows a loading state while the budget is in flight', async () => {
    let resolveBudget: (value: BudgetView) => void = () => {}
    fetchBudgetMock.mockReturnValue(
      new Promise((resolve) => {
        resolveBudget = resolve
      }),
    )
    renderWithIntl(<DashboardScreen />)

    await screen.findByText('Net Worth')
    expect(screen.getByText('Loading…')).toBeInTheDocument()

    resolveBudget(budget)
    expect(await screen.findByText('€49.80')).toBeInTheDocument()
  })

  it('ignores the pie-month selector — the budget card has its own month selector', async () => {
    renderWithIntl(<DashboardScreen />)
    await screen.findByText('€49.80')

    const pieMonthInput = document.getElementById('pie-month') as HTMLInputElement
    fireEvent.change(pieMonthInput, { target: { value: '2020-01' } })

    // The budget card keeps its data and is not asked again just because
    // the pie month changed — only its own selector refetches it.
    expect(screen.getByText('€49.80')).toBeInTheDocument()
    expect(
      screen.getByText('€500.00 this month (€2,100.00 income − €850.00 costs)'),
    ).toBeInTheDocument()
    expect(screen.getByText('€16.60 per day')).toBeInTheDocument()
    expect(fetchBudgetMock).toHaveBeenCalledTimes(1)
  })
})

describe('Dashboard category pie', () => {
  it('shows the expense pie by default and its center label', async () => {
    renderWithIntl(<DashboardScreen />)

    expect(await screen.findByText(/Expenses by Category/)).toBeInTheDocument()
    expect(screen.getByText('🍕 Food')).toBeInTheDocument()
    expect(screen.getByText('€100.00 · 100%')).toBeInTheDocument()
    expect(screen.getByLabelText('Expenses by category')).toBeInTheDocument()
    // The pie's center is the expense total, not the income total.
    expect(screen.getByText('€1,500.00')).toBeInTheDocument()
    expect(fetchDashboardSummaryMock).toHaveBeenCalledWith('', currentMonth)
  })

  it('toggles to the income pie without refetching the summary', async () => {
    renderWithIntl(<DashboardScreen />)
    await screen.findByText(/Expenses by Category/)

    fireEvent.click(within(screen.getByRole('group', { name: 'Pie side' })).getByRole('button', { name: 'Incomes' }))

    expect(await screen.findByText(/Incomes by Category/)).toBeInTheDocument()
    expect(screen.getByText('💰 Salary')).toBeInTheDocument()
    expect(screen.getByText('€200.00 · 100%')).toBeInTheDocument()
    expect(screen.getByLabelText('Incomes by category')).toBeInTheDocument()
    expect(screen.getByText('€3,000.00')).toBeInTheDocument()
    expect(screen.queryByText('🍕 Food')).not.toBeInTheDocument()
    // Both pies ride on the same summary — one fetch.
    expect(fetchDashboardSummaryMock).toHaveBeenCalledTimes(1)
  })

  it('has its own month selector inside the card and refetches the summary for the chosen month', async () => {
    renderWithIntl(<DashboardScreen />)
    await screen.findByText(/Expenses by Category/)
    expect(fetchDashboardSummaryMock).toHaveBeenCalledWith('', currentMonth)

    const monthInput = document.getElementById('pie-month') as HTMLInputElement
    fireEvent.change(monthInput, { target: { value: '2020-01' } })

    // The summary is asked again for the new month; the pie waits for it
    // instead of showing the old month under the new title (US27).
    expect(fetchDashboardSummaryMock).toHaveBeenCalledWith('', '2020-01')
    expect(await screen.findByText(/Expenses by Category/)).toBeInTheDocument()
    // Net Worth never depends on the month — balances are current — so it
    // keeps rendering while the pie reloads.
    expect(screen.getByText('€1,000.00')).toBeInTheDocument()
  })

  it('shows the empty state per side', async () => {
    fetchDashboardSummaryMock.mockImplementation(async (_token, month) => ({
      month: month ?? '',
      net_worth: '1000.00',
      income: '3000.00',
      expenses: '1500.00',
      expenses_by_category: [expenseSlice],
      incomes_by_category: [],
    }))
    renderWithIntl(<DashboardScreen />)
    await screen.findByText(/Expenses by Category/)

    fireEvent.click(within(screen.getByRole('group', { name: 'Pie side' })).getByRole('button', { name: 'Incomes' }))

    expect(await screen.findByText(/No incomes recorded in/)).toBeInTheDocument()
  })
})

describe('Dashboard trend', () => {
  it("fetches the expense trend; tapping a bar floats its amount chip above it", async () => {
    fetchTrendMock.mockImplementation(async (_token, _kind, fromMonth, toMonth) => ({
      from_month: fromMonth,
      to_month: toMonth,
      months: [{ month: '2026-03', amount: '42.00' }],
    }))
    renderWithIntl(<DashboardScreen />)

    expect(await screen.findByText(/Expenses Trend ·/)).toBeInTheDocument()
    expect(fetchTrendMock).toHaveBeenCalledWith('', 'expense', trendFromMonth, currentMonth)

    // The bars carry no always-on labels (they crowded the chart): the
    // exact amount is read by tapping the column — the value chip shows
    // the amount alone, never the old "Month · €amount" readout line.
    fireEvent.click(screen.getByRole('button', { name: /€42.00/ }))
    expect(await screen.findByText('€42.00')).toBeInTheDocument()
    expect(screen.queryByText('March 2026 · €42.00')).not.toBeInTheDocument()
  })

  it('the chart is a named group whose bars are reachable as buttons — not an image, which hides its children (WCAG 4.1.2)', async () => {
    fetchTrendMock.mockImplementation(async (_token, _kind, fromMonth, toMonth) => ({
      from_month: fromMonth,
      to_month: toMonth,
      months: [{ month: '2026-03', amount: '42.00' }],
    }))
    renderWithIntl(<DashboardScreen />)
    await screen.findByText(/Expenses Trend ·/)

    const chart = await screen.findByRole('group', { name: /^Monthly .* trend$/ })
    expect(within(chart).getByRole('button', { name: /€42.00/ })).toBeInTheDocument()
    expect(screen.queryByRole('img', { name: /^Monthly .* trend$/ })).not.toBeInTheDocument()
  })

  it('toggles to the income trend and refetches with the new kind', async () => {
    fetchTrendMock.mockImplementation(async (_token, kind, fromMonth, toMonth) => ({
      from_month: fromMonth,
      to_month: toMonth,
      months: [{ month: '2026-03', amount: kind === 'income' ? '77.00' : '42.00' }],
    }))
    renderWithIntl(<DashboardScreen />)
    await screen.findByText(/Expenses Trend ·/)
    expect(fetchTrendMock).toHaveBeenCalledWith('', 'expense', trendFromMonth, currentMonth)

    fireEvent.click(within(screen.getByRole('group', { name: 'Trend side' })).getByRole('button', { name: 'Incomes' }))

    expect(await screen.findByText(/Incomes Trend ·/)).toBeInTheDocument()
    expect(fetchTrendMock).toHaveBeenCalledWith('', 'income', trendFromMonth, currentMonth)
    // The income bar's total is read on tap, like the expense side's.
    fireEvent.click(screen.getByRole('button', { name: /€77.00/ }))
    expect(await screen.findByText('€77.00')).toBeInTheDocument()
  })

  it('tapping the same column again hides the chip', async () => {
    fetchTrendMock.mockImplementation(async (_token, _kind, fromMonth, toMonth) => ({
      from_month: fromMonth,
      to_month: toMonth,
      months: [{ month: '2026-03', amount: '42.00' }],
    }))
    renderWithIntl(<DashboardScreen />)
    await screen.findByText(/Expenses Trend ·/)

    const bar = screen.getByRole('button', { name: /€42.00/ })
    fireEvent.click(bar)
    expect(await screen.findByText('€42.00')).toBeInTheDocument()
    fireEvent.click(bar)
    await waitFor(() => expect(screen.queryByText('€42.00')).not.toBeInTheDocument())
  })

  it('the column target paints above the bar, so tapping the bar itself selects', async () => {
    fetchTrendMock.mockImplementation(async (_token, _kind, fromMonth, toMonth) => ({
      from_month: fromMonth,
      to_month: toMonth,
      months: [{ month: '2026-03', amount: '42.00' }],
    }))
    renderWithIntl(<DashboardScreen />)
    await screen.findByText(/Expenses Trend ·/)

    // jsdom does no hit-testing, but the invariant is SVG paint order: an
    // SVG tap lands on the topmost painted element, so the transparent
    // column target must be the last (topmost) rect of its group — a tap
    // on the coloured bar underneath it then hits the target (issue #97).
    const column = screen.getByRole('button', { name: /€42.00/ })
    const group = column.parentElement
    expect(group).not.toBeNull()
    const rects = group!.querySelectorAll('rect')
    expect(rects.length).toBeGreaterThanOrEqual(2)
    expect(rects[rects.length - 1]).toBe(column)
  })

  it('a zero month\'s stub shows its €0.00 chip the same way', async () => {
    fetchTrendMock.mockImplementation(async (_token, _kind, fromMonth, toMonth) => ({
      from_month: fromMonth,
      to_month: toMonth,
      months: [
        { month: '2026-03', amount: '42.00' },
        { month: '2026-04', amount: '0.00' },
      ],
    }))
    renderWithIntl(<DashboardScreen />)
    await screen.findByText(/Expenses Trend ·/)

    fireEvent.click(screen.getByRole('button', { name: /Apr 2026: €0.00/ }))
    expect(await screen.findByText('€0.00')).toBeInTheDocument()
  })

  it('offers a Savings view on the trend card only — the pie keeps its two sides', async () => {
    renderWithIntl(<DashboardScreen />)
    await screen.findByText(/Expenses Trend ·/)

    const trendSides = within(screen.getByRole('group', { name: 'Trend side' })).getAllByRole('button')
    expect(trendSides.map((button) => button.textContent)).toEqual(['Expenses', 'Incomes', 'Savings'])
    const pieSides = within(screen.getByRole('group', { name: 'Pie side' })).getAllByRole('button')
    expect(pieSides.map((button) => button.textContent)).toEqual(['Expenses', 'Incomes'])
  })

  it('toggles to the Savings trend: signed bars on both sides of a zero line, signed chip (issue #135)', async () => {
    fetchTrendMock.mockImplementation(async (_token, kind, fromMonth, toMonth) => ({
      from_month: fromMonth,
      to_month: toMonth,
      months:
        kind === 'savings'
          ? [
              { month: '2026-03', amount: '150.00' },
              { month: '2026-04', amount: '-100.00' },
            ]
          : [{ month: '2026-03', amount: '42.00' }],
    }))
    renderWithIntl(<DashboardScreen />)
    await screen.findByText(/Expenses Trend ·/)

    fireEvent.click(within(screen.getByRole('group', { name: 'Trend side' })).getByRole('button', { name: 'Savings' }))

    expect(await screen.findByText(/Savings Trend ·/)).toBeInTheDocument()
    expect(fetchTrendMock).toHaveBeenCalledWith('', 'savings', trendFromMonth, currentMonth)

    // A month under its Budget reads "+", a month over it "-".
    const underBudget = screen.getByRole('button', { name: 'Mar 2026: +€150.00' })
    const overBudget = screen.getByRole('button', { name: 'Apr 2026: -€100.00' })
    // Each column's first rect is its coloured bar: green rises above the
    // zero line, red hangs below it — the red bar starts exactly where
    // the green one ends.
    const underBar = underBudget.parentElement!.querySelector('rect')!
    const overBar = overBudget.parentElement!.querySelector('rect')!
    expect(underBar).toHaveClass('fill-emerald-600')
    expect(overBar).toHaveClass('fill-rose-600')
    const zeroLine = Number(underBar.getAttribute('y')) + Number(underBar.getAttribute('height'))
    expect(Number(overBar.getAttribute('y'))).toBeCloseTo(zeroLine)
    expect(Number(overBar.getAttribute('height'))).toBeGreaterThan(0)

    // The chip carries the signed amount alone, with no word beside it.
    fireEvent.click(overBudget)
    expect(await screen.findByText('-€100.00')).toBeInTheDocument()
    fireEvent.click(underBudget)
    expect(await screen.findByText('+€150.00')).toBeInTheDocument()
  })

  it('shows the Savings empty state only when every month is exactly €0', async () => {
    fetchTrendMock.mockImplementation(async (_token, _kind, fromMonth, toMonth) => ({
      from_month: fromMonth,
      to_month: toMonth,
      months: [
        { month: '2026-03', amount: '0.00' },
        { month: '2026-04', amount: '0.00' },
      ],
    }))
    renderWithIntl(<DashboardScreen />)
    await screen.findByText(/Expenses Trend ·/)

    fireEvent.click(within(screen.getByRole('group', { name: 'Trend side' })).getByRole('button', { name: 'Savings' }))

    expect(await screen.findByText(/^No budget activity between /)).toBeInTheDocument()
  })

  it('a range of months over Budget only is no empty state: the bars hang from a zero line at the top', async () => {
    fetchTrendMock.mockImplementation(async (_token, _kind, fromMonth, toMonth) => ({
      from_month: fromMonth,
      to_month: toMonth,
      months: [{ month: '2026-03', amount: '-70.00' }],
    }))
    renderWithIntl(<DashboardScreen />)
    await screen.findByText(/Expenses Trend ·/)

    fireEvent.click(within(screen.getByRole('group', { name: 'Trend side' })).getByRole('button', { name: 'Savings' }))

    const overBudget = await screen.findByRole('button', { name: 'Mar 2026: -€70.00' })
    expect(screen.queryByText(/No budget activity/)).not.toBeInTheDocument()
    // The column target spans the plot from its top edge: the bar starts there too.
    const bar = overBudget.parentElement!.querySelector('rect')!
    expect(bar.getAttribute('y')).toBe(overBudget.getAttribute('y'))
  })

  it('names the Savings view "Risparmi" in Italian', async () => {
    renderWithIntl(<DashboardScreen />, { locale: 'it' })

    const group = await screen.findByRole('group', { name: 'Lato trend' })
    fireEvent.click(within(group).getByRole('button', { name: 'Risparmi' }))

    expect(await screen.findByText(/^Risparmi · /)).toBeInTheDocument()
  })

  it('shows an error state on a failed trend load', async () => {
    fetchTrendMock.mockRejectedValue(new Error('network down'))
    renderWithIntl(<DashboardScreen />)

    expect(await screen.findByText('Could not load the trend.')).toHaveAttribute('role', 'alert')
  })
})

describe('Dashboard pie Ledger jump (issue #137)', () => {
  /** Point the pie at a fixed month, so the expected first and last day
   * are literals and not today's. */
  const showMonth = async (month: string) => {
    fireEvent.change(document.getElementById('pie-month') as HTMLInputElement, {
      target: { value: month },
    })
    await waitFor(() => expect(fetchDashboardSummaryMock).toHaveBeenCalledWith('', month))
    await screen.findByText(/Expenses by Category/)
  }

  const renderDashboard = async (month: string) => {
    const requestLedgerFilter = vi.fn()
    renderWithIntl(<DashboardScreen requestLedgerFilter={requestLedgerFilter} />)
    await screen.findByText(/Expenses by Category/)
    await showMonth(month)
    return requestLedgerFilter
  }

  it("a Category row on the Expenses side requests that Category and the pie month's first and last day", async () => {
    const requestLedgerFilter = await renderDashboard('2026-12')

    fireEvent.click(screen.getByRole('button', { name: /Food/ }))

    expect(requestLedgerFilter).toHaveBeenCalledTimes(1)
    expect(requestLedgerFilter).toHaveBeenCalledWith({
      kind: 'category',
      id: 1,
      range: { fromDate: '2026-12-01', toDate: '2026-12-31' },
    })
  })

  it('a Category row on the Incomes side does the same — a leap February ends on the 29th', async () => {
    const requestLedgerFilter = await renderDashboard('2024-02')
    fireEvent.click(within(screen.getByRole('group', { name: 'Pie side' })).getByRole('button', { name: 'Incomes' }))

    fireEvent.click(await screen.findByRole('button', { name: /Salary/ }))

    expect(requestLedgerFilter).toHaveBeenCalledTimes(1)
    expect(requestLedgerFilter).toHaveBeenCalledWith({
      kind: 'category',
      id: 2,
      range: { fromDate: '2024-02-01', toDate: '2024-02-29' },
    })
  })

  describe('the Uncategorized row', () => {
    /** The backend's Uncategorized slice: no Category, no icon, no color,
     * and an English name in every locale. */
    const uncategorized = (amount: string): CategoryExpense => ({
      category_id: null,
      name: 'Uncategorized',
      icon: null,
      color: null,
      amount,
    })

    beforeEach(() => {
      fetchDashboardSummaryMock.mockImplementation(async (_token, month) => ({
        month: month ?? '',
        net_worth: '1000.00',
        income: '3000.00',
        expenses: '1500.00',
        expenses_by_category: [expenseSlice, uncategorized('25.00')],
        incomes_by_category: [incomeSlice, uncategorized('50.00')],
      }))
    })

    it('on the Expenses side requests Uncategorized, the Expense type and the month', async () => {
      const requestLedgerFilter = await renderDashboard('2026-12')

      fireEvent.click(screen.getByRole('button', { name: /Uncategorized/ }))

      expect(requestLedgerFilter).toHaveBeenCalledTimes(1)
      expect(requestLedgerFilter).toHaveBeenCalledWith({
        kind: 'uncategorized',
        type: 'expense',
        range: { fromDate: '2026-12-01', toDate: '2026-12-31' },
      })
    })

    it('on the Incomes side requests the Income type', async () => {
      const requestLedgerFilter = await renderDashboard('2026-11')
      fireEvent.click(within(screen.getByRole('group', { name: 'Pie side' })).getByRole('button', { name: 'Incomes' }))

      fireEvent.click(await screen.findByRole('button', { name: /Uncategorized/ }))

      expect(requestLedgerFilter).toHaveBeenCalledTimes(1)
      expect(requestLedgerFilter).toHaveBeenCalledWith({
        kind: 'uncategorized',
        type: 'income',
        range: { fromDate: '2026-11-01', toDate: '2026-11-30' },
      })
    })

    it('is named "Senza categoria" in Italian, the word of the ledger\'s filter', async () => {
      renderWithIntl(<DashboardScreen />, { locale: 'it' })

      expect(await screen.findByText('Senza categoria')).toBeInTheDocument()
      expect(screen.queryByText('Uncategorized')).not.toBeInTheDocument()
    })
  })

  it('names each row for assistive technology with its figure and where the tap leads', async () => {
    await renderDashboard('2026-12')

    expect(
      screen.getByRole('button', {
        name: 'Food, €100.00 · 100%: show the transactions of Dec 2026',
      }),
    ).toBeInTheDocument()
  })

  it('rows are real buttons — focusable, so Enter and Space activate them — and the slices are not tappable', async () => {
    const requestLedgerFilter = await renderDashboard('2026-12')

    const row = screen.getByRole('button', { name: /Food/ })
    expect(row.tagName).toBe('BUTTON')
    expect(row).toHaveAttribute('type', 'button')
    row.focus()
    expect(row).toHaveFocus()

    // The chart stays a picture: no control inside it, and a click on a
    // slice asks for nothing.
    const chart = screen.getByRole('img', { name: 'Expenses by category' })
    expect(within(chart).queryByRole('button')).not.toBeInTheDocument()
    for (const slice of chart.querySelectorAll('circle')) {
      fireEvent.click(slice)
    }
    expect(requestLedgerFilter).not.toHaveBeenCalled()
  })

  it('a row tap without a shell (no requestLedgerFilter) does nothing and does not throw', async () => {
    renderWithIntl(<DashboardScreen />)

    fireEvent.click(await screen.findByRole('button', { name: /Food/ }))

    expect(screen.getByText('🍕 Food')).toBeInTheDocument()
  })
})
