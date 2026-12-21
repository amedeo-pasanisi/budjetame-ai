import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { useIntl } from 'react-intl'

import { FormError } from './FormError'
import {
  TOKEN_KEY,
  fetchBudget,
  fetchDashboardSummary,
  fetchRecurringCosts,
  fetchRecurringIncomes,
  fetchTrend,
  formatEuros,
  formatSignedEuros,
  formatMonth,
  formatShortMonth,
  type BudgetView,
  type CategoryExpense,
  type DashboardSummary,
  type MonthBucket,
  type Trend,
  type TrendKind,
  type TrendView,
} from './api'
import { useDataVersion } from './api/dataVersion'
import type { LedgerFilterRequest } from './App'
import { todayInRome } from './transactions'
import { chipLeftForBar, chipTopForBar, trendChartGeometry, trendChartScale } from './trendChart'

/** The Dashboard: Net Worth, the Budget card for the current month, the
 * reference month's category pies and its monthly trend over a user-picked
 * range (T10, T11, T12) — the pie and the trend each toggle between Expenses
 * and Incomes. All numbers come from the API — the frontend only renders
 * (spec decision #14): the charts' geometry and the month labels.
 *
 * The pie card drives the summary fetch with its own month selector (like
 * the trend card's From/To range); the Budget card always shows the
 * current month (issue #66) and the trend card has its own range (US27,
 * US28).
 *
 * The rows under the pie are a Ledger jump (issue #137): tapping one asks
 * the shell (`requestLedgerFilter`) for the Transactions tab filtered to
 * that row's Category and the month the pie is showing. */
export function DashboardScreen({
  requestLedgerFilter,
}: {
  /** The shell's ledger jump (issue #90), fired by a pie row (issue #137). */
  requestLedgerFilter?: (request: LedgerFilterRequest) => void
} = {}) {
  const { formatMessage } = useIntl()
  const token = localStorage.getItem(TOKEN_KEY) ?? ''
  const currentMonth = todayInRome().slice(0, 7)
  // The category pie's reference month: the selector lives inside the pie
  // card (US27); Net Worth never depends on it — balances are current.
  const [pieMonth, setPieMonth] = useState(currentMonth)
  const [budgetMonth, setBudgetMonth] = useState(currentMonth)
  const [summary, setSummary] = useState<DashboardSummary | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [budget, setBudget] = useState<BudgetView | null>(null)
  const [budgetError, setBudgetError] = useState<string | null>(null)
  // Null while unknown: the card only hides once both Recurring lists have
  // loaded and proved the account has no definitions (issue #66).
  const [hasDefinitions, setHasDefinitions] = useState<boolean | null>(null)
  const [trendFrom, setTrendFrom] = useState(() => monthsAgo(currentMonth, 5))
  const [trendTo, setTrendTo] = useState(currentMonth)
  // The trend card's view toggle: Expenses by default, Incomes or Savings
  // (issue #135) on demand.
  const [trendKind, setTrendKind] = useState<TrendView>('expense')
  // The loaded trend together with the kind it was fetched for — a stale
  // trend must never be titled with the toggle's current side.
  const [trend, setTrend] = useState<{ kind: TrendView; data: Trend } | null>(null)
  const [trendError, setTrendError] = useState<string | null>(null)
  // The cache clock (ADR-0022): a write anywhere re-runs every fetch effect
  // in the background, so a tab switched back to is never stale.
  const dataVersion = useDataVersion()

  // Keep the trend range valid: picking From after To (or To before From)
  // swaps the two instead of letting a reversed range 422 the request — the
  // user's intent was a range between the two months (T12).
  const handleTrendFrom = (value: string) => {
    if (value > trendTo) {
      setTrendFrom(trendTo)
      setTrendTo(value)
    } else {
      setTrendFrom(value)
    }
  }
  const handleTrendTo = (value: string) => {
    if (value < trendFrom) {
      setTrendTo(trendFrom)
      setTrendFrom(value)
    } else {
      setTrendTo(value)
    }
  }

  useEffect(() => {
    let cancelled = false
    // A refetch that fails must not leave a stale error on screen: clear it
    // before every load (a pie-month change or a write elsewhere retries
    // the summary).
    setLoadError(null)
    fetchDashboardSummary(token, pieMonth)
      .then((data) => {
        if (!cancelled) setSummary(data)
      })
      .catch(() => {
        if (!cancelled) setLoadError(formatMessage({ id: 'dashboard.loadError' }))
      })
    return () => {
      cancelled = true
    }
  }, [token, pieMonth, dataVersion, formatMessage])

  useEffect(() => {
    let cancelled = false
    // The Budget card now supports a month selector (like the pie card):
    // pass the selected month to the endpoint so the user can browse
    // previous and future months' Budget frames. For non-current months
    // the backend computes spendable_today and remaining against the last
    // day of that month, so the card shows the full month's final state.
    // A failed load must never look like an empty Budget, so the error
    // is its own state.
    setBudgetError(null)
    fetchBudget(token, budgetMonth)
      .then((data) => {
        if (!cancelled) setBudget(data)
      })
      .catch(() => {
        if (!cancelled) setBudgetError(formatMessage({ id: 'dashboard.budget.loadError' }))
      })
    // The hasDefinitions check stays on token only (not budgetMonth): it
    // checks whether the account has any definitions at all, and doesn't
    // need to re-run on month change.
    Promise.all([fetchRecurringCosts(token), fetchRecurringIncomes(token)])
      .then(([costs, incomes]) => {
        if (!cancelled) {
          setHasDefinitions(costs.length > 0 || incomes.length > 0)
        }
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [token, budgetMonth, dataVersion, formatMessage])

  useEffect(() => {
    let cancelled = false
    setTrendError(null)
    fetchTrend(token, trendKind, trendFrom, trendTo)
      .then((data) => {
        if (!cancelled) setTrend({ kind: trendKind, data })
      })
      .catch(() => {
        if (!cancelled) setTrendError(formatMessage({ id: 'dashboard.trend.loadError' }))
      })
    return () => {
      cancelled = true
    }
  }, [token, trendKind, trendFrom, trendTo, formatMessage])

  if (loadError !== null) {
    return (
      <>
        <h2 className="font-semibold text-slate-900">{formatMessage({ id: 'dashboard.title' })}</h2>
        <FormError className="mt-2 text-sm text-red-600">{loadError}</FormError>
      </>
    )
  }
  if (summary === null) {
    return (
      <>
        <h2 className="font-semibold text-slate-900">{formatMessage({ id: 'dashboard.title' })}</h2>
        <p className="mt-3 text-sm text-slate-500">{formatMessage({ id: 'dashboard.loading' })}</p>
      </>
    )
  }

  return (
    <>
      <h2 className="font-semibold text-slate-900">{formatMessage({ id: 'dashboard.title' })}</h2>

      <section className="mt-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">
          {formatMessage({ id: 'dashboard.netWorth' })}
        </p>
        <p className="mt-1 text-3xl font-semibold text-slate-900">
          {formatEuros(summary.net_worth)}
        </p>
        <p className="mt-1 text-xs text-slate-500">
          {formatMessage({ id: 'dashboard.netWorth.description' })}
        </p>
      </section>

      <BudgetCard
        budget={budget}
        error={budgetError}
        hasDefinitions={hasDefinitions}
        month={budgetMonth}
        onMonthChange={setBudgetMonth}
      />

      {/* While the new pie month's summary is in flight, the loaded data is
       * still the previous month's — never title the pie with the new month
       * (US27). Net Worth above never waits on it: balances are current. */}
      {summary.month === pieMonth ? (
        <PieCard
          summary={summary}
          month={pieMonth}
          onMonthChange={setPieMonth}
          requestLedgerFilter={requestLedgerFilter}
        />
      ) : (
        <p className="mt-4 text-sm text-slate-500">{formatMessage({ id: 'dashboard.loading' })}</p>
      )}

      <TrendCard
        trend={trend}
        kind={trendKind}
        onKindChange={setTrendKind}
        fromMonth={trendFrom}
        toMonth={trendTo}
        onFromChange={handleTrendFrom}
        onToChange={handleTrendTo}
        error={trendError}
      />
    </>
  )
}


/** The Budget card (issues #66, #100): Spendable Today for the selected
 * Europe/Rome month — defaulting to the current month, with a month
 * selector so the user can browse previous and future months' Budget
 * frames. The big number, the frame line "Y this month (X income − Z
 * costs) · W per day" (Monthly Spendable, its recurring breakdown, Daily
 * Allowance), a red "X over today's budget" note when the bucket is
 * negative (the big number then shows 0: future accruals repay the
 * debt), and the Remaining Monthly Spendable line "X left this month",
 * muted below. When the whole frame is spent the Remaining Monthly
 * Spendable is negative and its line replaces the bucket note: a red "X
 * over this month's budget", never two over-notes at once. It is hidden
 * entirely when the account has no Recurring definitions at all — an
 * all-zero card would be noise. Everything is rendered from GET
 * /dashboard/budget, no computation on the client; loading and error
 * states match the other Dashboard cards, and a failed load never looks
 * like an empty Budget. */
function BudgetCard({
  budget,
  error,
  hasDefinitions,
  month,
  onMonthChange,
}: {
  budget: BudgetView | null
  error: string | null
  hasDefinitions: boolean | null
  month: string
  onMonthChange: (month: string) => void
}) {
  const { formatMessage } = useIntl()
  if (hasDefinitions === false) {
    return null
  }
  const negative = budget !== null && budget.spendable_today.startsWith('-')
  // The month's bottom line: when the whole frame is spent the bucket
  // over-note gives way to the month's overage (see the card doc above).
  const monthNegative =
    budget !== null && budget.remaining_monthly_spendable.startsWith('-')
  return (
    <section className="mt-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      {error !== null ? (
        <FormError>{error}</FormError>
      ) : budget === null ? (
        <p className="text-sm text-slate-500">{formatMessage({ id: 'dashboard.loading' })}</p>
      ) : (
        <>
          <label className="sr-only" htmlFor="budget-month">
            {formatMessage({ id: 'dashboard.budget.month' })}
          </label>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">
              {formatMessage({ id: 'dashboard.budget.spendableToday' })}
            </p>
            <input
              id="budget-month"
              type="month"
              value={month}
              onChange={(event) => onMonthChange(event.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <p className="mt-1 text-3xl font-semibold text-slate-900">
            {negative ? formatEuros('0.00') : formatEuros(budget.spendable_today)}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {formatEuros(budget.monthly_spendable)} {formatMessage({ id: 'dashboard.budget.thisMonth' })}{' '}
            ({formatEuros(budget.recurring_incomes_total)} {formatMessage({ id: 'dashboard.budget.income' })} −{' '}
            {formatEuros(budget.recurring_costs_total)} {formatMessage({ id: 'dashboard.budget.costs' })})
          </p>
          <p className="text-xs text-slate-500">
            {formatEuros(budget.daily_allowance)} {formatMessage({ id: 'dashboard.budget.perDay' })}
          </p>
          {negative && !monthNegative && (
            <p className="mt-1 text-xs text-red-600">
              {formatMessage({ id: 'dashboard.budget.overToday' }, { amount: formatEuros(budget.spendable_today.slice(1)) })}
            </p>
          )}
          {monthNegative ? (
            <p className="mt-1 text-xs text-red-600">
              {formatMessage({ id: 'dashboard.budget.overMonth' }, { amount: formatEuros(budget.remaining_monthly_spendable.slice(1)) })}
            </p>
          ) : (
            <p className="mt-1 text-xs text-slate-500">
              {formatMessage({ id: 'dashboard.budget.leftMonth' }, { amount: formatEuros(budget.remaining_monthly_spendable) })}
            </p>
          )}
        </>
      )}
    </section>
  )
}

function PieCard({
  summary,
  month,
  onMonthChange,
  requestLedgerFilter,
}: {
  summary: DashboardSummary
  month: string
  onMonthChange: (month: string) => void
  requestLedgerFilter?: (request: LedgerFilterRequest) => void
}) {
  const { formatMessage } = useIntl()
  const [kind, setKind] = useState<TrendKind>('expense')
  const slices = kind === 'expense' ? summary.expenses_by_category : summary.incomes_by_category
  const total = slices.reduce(
    (sum, slice) => sum + Number.parseFloat(slice.amount),
    0,
  )
  const totalLabel = kind === 'expense' ? summary.expenses : summary.income
  // A row's Ledger jump (issue #137; CONTEXT.md): the row's Category and
  // the month the pie is showing, first day to last. The pie buckets months
  // in Europe/Rome and the ledger's from/to are inclusive Rome days, so the
  // listed Transactions add up to the row's figure. A Category implies its
  // type, so its jump sends none; the Uncategorized row (`category_id:
  // null`) has no Category to imply one and sends the side showing instead.
  // The month is copied at the tap and never tracked afterwards.
  const jumpToLedger = (slice: CategoryExpense) => {
    const range = { fromDate: `${month}-01`, toDate: lastDayOfMonth(month) }
    requestLedgerFilter?.(
      slice.category_id === null
        ? { kind: 'uncategorized', type: kind, range }
        : { kind: 'category', id: slice.category_id, range },
    )
  }

  return (
    <section className="mt-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">
          {monthLabel(month)} · {formatMessage({ id: kind === 'expense' ? 'dashboard.pie.expensesByCategory' : 'dashboard.pie.incomesByCategory' })}
        </p>
        <KindToggle options={PIE_KINDS} kind={kind} onKindChange={setKind} label={formatMessage({ id: 'dashboard.pie.sideLabel' })} />
      </div>

      {/* The card's own month selector, like the trend card's From/To range
       * (US27): changing it refetches the summary for that month. */}
      <div className="mt-3">
        <label htmlFor="pie-month" className="block text-sm font-medium text-slate-700">
          {formatMessage({ id: 'dashboard.pie.month' })}
        </label>
        <input
          id="pie-month"
          type="month"
          value={month}
          onChange={(event) => onMonthChange(event.target.value)}
          className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
        />
      </div>

      {slices.length === 0 ? (
        <p className="mt-3 text-sm text-slate-500">
          {formatMessage({ id: kind === 'expense' ? 'dashboard.pie.noExpenses' : 'dashboard.pie.noIncomes' }, { month: monthLabel(month) })}
        </p>
      ) : (
        <div className="mt-4 flex flex-col items-center gap-5 sm:flex-row sm:items-center sm:justify-around">
          <DonutChart slices={slices} total={total} centerLabel={formatEuros(totalLabel)} kind={kind} formatMessage={formatMessage} />
          <PieLegend slices={slices} total={total} month={month} onRowJump={jumpToLedger} />
        </div>
      )}
    </section>
  )
}

/** The neutral gray for the "Uncategorized" slice — the backend sends no
 * color for it, and the rendering choice stays in the frontend (decision #14). */
const UNCATEGORIZED_COLOR = '#94a3b8'

function sliceColor(slice: CategoryExpense): string {
  return slice.color ?? UNCATEGORIZED_COLOR
}

/** A lightweight SVG donut (no chart dependency): one stroke segment per slice,
 * laid out clockwise from 12 o'clock. */
function DonutChart({
  slices,
  total,
  centerLabel,
  kind,
  formatMessage,
}: {
  slices: CategoryExpense[]
  total: number
  centerLabel: string
  kind: TrendKind
  formatMessage: (descriptor: { id: string }, values?: Record<string, unknown>) => string
}) {
  const radius = 40
  const circumference = 2 * Math.PI * radius
  let cumulative = 0
  return (
    <svg
      viewBox="0 0 100 100"
      className="h-44 w-44"
      role="img"
      aria-label={formatMessage({ id: 'dashboard.pie.ariaLabel' }, { kind: formatMessage({ id: kind === 'expense' ? 'kind.expense' : 'kind.income' }) })}
    >
      <circle
        cx="50"
        cy="50"
        r={radius}
        fill="none"
        stroke="#e2e8f0"
        strokeWidth="18"
      />
      {total > 0 &&
        slices.map((slice) => {
          const length = (Number.parseFloat(slice.amount) / total) * circumference
          const offset = cumulative
          cumulative += length
          return (
            <circle
              key={slice.category_id ?? 'uncategorized'}
              cx="50"
              cy="50"
              r={radius}
              fill="none"
              stroke={sliceColor(slice)}
              strokeWidth="18"
              strokeDasharray={`${length} ${circumference - length}`}
              strokeDashoffset={-offset}
              transform="rotate(-90 50 50)"
            />
          )
        })}
      <text
        x="50"
        y="50"
        textAnchor="middle"
        dominantBaseline="middle"
        className="fill-slate-900 text-xl font-semibold"
      >
        {centerLabel}
      </text>
    </svg>
  )
}

/** The pie's sides, and the trend card's views: the trend adds Savings
 * (issue #135), which the pie cannot show — Monthly Savings is a
 * difference, with no Categories to slice. */
const PIE_KINDS = ['expense', 'income'] as const satisfies readonly TrendKind[]
const TREND_VIEWS = ['expense', 'income', 'savings'] as const satisfies readonly TrendView[]

/** Each view's name, capitalised for titles and toggles and lower-case
 * for running text. */
const VIEW_LABEL: Record<TrendView, string> = {
  expense: 'kind.expense',
  income: 'kind.income',
  savings: 'kind.savings',
}
const VIEW_LABEL_LOWER: Record<TrendView, string> = {
  expense: 'kind.expense.lower',
  income: 'kind.income.lower',
  savings: 'kind.savings.lower',
}

/** The trend card's empty state, per view. */
const TREND_EMPTY: Record<TrendView, string> = {
  expense: 'dashboard.trend.noExpenses',
  income: 'dashboard.trend.noIncomes',
  savings: 'dashboard.trend.noSavings',
}

/** The side toggle shared by the pie and the trend cards — Expenses |
 * Incomes on the pie, plus Savings on the trend: a segmented control with
 * the active option highlighted — the same pattern as the Recurring tab's
 * Costs | Incomes toggle. */
function KindToggle<K extends TrendView>({
  options,
  kind,
  onKindChange,
  label,
}: {
  options: readonly K[]
  kind: K
  onKindChange: (kind: K) => void
  label: string
}) {
  const { formatMessage } = useIntl()
  return (
    <div
      className="inline-flex gap-1 rounded-lg bg-slate-100 p-1"
      role="group"
      aria-label={label}
    >
      {options.map((option) => (
        <button
          key={option}
          type="button"
          onClick={() => onKindChange(option)}
          aria-pressed={kind === option}
          className={`rounded-md px-3 py-1 text-xs font-medium ${
            kind === option ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600'
          }`}
        >
          {formatMessage({ id: VIEW_LABEL[option] })}
        </button>
      ))}
    </div>
  )
}

/** The rows under the pie. Each one is a Ledger jump (issue #137): the
 * whole row is a button — the slices above are not — that hands its slice
 * to `onRowJump`; what the jump asks of the ledger is the card's business.
 * The month is here only to name the row for assistive technology. */
function PieLegend({
  slices,
  total,
  month,
  onRowJump,
}: {
  slices: CategoryExpense[]
  total: number
  month: string
  onRowJump: (slice: CategoryExpense) => void
}) {
  const { formatMessage } = useIntl()
  return (
    <ul className="w-full space-y-1">
      {slices.map((slice) => {
        const share =
          total > 0 ? Math.round((Number.parseFloat(slice.amount) / total) * 100) : 0
        // The backend names the Uncategorized slice in English in every
        // locale; the row takes the word from the catalog instead — the
        // same key as the ledger's Category filter (issue #136), so the
        // row and the chip it jumps to read alike.
        const name =
          slice.category_id === null
            ? formatMessage({ id: 'transactions.filter.uncategorized' })
            : slice.name
        const figure = `${formatEuros(slice.amount)} · ${share}%`
        return (
          <li key={slice.category_id ?? 'uncategorized'}>
            <button
              type="button"
              onClick={() => onRowJump(slice)}
              aria-label={formatMessage(
                { id: 'dashboard.pie.rowLabel' },
                { name, figure, month: monthLabel(month) },
              )}
              className="flex w-full items-center gap-2 rounded-lg px-1 py-1 text-left hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-indigo-500"
            >
              <span
                aria-hidden="true"
                className="h-3 w-3 shrink-0 rounded-full"
                style={{ backgroundColor: sliceColor(slice) }}
              />
              <span className="min-w-0 flex-1 truncate text-sm text-slate-700">
                {slice.icon !== null ? `${slice.icon} ` : ''}
                {name}
              </span>
              <span className="shrink-0 text-sm font-medium text-slate-900">
                {figure}
              </span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}

/** The monthly trend over a user-picked month range (T12, US28), toggled
 * between Expenses, Incomes and Savings (issue #135 — each month's Monthly
 * Savings, signed): a From/To range picker and a bar chart — X-axis
 * months, Y-axis totals, bucketed server-side in Europe/Rome. While
 * a new range's data is in flight, the loaded trend is still the old
 * range's — never title it with the new one. */
function TrendCard({
  trend,
  kind,
  onKindChange,
  fromMonth,
  toMonth,
  onFromChange,
  onToChange,
  error,
}: {
  trend: { kind: TrendView; data: Trend } | null
  kind: TrendView
  onKindChange: (kind: TrendView) => void
  fromMonth: string
  toMonth: string
  onFromChange: (month: string) => void
  onToChange: (month: string) => void
  error: string | null
}) {
  const { formatMessage } = useIntl()
  // The loaded trend's own kind guards the title: after a toggle, the stale
  // data of the other side must never render under the new side's title.
  const loaded =
    trend !== null &&
    trend.kind === kind &&
    trend.data.from_month === fromMonth &&
    trend.data.to_month === toMonth
  const empty =
    loaded &&
    trend.data.months.every((bucket) => Number.parseFloat(bucket.amount) === 0)
  const side = formatMessage({ id: VIEW_LABEL[kind] })

  return (
    <section className="mt-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">
          {formatMessage({ id: 'dashboard.trend.title' }, { side, from: monthLabel(fromMonth), to: monthLabel(toMonth) })}
        </p>
        <KindToggle options={TREND_VIEWS} kind={kind} onKindChange={onKindChange} label={formatMessage({ id: 'dashboard.trend.sideLabel' })} />
      </div>

      <div className="mt-3 grid grid-cols-2 gap-3">
        <div>
          <label htmlFor="trend-from" className="block text-sm font-medium text-slate-700">
            {formatMessage({ id: 'dashboard.trend.from' })}
          </label>
          <input
            id="trend-from"
            type="month"
            value={fromMonth}
            onChange={(event) => onFromChange(event.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
          />
        </div>
        <div>
          <label htmlFor="trend-to" className="block text-sm font-medium text-slate-700">
            {formatMessage({ id: 'dashboard.trend.to' })}
          </label>
          <input
            id="trend-to"
            type="month"
            value={toMonth}
            onChange={(event) => onToChange(event.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
          />
        </div>
      </div>

      {error !== null && <FormError className="mt-3 text-sm text-red-600">{error}</FormError>}
      {!loaded ? (
        <p className="mt-4 text-sm text-slate-500">{formatMessage({ id: 'dashboard.loading' })}</p>
      ) : empty ? (
        <p className="mt-4 text-sm text-slate-500">
          {formatMessage({ id: TREND_EMPTY[kind] }, { from: monthLabel(fromMonth), to: monthLabel(toMonth) })}
        </p>
      ) : (
        <TrendChart months={trend.data.months} kind={kind} />
      )}
    </section>
  )
}

/** The trend chart's geometry and palette, mirrored from the Android
 * app's TrendChart (bar widths, gaps, padding, and the indigo colors). */
const BAR_WIDTH = 22
const BAR_GAP = 12
const LEFT_PAD = 30
const TOP_PAD = 20
const LABEL_HEIGHT = 16
const CHART_HEIGHT = 150

/** A non-zero bar is never thinner than this, so a few cents still show. */
const MIN_BAR_HEIGHT = 2

/** The tapped bar's value chip floats this high above the bar's top. */
const CHIP_GAP = 4

/** A bar's fill, at rest and while selected, and its chip's. Expenses and
 * Incomes keep the indigo of the Android twin; the Savings view colours by
 * sign (issue #135): green for a month under its Budget, red for a month
 * over it. */
const BAR_FILL = {
  plain: { rest: 'fill-indigo-600', selected: 'fill-indigo-700', chip: 'bg-indigo-700' },
  underBudget: { rest: 'fill-emerald-600', selected: 'fill-emerald-700', chip: 'bg-emerald-700' },
  overBudget: { rest: 'fill-rose-600', selected: 'fill-rose-700', chip: 'bg-rose-700' },
  // A month of exactly €0 is neither: it draws no bar, and its chip is neutral.
  even: { rest: 'fill-slate-200', selected: 'fill-slate-200', chip: 'bg-slate-700' },
} as const

function barFill(kind: TrendView, value: number) {
  if (kind !== 'savings') return BAR_FILL.plain
  if (value === 0) return BAR_FILL.even
  return value < 0 ? BAR_FILL.overBudget : BAR_FILL.underBudget
}

/** A gridline's € label: whole euros, the sign ahead of the symbol. */
function tickLabel(value: number): string {
  if (value === 0) return '0'
  const euros = `€${Math.round(Math.abs(value))}`
  return value < 0 ? `-${euros}` : euros
}

/**
 * A dependency-free SVG bar chart: one bar per month, scaled to the
 * tallest, with a Y axis (gridlines + € labels) so the euro magnitude is
 * readable at a glance (T12 AC: X months, Y totals). Wide ranges scroll
 * horizontally so every month stays readable.
 *
 * The Savings view (issue #135) draws signed bars: a solid zero line sits
 * where the data puts it (trendChartScale), a month under its Budget
 * rises green above it and a month over it hangs red below it, and every
 * amount — the chip's and the column's accessible name — carries its
 * sign. Expenses and Incomes are never negative, so their zero line is
 * the plot's bottom edge and they draw exactly as before.
 *
 * The plot always fills the card's inner width (issue #95): the content
 * width is max(fixed geometry, measured card width). A short range
 * spreads its bars evenly across the full plot — bar widths unchanged,
 * the gaps grown symmetrically, gridlines spanning the whole plot —
 * while a wide range keeps the fixed geometry and scrolls, exactly as
 * before. Drawing and the tap columns share one TrendChartGeometry, so
 * the hit targets always move with the bars.
 *
 * The bars carry no always-on labels: an amount above every column was
 * wider than its column on a phone, so neighbouring labels collided. The
 * exact amount is read on demand (issue #95): tap (or keyboard-activate)
 * a column — the whole column is the target — and a value chip floats
 * just above that bar: the amount alone (zero months read "€0.00" the
 * same way), its bottom CHIP_GAP above the bar's top and clamped inside
 * the chart's edges by the pure rules in trendChart.ts (a
 * near-full-height bar's chip never clips above the chart). A bar that
 * hangs below the zero line has its top *on* that line, so its chip
 * floats above the zero line — inside the chart, clear of the month
 * labels under the plot. Tapping the
 * same column again hides it; the chip handles no pointers itself, so
 * clicks pass through to the columns underneath.
 */
function TrendChart({ months, kind }: { months: MonthBucket[]; kind: TrendView }) {
  const { formatMessage } = useIntl()
  const [selected, setSelected] = useState<number | null>(null)
  // The card's measured inner width: the plot fills it when it is wider
  // than the fixed geometry (issue #95). Null until the first measure —
  // and forever in tests, which have no layout — so the chart then keeps
  // the fixed geometry.
  const [availableWidth, setAvailableWidth] = useState<number | null>(null)
  const frameRef = useRef<HTMLDivElement | null>(null)
  // The chip's own measured size: its placement rules (trendChart.ts)
  // clamp it inside the chart using its real width and height.
  const [chipSize, setChipSize] = useState<{ width: number; height: number } | null>(null)
  const chipRef = useRef<HTMLParagraphElement | null>(null)
  const values = months.map((bucket) => Number.parseFloat(bucket.amount))
  // Only the Savings view's amounts are signed, and only they say so.
  const formatAmount = kind === 'savings' ? formatSignedEuros : formatEuros
  // The content width is max(fixed geometry, measured card width): a
  // short range spreads its bars across the whole card, a wide one keeps
  // the fixed geometry and scrolls horizontally.
  const fixedWidth = LEFT_PAD + months.length * (BAR_WIDTH + BAR_GAP)
  const contentWidth = Math.max(fixedWidth, availableWidth ?? 0)
  const geometry = trendChartGeometry({
    count: months.length,
    barWidth: BAR_WIDTH,
    barGap: BAR_GAP,
    leftPad: LEFT_PAD,
    contentWidth,
  })
  const plotHeight = CHART_HEIGHT - TOP_PAD - LABEL_HEIGHT
  const scale = trendChartScale({
    values,
    plotTop: TOP_PAD,
    plotHeight,
    minBarHeight: MIN_BAR_HEIGHT,
  })
  const selectedBucket =
    selected !== null && selected < months.length ? months[selected] : null
  const chipAmount = selectedBucket !== null ? formatAmount(selectedBucket.amount) : null

  // Measure the scroll frame once laid out and again whenever it resizes
  // (ResizeObserver; jsdom has no layout, so tests keep fixed geometry).
  useLayoutEffect(() => {
    const frame = frameRef.current
    if (frame === null) return
    const update = () =>
      setAvailableWidth(frame.clientWidth > 0 ? frame.clientWidth : null)
    update()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(update)
    observer.observe(frame)
    return () => observer.disconnect()
  }, [])

  // The chip positions itself from its measured size: measure whenever
  // its content (the amount) renders or changes.
  useLayoutEffect(() => {
    const chip = chipRef.current
    if (chip === null) return
    setChipSize({ width: chip.offsetWidth, height: chip.offsetHeight })
  }, [chipAmount])

  // The value chip over the selected bar: its bottom floats CHIP_GAP
  // above the bar's top, centered on the bar and clamped inside the
  // chart's edges (a near-full-height bar's chip never clips above the
  // chart). It handles no pointers — taps land on the columns under it.
  let chip: ReactNode = null
  if (selectedBucket !== null && selected !== null) {
    const barTop = scale.bar(values[selected]).y
    const size = chipSize ?? { width: 0, height: 0 }
    chip = (
      <p
        ref={chipRef}
        aria-hidden="true"
        className={`pointer-events-none absolute rounded-[3px] px-1.5 py-0.5 text-[10px] font-semibold whitespace-nowrap text-white ${barFill(kind, values[selected]).chip}`}
        style={{
          top: chipTopForBar(barTop, size.height, CHIP_GAP),
          left: chipLeftForBar(geometry.barCenter(selected), size.width, contentWidth),
        }}
      >
        {chipAmount}
      </p>
    )
  }

  return (
    <div ref={frameRef} className="mt-4 overflow-x-auto">
      {/* The wrapper is as wide as the plot, so the chip's coordinates —
       * the svg's content pixels — line up with it, and both scroll
       * together when a wide range overflows the card. */}
      <div className="relative" style={{ width: contentWidth }}>
        <svg
          viewBox={`0 0 ${contentWidth} ${CHART_HEIGHT}`}
          width={contentWidth}
          height={CHART_HEIGHT}
          className="block"
          // A group, not an image: `img` makes its children presentational,
          // which pruned the column buttons below from the accessibility
          // tree (WCAG 4.1.2) — focusable, yet nameless to a screen reader.
          role="group"
          aria-label={formatMessage({ id: 'dashboard.trend.ariaLabel' }, { kind: formatMessage({ id: VIEW_LABEL_LOWER[kind] }) })}
        >
          {scale.ticks.map((tick) => {
            const y = scale.y(tick)
            // The Savings view's zero line is the bars' baseline, wherever
            // it sits: drawn solid and darker than the dashed gridlines.
            const baseline = kind === 'savings' && tick === 0
            return (
              <g key={tick}>
                <line
                  x1={LEFT_PAD}
                  x2={contentWidth}
                  y1={y}
                  y2={y}
                  className={baseline ? 'stroke-slate-400' : 'stroke-slate-200'}
                  strokeDasharray={baseline ? undefined : '3 3'}
                />
                <text
                  x={LEFT_PAD - 4}
                  y={y + 3}
                  textAnchor="end"
                  className="fill-slate-400 text-[8px]"
                >
                  {tickLabel(tick)}
                </text>
              </g>
            )
          })}
          {months.map((bucket, index) => {
            const value = values[index]
            const bar = scale.bar(value)
            const fill = barFill(kind, value)
            const x = geometry.barLeft(index)
            return (
              <g key={bucket.month}>
                {/* The coloured bar — a zero month's has no height. The tap
                 * target below is painted after it (topmost), so a finger
                 * on the bar itself hits the target, never the bar. */}
                <rect
                  x={x}
                  y={bar.y}
                  width={BAR_WIDTH}
                  height={bar.height}
                  rx={3}
                  className={selected === index ? fill.selected : fill.rest}
                />
                <text
                  x={geometry.barCenter(index)}
                  y={CHART_HEIGHT - 5}
                  textAnchor="middle"
                  className="fill-slate-500 text-[9px]"
                >
                  {shortMonthLabel(bucket.month)}
                </text>
                {/* The tap target is the whole column — the bar itself is
                 * only BAR_WIDTH wide — and it doubles as the keyboard
                 * access. Its width (bar + gap) always ends at the next
                 * bar's edge (or the plot's end), in both layouts.
                 *
                 * It is painted LAST: an SVG tap lands on the topmost
                 * painted element, so the target must sit above the
                 * coloured bar — otherwise a tap on the bar would hit the
                 * bar (no handler) and never show the value chip (issue
                 * #97).
                 *
                 * A pointer tap must not focus the column: the browser
                 * would draw its focus rectangle around the whole column
                 * and leave it there after the tap (issue #96). Only the
                 * focus default is stopped — the click still selects — and
                 * Tab focus is untouched, so keyboard users keep the ring. */}
                <rect
                  x={x}
                  y={TOP_PAD}
                  width={geometry.barStep}
                  height={plotHeight}
                  fill="transparent"
                  role="button"
                  tabIndex={0}
                  aria-label={formatMessage({ id: 'dashboard.trend.barAria' }, { month: monthLabel(bucket.month), amount: formatAmount(bucket.amount) })}
                  aria-pressed={selected === index}
                  className="cursor-pointer"
                  onClick={() => setSelected(selected === index ? null : index)}
                  onMouseDown={(event) => event.preventDefault()}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' || event.key === ' ') {
                      event.preventDefault()
                      setSelected(selected === index ? null : index)
                    }
                  }}
                />
              </g>
            )
          })}
        </svg>
        {chip}
      </div>
    </div>
  )
}

/** "2026-08" → "Aug"; January bars also carry the year so long ranges stay
 * readable ("Jan '26"). Locale-aware (issue #114): abbreviated Italian
 * month names under `it`. */
function shortMonthLabel(month: string): string {
  return formatShortMonth(month)
}

/** "2026-08" → "Aug 2026"; locale-aware (issue #114): "ago 2026" under
 * `it`. */
function monthLabel(month: string): string {
  return formatMonth(month)
}

/** The last day of a YYYY-MM month as a YYYY-MM-DD date, e.g.
 * lastDayOfMonth("2024-02") is "2024-02-29": day 0 of the next month. */
function lastDayOfMonth(month: string): string {
  const [year, monthNumber] = month.split('-').map(Number)
  const day = new Date(Date.UTC(year, monthNumber, 0)).getUTCDate()
  return `${month}-${String(day).padStart(2, '0')}`
}

/** The YYYY-MM month `count` months before `current`, e.g. monthsAgo("2026-08", 5). */
function monthsAgo(current: string, count: number): string {
  const [year, month] = current.split('-').map(Number)
  const total = year * 12 + (month - 1) - count
  return `${String(Math.floor(total / 12)).padStart(4, '0')}-${String((total % 12) + 1).padStart(2, '0')}`
}
