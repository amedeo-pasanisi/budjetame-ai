/** App shell swipe navigation (#51): a horizontal single-touch gesture on the
 * main content area moves one tab in the gesture's direction, clamped at the
 * ends; vertical scrolls, gestures starting on a control or within ~20px of a
 * screen edge, and touches inside an open modal never switch; the bottom nav
 * and desktop mouse behavior are unchanged. The API client is mocked;
 * gestures are fired as real touch events, never via internal state.
 *
 * The shell also owns the app-wide Undo stack (ADR-0031, ADR-0034): a
 * delete's toast stays visible across tab switches, three is the cap
 * across every kind, and a Restore clears the stack. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'

import App, { AppShell } from './App'
import { bumpDataVersion } from './api/dataVersion'

vi.mock('./api', async () => {
  // The real display helpers stay live (formatting is part of the screens'
  // contract); only the resource calls are mocked.
  const { formatEuros, formatSignedEuros, formatMonth, formatShortMonth, formatLedgerDate, setLocale, getLocale } = await import('./api/format')
  class ApiError extends Error {
    status: number

    constructor(message: string, status: number) {
      super(message)
      this.status = status
    }
  }
  class CategoryMergeConflict extends Error {
    targetId: number
    transactionCount: number

    constructor(payload: { message: string; target_id: number; transaction_count: number }) {
      super(payload.message)
      this.targetId = payload.target_id
      this.transactionCount = payload.transaction_count
    }
  }
  return {
    TOKEN_KEY: 'budjetame.token',
    PAGE_LIMIT: 50,
    ApiError,
    CategoryMergeConflict,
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
    formatLedgerDate,
    setLocale,
    getLocale,
    login: vi.fn(),
    fetchCurrentAccount: vi.fn(),
    // The sign-in screen, which the live-signal cases pass through (#159).
    fetchAuthConfig: vi.fn(async () => ({ google_client_id: '' })),
    // The shell opens the live signal's stream at mount (#159).
    openChangeStream: vi.fn(() => () => {}),
    fetchWallets: vi.fn(),
    createWallet: vi.fn(),
    renameWallet: vi.fn(),
    freezeWallet: vi.fn(),
    unfreezeWallet: vi.fn(),
    deleteWallet: vi.fn(),
    undoWalletDelete: vi.fn(),
    fetchCategories: vi.fn(),
    createCategory: vi.fn(),
    updateCategory: vi.fn(),
    deleteCategory: vi.fn(),
    mergeCategories: vi.fn(),
    fetchTransactions: vi.fn(),
    fetchDraftTransactions: vi.fn(async () => []),
    discardDraftTransaction: vi.fn(),
    approveDraftTransaction: vi.fn(),
    createTransaction: vi.fn(),
    updateTransaction: vi.fn(),
    deleteTransaction: vi.fn(),
    undoTransaction: vi.fn(),
    fetchDashboardSummary: vi.fn(),
    fetchTrend: vi.fn(),
    fetchBudget: vi.fn(),
    previewImport: vi.fn(),
    confirmImport: vi.fn(),
    validateImportRow: vi.fn(),
    fetchRecurringCosts: vi.fn(),
    createRecurringCost: vi.fn(),
    updateRecurringCost: vi.fn(),
    freezeRecurringCost: vi.fn(),
    unfreezeRecurringCost: vi.fn(),
    deleteRecurringCost: vi.fn(),
    undoRecurringCostDelete: vi.fn(),
    fetchRecurringCostOccurrences: vi.fn().mockResolvedValue([]),
    fetchRecurringIncomes: vi.fn(),
    createRecurringIncome: vi.fn(),
    updateRecurringIncome: vi.fn(),
    freezeRecurringIncome: vi.fn(),
    unfreezeRecurringIncome: vi.fn(),
    deleteRecurringIncome: vi.fn(),
    undoRecurringIncomeDelete: vi.fn(),
    fetchRecurringIncomeOccurrences: vi.fn().mockResolvedValue([]),
    exportBackup: vi.fn(),
    restoreBackup: vi.fn(),
    fetchAccountLanguage: vi.fn().mockResolvedValue('en'),
    updateAccountLanguage: vi.fn().mockResolvedValue(undefined),
    // The Settings modal loads the Assistant Settings status on open (#126).
    ASSISTANT_PROVIDERS: ['anthropic', 'openrouter', 'gemini'],
    fetchAssistantSettings: vi.fn().mockResolvedValue({
      configured: false,
      provider: null,
      model: null,
      last4: null,
    }),
    saveAssistantSettings: vi.fn(),
    removeAssistantSettings: vi.fn(),
    // ...and the provider's model list for the picker (#127).
    fetchAssistantModels: vi.fn().mockResolvedValue([]),
    // The Assistant modal's one call (#132).
    sendAssistantTurn: vi.fn(),
  }
})

// The map picker is a separate seam (issue #27); this test is about the shell.
vi.mock('./MapPicker', () => ({
  MapPicker: () => null,
}))

import {
  ApiError,
  deleteRecurringCost,
  deleteWallet,
  fetchAssistantSettings,
  fetchBudget,
  fetchCategories,
  fetchDashboardSummary,
  fetchTrend,
  fetchAccountLanguage,
  fetchCurrentAccount,
  fetchRecurringCosts,
  fetchRecurringIncomes,
  fetchTransactions,
  fetchWallets,
  restoreBackup,
  sendAssistantTurn,
  updateAccountLanguage,
} from './api'
import { getLocale, setLocale } from './api/format'
import { setRecurringSide } from './recurringSide'
import { TOKEN_KEY, openChangeStream } from './api'
import type {
  Account,
  Category,
  RecurringCost,
  RecurringIncome,
  Transaction,
  Wallet,
} from './api'

const fetchWalletsMock = vi.mocked(fetchWallets)
const fetchCategoriesMock = vi.mocked(fetchCategories)
const fetchTransactionsMock = vi.mocked(fetchTransactions)
const fetchDashboardSummaryMock = vi.mocked(fetchDashboardSummary)
const fetchTrendMock = vi.mocked(fetchTrend)
const fetchBudgetMock = vi.mocked(fetchBudget)
const fetchRecurringCostsMock = vi.mocked(fetchRecurringCosts)
const fetchRecurringIncomesMock = vi.mocked(fetchRecurringIncomes)
const fetchAccountLanguageMock = vi.mocked(fetchAccountLanguage)
const fetchCurrentAccountMock = vi.mocked(fetchCurrentAccount)
const updateAccountLanguageMock = vi.mocked(updateAccountLanguage)
const deleteWalletMock = vi.mocked(deleteWallet)
const deleteRecurringCostMock = vi.mocked(deleteRecurringCost)
const restoreBackupMock = vi.mocked(restoreBackup)
const fetchAssistantSettingsMock = vi.mocked(fetchAssistantSettings)
const sendAssistantTurnMock = vi.mocked(sendAssistantTurn)

type Tab = 'dashboard' | 'wallets' | 'transactions' | 'categories' | 'recurring'

/** The keep-alive panel wrapping the tab that contains `text` (ADR-0022):
 * a visited tab's panel stays mounted and is hidden with the `hidden`
 * attribute while another tab is active. */
function panelOf(text: string): HTMLElement {
  const panel = screen.getByText(text).closest('[data-tab]')
  expect(panel).not.toBeNull()
  return panel as HTMLElement
}

/** The one piece of each screen that identifies the active tab. */
async function expectTab(tab: Tab) {
  if (tab === 'dashboard') await screen.findByText('Net Worth')
  if (tab === 'wallets') await screen.findByRole('button', { name: 'New wallet' })
  if (tab === 'transactions') {
    await screen.findByRole('button', { name: 'New transaction' })
  }
  if (tab === 'categories') await screen.findByRole('button', { name: 'New category' })
  if (tab === 'recurring') {
    await screen.findByRole('button', { name: 'New recurring cost' })
  }
}

async function renderShell(locale: 'en' | 'it' = 'en') {
  renderWithIntl(
    <AppShell
      email="demo@budjetame.example"
      onSignOut={vi.fn()}
      onDeleteAccount={vi.fn()}
      locale={locale}
      onChangeLanguage={vi.fn()}
    />,
    { locale },
  )
  if (locale === 'en') await expectTab('dashboard')
  else await screen.findByText('Patrimonio netto')
}

/** One finger down at `from`, a single move to `to`, then lift. */
function swipe(
  target: Element,
  from: { x: number; y: number },
  to: { x: number; y: number },
) {
  fireEvent.touchStart(target, {
    touches: [{ identifier: 1, target, clientX: from.x, clientY: from.y }],
  })
  fireEvent.touchMove(target, {
    touches: [{ identifier: 1, target, clientX: to.x, clientY: to.y }],
  })
  fireEvent.touchEnd(target, { touches: [] })
}

const NOT_CONFIGURED = { configured: false, provider: null, model: null, last4: null }
const CONFIGURED = { configured: true, provider: 'anthropic' as const, model: 'claude-opus-5-5', last4: 'ab12' }

beforeEach(() => {
  fetchAccountLanguageMock.mockResolvedValue('en')
  fetchAssistantSettingsMock.mockResolvedValue(NOT_CONFIGURED)
  fetchWalletsMock.mockResolvedValue([])
  fetchCategoriesMock.mockResolvedValue([])
  fetchRecurringCostsMock.mockResolvedValue([])
  fetchRecurringIncomesMock.mockResolvedValue([])
  fetchTransactionsMock.mockResolvedValue({ items: [], next_cursor: null })
  // Echo the requested month/range so the dashboard's loaded-state guards
  // pass; every number is zero so no charts render.
  fetchDashboardSummaryMock.mockImplementation(async (_token, month) => ({
    month: month ?? '',
    net_worth: '0.00',
    income: '0.00',
    expenses: '0.00',
    expenses_by_category: [],
    incomes_by_category: [],
  }))
  fetchTrendMock.mockImplementation(async (_token, _kind, fromMonth, toMonth) => ({
    from_month: fromMonth,
    to_month: toMonth,
    months: [],
  }))
  // The Budget card (issue #66): an all-zero month, hidden by the empty
  // Recurring lists — this suite is about the shell, not the card.
  fetchBudgetMock.mockResolvedValue({
    month: '',
    monthly_spendable: '0.00',
    recurring_incomes_total: '0.00',
    recurring_costs_total: '0.00',
    daily_allowance: '0.00',
    spendable_today: '0.00',
    remaining_monthly_spendable: '0.00',
  })
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('AppShell swipe navigation', () => {
  it('a right-to-left swipe walks the tabs in nav order', async () => {
    await renderShell()
    const main = screen.getByRole('main')
    swipe(main, { x: 400, y: 200 }, { x: 280, y: 205 })
    await expectTab('wallets')
    swipe(main, { x: 400, y: 200 }, { x: 280, y: 205 })
    await expectTab('transactions')
    swipe(main, { x: 400, y: 200 }, { x: 280, y: 205 })
    await expectTab('categories')
    swipe(main, { x: 400, y: 200 }, { x: 280, y: 205 })
    await expectTab('recurring')
    // The Dashboard panel stays mounted (tab keep-alive, ADR-0022) —
    // hidden, not unmounted.
    expect(screen.getByText('Net Worth')).toBeInTheDocument()
    expect(panelOf('Net Worth')).toHaveAttribute('hidden')
    expect(panelOf('New recurring cost')).not.toHaveAttribute('hidden')
  })

  it('a left-to-right swipe opens the previous tab', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Wallets' }))
    await expectTab('wallets')
    swipe(screen.getByRole('main'), { x: 300, y: 200 }, { x: 430, y: 205 })
    await expectTab('dashboard')
  })

  it('does not wrap around from the first tab', async () => {
    await renderShell()
    swipe(screen.getByRole('main'), { x: 300, y: 200 }, { x: 430, y: 205 })
    expect(screen.getByText('Net Worth')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New wallet' })).not.toBeInTheDocument()
  })

  it('does not wrap around from the last tab', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Recurring' }))
    await expectTab('recurring')
    swipe(screen.getByRole('main'), { x: 400, y: 200 }, { x: 280, y: 205 })
    expect(screen.getByRole('button', { name: 'New recurring cost' })).toBeInTheDocument()
    expect(panelOf('Net Worth')).toHaveAttribute('hidden')
  })

  it('a mostly-vertical gesture never changes the tab', async () => {
    await renderShell()
    const main = screen.getByRole('main')
    swipe(main, { x: 400, y: 100 }, { x: 410, y: 320 })
    // Equal horizontal and vertical travel: the scroll wins the tie.
    swipe(main, { x: 400, y: 100 }, { x: 500, y: 200 })
    expect(screen.getByText('Net Worth')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New wallet' })).not.toBeInTheDocument()
  })

  it('a gesture under the 60px threshold never changes the tab', async () => {
    await renderShell()
    swipe(screen.getByRole('main'), { x: 400, y: 200 }, { x: 350, y: 205 })
    expect(screen.getByText('Net Worth')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New wallet' })).not.toBeInTheDocument()
  })

  it('a swipe starting on a button never changes the tab', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Transactions' }))
    const newTransaction = await screen.findByRole('button', { name: 'New transaction' })
    swipe(newTransaction, { x: 400, y: 200 }, { x: 280, y: 205 })
    expect(screen.getByRole('button', { name: 'New transaction' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New category' })).not.toBeInTheDocument()
  })

  it('a swipe starting on a form control never changes the tab', async () => {
    await renderShell()
    // The dashboard's trend From input: a labeled form control in the
    // content area.
    const monthInput = screen.getByLabelText('From')
    swipe(monthInput, { x: 400, y: 200 }, { x: 280, y: 205 })
    expect(screen.getByText('Net Worth')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New wallet' })).not.toBeInTheDocument()
  })

  it('a swipe starting on a wide chart scrolls it — never changes the tab', async () => {
    // A wide trend range overflows its overflow-x-auto frame: the frame is
    // horizontally scrollable, so it owns the gesture (issue #96) — the
    // drag scrolls the columns, the tab stays put.
    fetchTrendMock.mockImplementation(async (_token, _kind, fromMonth, toMonth) => ({
      from_month: fromMonth,
      to_month: toMonth,
      months: [
        { month: '2026-03', amount: '42.00' },
        { month: '2026-04', amount: '30.00' },
        { month: '2026-05', amount: '55.00' },
        { month: '2026-06', amount: '20.00' },
        { month: '2026-07', amount: '48.00' },
        { month: '2026-08', amount: '33.00' },
      ],
    }))
    await renderShell()
    const column = await screen.findByRole('button', { name: /€42.00/ })
    // jsdom has no layout: make the chart's frame look overflowed.
    const frame = column.closest('.overflow-x-auto')
    expect(frame).not.toBeNull()
    const scrollFrame = frame as HTMLElement
    scrollFrame.style.overflowX = 'auto'
    Object.defineProperty(scrollFrame, 'scrollWidth', { value: 800 })
    Object.defineProperty(scrollFrame, 'clientWidth', { value: 300 })

    swipe(column, { x: 400, y: 200 }, { x: 280, y: 205 })
    expect(screen.getByText('Net Worth')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New wallet' })).not.toBeInTheDocument()
  })

  it('a swipe starting on a chart with nothing to scroll still switches tabs', async () => {
    // The owner rule is the scrollable region, not the whole chart: a
    // short range fits its frame, so a horizontal drag on it is a tab
    // swipe like anywhere else on the screen (issue #96).
    fetchTrendMock.mockImplementation(async (_token, _kind, fromMonth, toMonth) => ({
      from_month: fromMonth,
      to_month: toMonth,
      months: [{ month: '2026-03', amount: '42.00' }],
    }))
    await renderShell()
    const column = await screen.findByRole('button', { name: /€42.00/ })
    const frame = column.closest('.overflow-x-auto')
    expect(frame).not.toBeNull()
    // jsdom has no layout: scrollWidth == clientWidth == 0 — not overflowed.

    swipe(column, { x: 400, y: 200 }, { x: 280, y: 205 })
    await expectTab('wallets')
  })

  it('a swipe starting within 20px of a screen edge never changes the tab', async () => {
    await renderShell()
    const main = screen.getByRole('main')
    swipe(main, { x: 10, y: 200 }, { x: 300, y: 205 })
    swipe(main, { x: window.innerWidth - 10, y: 200 }, { x: window.innerWidth - 300, y: 205 })
    expect(screen.getByText('Net Worth')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New wallet' })).not.toBeInTheDocument()
  })

  it('a swipe while a modal is open never changes the tab', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Transactions' }))
    const newTransaction = await screen.findByRole('button', { name: 'New transaction' })
    await waitFor(() => expect(newTransaction).toBeEnabled())
    fireEvent.click(newTransaction)
    const dialog = await screen.findByRole('dialog', { name: 'New transaction' })
    // A finger on the form, then one on the dark backdrop: both belong to
    // the open modal and must not move the tab.
    swipe(dialog, { x: 400, y: 200 }, { x: 280, y: 205 })
    expect(screen.getByRole('dialog', { name: 'New transaction' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New category' })).not.toBeInTheDocument()
    const overlay = dialog.parentElement
    expect(overlay).not.toBeNull()
    swipe(overlay as Element, { x: 400, y: 200 }, { x: 280, y: 205 })
    expect(screen.getByRole('dialog', { name: 'New transaction' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'New transaction' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New category' })).not.toBeInTheDocument()
    // Closing the modal restores the swipe — the guard is not sticky.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    swipe(screen.getByRole('main'), { x: 400, y: 200 }, { x: 280, y: 205 })
    await expectTab('categories')
  })

  it('a second finger cancels the gesture', async () => {
    await renderShell()
    const main = screen.getByRole('main')
    fireEvent.touchStart(main, {
      touches: [{ identifier: 1, target: main, clientX: 400, clientY: 200 }],
    })
    fireEvent.touchMove(main, {
      touches: [{ identifier: 1, target: main, clientX: 300, clientY: 205 }],
    })
    fireEvent.touchStart(main, {
      touches: [
        { identifier: 1, target: main, clientX: 300, clientY: 205 },
        { identifier: 2, target: main, clientX: 450, clientY: 300 },
      ],
    })
    fireEvent.touchEnd(main, {
      touches: [{ identifier: 2, target: main, clientX: 450, clientY: 300 }],
    })
    expect(screen.getByText('Net Worth')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New wallet' })).not.toBeInTheDocument()
  })

  it('clicking the bottom nav still switches tabs', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Categories' }))
    await expectTab('categories')
    fireEvent.click(screen.getByRole('button', { name: 'Dashboard' }))
    await expectTab('dashboard')
  })

  it('mouse drags do nothing', async () => {
    await renderShell()
    const main = screen.getByRole('main')
    fireEvent.mouseDown(main, { clientX: 400, clientY: 200 })
    fireEvent.mouseMove(main, { clientX: 280, clientY: 205 })
    fireEvent.mouseUp(main)
    expect(screen.getByText('Net Worth')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New wallet' })).not.toBeInTheDocument()
  })
})

describe('AppShell settings (issue #84)', () => {
  it('opens the settings modal from the gear and closes it again', async () => {
    await renderShell()

    fireEvent.click(screen.getByRole('button', { name: 'Settings' }))

    expect(screen.getByRole('dialog', { name: 'Settings' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Delete account' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Close settings' }))

    expect(screen.queryByRole('dialog', { name: 'Settings' })).not.toBeInTheDocument()
  })
})

describe('AppShell tab keep-alive (ADR-0022)', () => {
  it('keeps a visited tab mounted and does not refetch on a revisit', async () => {
    await renderShell()
    // Lazy mount: a tab is not mounted until its first visit.
    expect(screen.queryByRole('button', { name: 'New wallet' })).not.toBeInTheDocument()
    expect(fetchWalletsMock).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Wallets' }))
    await expectTab('wallets')
    expect(fetchWalletsMock).toHaveBeenCalledTimes(1)
    expect(panelOf('New wallet')).not.toHaveAttribute('hidden')
    expect(panelOf('Net Worth')).toHaveAttribute('hidden')

    // Away and back: the panel is still mounted, no new fetch — the tab
    // switch renders instantly from the loaded data.
    fireEvent.click(screen.getByRole('button', { name: 'Dashboard' }))
    await expectTab('dashboard')
    expect(panelOf('New wallet')).toHaveAttribute('hidden')
    fireEvent.click(screen.getByRole('button', { name: 'Wallets' }))
    await expectTab('wallets')
    expect(fetchWalletsMock).toHaveBeenCalledTimes(1)
  })

  it('refetches a mounted tab in the background when a write bumps the data version', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Wallets' }))
    await expectTab('wallets')
    const callsBefore = fetchWalletsMock.mock.calls.length

    // A write elsewhere — the transport bumps the cache clock on every
    // successful write (ADR-0022) — refetches the mounted Wallets tab in
    // the background, hidden or not.
    act(() => bumpDataVersion())

    await waitFor(() =>
      expect(fetchWalletsMock.mock.calls.length).toBe(callsBefore + 1),
    )
  })
})

describe('AppShell wallet ledger jump (issue #93)', () => {
  // Two active Contact wallets and one frozen credit card: enough rows to
  // jump twice in a row and to land on a frozen wallet's read-only history.
  const createdAt = '2026-08-01T10:00:00Z'
  const walletFixtures: Wallet[] = [
    { id: 1, name: 'Marco', type: 'contact', balance: '10.00', frozen: false, created_at: createdAt },
    { id: 2, name: 'anna', type: 'contact', balance: '-30.00', frozen: false, created_at: createdAt },
    { id: 3, name: 'Old Card', type: 'credit_card', balance: '0.00', frozen: true, created_at: createdAt },
  ]

  beforeEach(() => {
    fetchWalletsMock.mockResolvedValue(walletFixtures)
  })

  it('an active Wallet row tap opens the Transactions tab filtered to that Wallet', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Wallets' }))
    await expectTab('wallets')
    await screen.findByRole('region', { name: 'Contacts' })

    fireEvent.click(screen.getByRole('button', { name: /^Marco/ }))

    await expectTab('transactions')
    // The very first ledger fetch carries the jump's filter: no unfiltered
    // fetch first, and the chip line names the Wallet.
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { walletId: 1 }),
    )
    expect(
      screen.getByRole('button', { name: 'Remove Marco filter' }),
    ).toBeInTheDocument()
    expect(
      await screen.findByText('No transactions match these filters.'),
    ).toBeInTheDocument()
    expect(panelOf('New wallet')).toHaveAttribute('hidden')
    expect(panelOf('New transaction')).not.toHaveAttribute('hidden')
  })

  it('a frozen Wallet row tap does the same and the read-only banner shows on arrival', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Wallets' }))
    await expectTab('wallets')
    await screen.findByRole('region', { name: 'Contacts' })

    fireEvent.click(screen.getByRole('button', { name: /Frozen wallets \(1\)/ }))
    fireEvent.click(screen.getByRole('button', { name: /^Old Card/ }))

    await expectTab('transactions')
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { walletId: 3 }),
    )
    expect(
      screen.getByRole('button', { name: 'Remove Old Card filter' }),
    ).toBeInTheDocument()
    expect(
      await screen.findByText(
        'This wallet is frozen — its history is viewable but read-only.',
      ),
    ).toBeInTheDocument()
  })

  it('a later Wallet row jump replaces the filter on the already-mounted Transactions tab', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Wallets' }))
    await expectTab('wallets')
    await screen.findByRole('region', { name: 'Contacts' })
    fireEvent.click(screen.getByRole('button', { name: /^Marco/ }))
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { walletId: 1 }),
    )
    await screen.findByText('No transactions match these filters.')

    // Back to Wallets (its panel stayed mounted) and jump to a different
    // Wallet: the mounted ledger replaces its filter, never a remount.
    fetchTransactionsMock.mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'Wallets' }))
    await expectTab('wallets')
    fireEvent.click(screen.getByRole('button', { name: /^anna/ }))

    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { walletId: 2 }),
    )
    expect(
      screen.getByRole('button', { name: 'Remove anna filter' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Remove Marco filter' }),
    ).not.toBeInTheDocument()
    expect(panelOf('New wallet')).toHaveAttribute('hidden')
    expect(panelOf('New transaction')).not.toHaveAttribute('hidden')
  })
})

describe('AppShell category ledger jump (issue #94)', () => {
  // One expense and one income Category: the ledger's Category filter
  // covers both directions, so a row tap must jump either way.
  const createdAt = '2026-08-01T10:00:00Z'
  const categoryFixtures: Category[] = [
    { id: 1, name: 'Food', type: 'expense', icon: '🍎', color: '#ef4444', created_at: createdAt },
    { id: 2, name: 'Salary', type: 'income', icon: '💼', color: '#3b82f6', created_at: createdAt },
  ]

  beforeEach(() => {
    fetchCategoriesMock.mockResolvedValue(categoryFixtures)
  })

  it('an expense Category row tap opens the Transactions tab filtered to that Category', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Categories' }))
    await expectTab('categories')
    await screen.findByRole('region', { name: 'Expenses' })

    fireEvent.click(screen.getByRole('button', { name: /^Food/ }))

    await expectTab('transactions')
    // The very first ledger fetch carries the jump's filter: no unfiltered
    // fetch first, and the chip line names the Category.
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { categoryId: 1 }),
    )
    expect(
      screen.getByRole('button', { name: 'Remove Food filter' }),
    ).toBeInTheDocument()
    expect(
      await screen.findByText('No transactions match these filters.'),
    ).toBeInTheDocument()
    expect(panelOf('New category')).toHaveAttribute('hidden')
    expect(panelOf('New transaction')).not.toHaveAttribute('hidden')
  })

  it('an income Category row tap does the same — the ledger filter covers both directions', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Categories' }))
    await expectTab('categories')
    await screen.findByRole('region', { name: 'Expenses' })

    fireEvent.click(screen.getByRole('button', { name: /^Salary/ }))

    await expectTab('transactions')
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { categoryId: 2 }),
    )
    expect(
      screen.getByRole('button', { name: 'Remove Salary filter' }),
    ).toBeInTheDocument()
    expect(
      await screen.findByText('No transactions match these filters.'),
    ).toBeInTheDocument()
  })

  it('a later Category row jump replaces the filter on the already-mounted Transactions tab', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Categories' }))
    await expectTab('categories')
    await screen.findByRole('region', { name: 'Expenses' })
    fireEvent.click(screen.getByRole('button', { name: /^Food/ }))
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { categoryId: 1 }),
    )
    await screen.findByText('No transactions match these filters.')

    // Back to Categories (its panel stayed mounted) and jump to a
    // different Category: the mounted ledger replaces its filter, never a
    // remount.
    fetchTransactionsMock.mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'Categories' }))
    await expectTab('categories')
    fireEvent.click(screen.getByRole('button', { name: /^Salary/ }))

    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { categoryId: 2 }),
    )
    expect(
      screen.getByRole('button', { name: 'Remove Salary filter' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Remove Food filter' }),
    ).not.toBeInTheDocument()
    expect(panelOf('New category')).toHaveAttribute('hidden')
    expect(panelOf('New transaction')).not.toHaveAttribute('hidden')
  })
})

describe('AppShell dashboard pie ledger jump (issue #137)', () => {
  // One Category and the Uncategorized slice on each side of the pie, and
  // the same two Categories on the Categories screen and in the ledger's
  // filter, so the chips can name them.
  const createdAt = '2026-08-01T10:00:00Z'
  const categoryFixtures: Category[] = [
    { id: 1, name: 'Food', type: 'expense', icon: '🍎', color: '#ef4444', created_at: createdAt },
    { id: 2, name: 'Salary', type: 'income', icon: '💼', color: '#3b82f6', created_at: createdAt },
  ]
  const uncategorized = { category_id: null, name: 'Uncategorized', icon: null, color: null }
  const december = { fromDate: '2026-12-01', toDate: '2026-12-31' }
  const decemberChip = 'Remove 2026-12-01 – 2026-12-31 filter'

  beforeEach(() => {
    fetchCategoriesMock.mockResolvedValue(categoryFixtures)
    fetchDashboardSummaryMock.mockImplementation(async (_token, month) => ({
      month: month ?? '',
      net_worth: '0.00',
      income: '2050.00',
      expenses: '445.00',
      expenses_by_category: [
        { category_id: 1, name: 'Food', icon: '🍎', color: '#ef4444', amount: '420.00' },
        { ...uncategorized, amount: '25.00' },
      ],
      incomes_by_category: [
        { category_id: 2, name: 'Salary', icon: '💼', color: '#3b82f6', amount: '2000.00' },
        { ...uncategorized, amount: '50.00' },
      ],
    }))
  })

  /** Point the pie at a month, so the jump's dates are literals. */
  const showPieMonth = async (month: string) => {
    fireEvent.change(document.getElementById('pie-month') as HTMLInputElement, {
      target: { value: month },
    })
    await waitFor(() => expect(fetchDashboardSummaryMock).toHaveBeenCalledWith('', month))
    await screen.findByRole('button', { name: /Food/ })
  }
  const showIncomes = () =>
    fireEvent.click(
      within(screen.getByRole('group', { name: 'Pie side' })).getByRole('button', {
        name: 'Incomes',
      }),
    )

  it('a Category row tap opens the Transactions tab: the first ledger fetch already carries the Category and the month', async () => {
    await renderShell()
    await showPieMonth('2026-12')

    fireEvent.click(screen.getByRole('button', { name: /Food/ }))

    await expectTab('transactions')
    // First mount of the ledger: no unfiltered fetch before the filtered
    // one, and no Type — the Category implies it.
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenCalled())
    expect(fetchTransactionsMock.mock.calls[0]).toEqual(['', { categoryId: 1, ...december }])
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(1)
    expect(
      await screen.findByRole('button', { name: 'Remove Food filter' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: decemberChip })).toBeInTheDocument()
    expect(panelOf('Net Worth')).toHaveAttribute('hidden')
    expect(panelOf('New transaction')).not.toHaveAttribute('hidden')

    // Each chip is clearable on its own.
    fireEvent.click(screen.getByRole('button', { name: decemberChip }))
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { categoryId: 1 }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Remove Food filter' }))
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}))
  })

  it('a row on the Incomes side jumps the same way', async () => {
    await renderShell()
    await showPieMonth('2026-12')
    showIncomes()

    fireEvent.click(await screen.findByRole('button', { name: /Salary/ }))

    await expectTab('transactions')
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenCalled())
    expect(fetchTransactionsMock.mock.calls[0]).toEqual(['', { categoryId: 2, ...december }])
    expect(
      await screen.findByRole('button', { name: 'Remove Salary filter' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: decemberChip })).toBeInTheDocument()
  })

  it('the Uncategorized row jumps an already-mounted ledger: the first fetch after the jump carries Uncategorized, the Type of the side and the month, replacing an earlier jump', async () => {
    await renderShell()
    await showPieMonth('2026-12')
    // Mount the ledger through an earlier jump, on the Incomes side, so
    // there is a Category filter for this one to replace.
    showIncomes()
    fireEvent.click(await screen.findByRole('button', { name: /Salary/ }))
    await expectTab('transactions')
    await screen.findByRole('button', { name: 'Remove Salary filter' })

    fetchTransactionsMock.mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'Dashboard' }))
    await expectTab('dashboard')
    fireEvent.click(
      within(screen.getByRole('group', { name: 'Pie side' })).getByRole('button', {
        name: 'Expenses',
      }),
    )
    fireEvent.click(await screen.findByRole('button', { name: /Food/ }))
    await expectTab('transactions')
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        categoryId: 1,
        ...december,
      }),
    )

    fetchTransactionsMock.mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'Dashboard' }))
    await expectTab('dashboard')
    fireEvent.click(screen.getByRole('button', { name: /Uncategorized/ }))

    await expectTab('transactions')
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenCalled())
    // The first fetch after the jump is the jump's, nothing left over.
    expect(fetchTransactionsMock.mock.calls[0]).toEqual([
      '',
      { uncategorized: true, type: 'expense', ...december },
    ])
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(1)
    for (const chip of ['Remove Uncategorized filter', 'Remove Expense filter', decemberChip]) {
      expect(screen.getByRole('button', { name: chip })).toBeInTheDocument()
    }
    expect(
      screen.queryByRole('button', { name: 'Remove Food filter' }),
    ).not.toBeInTheDocument()

    // The Type chip clears on its own, like the other two.
    fireEvent.click(screen.getByRole('button', { name: 'Remove Expense filter' }))
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        uncategorized: true,
        ...december,
      }),
    )
  })

  it('a Category row jumps an already-mounted ledger: the first fetch after the jump carries the Category and the month', async () => {
    await renderShell()
    await showPieMonth('2026-12')
    // Mount the ledger the ordinary way, unfiltered, before any jump.
    fireEvent.click(screen.getByRole('button', { name: 'Transactions' }))
    await expectTab('transactions')
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenCalledWith('', {}))

    fetchTransactionsMock.mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'Dashboard' }))
    await expectTab('dashboard')
    fireEvent.click(screen.getByRole('button', { name: /Food/ }))

    await expectTab('transactions')
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenCalled())
    // The mounted ledger takes the jump in one fetch: the Category and the
    // month together, and no Type — the Category implies it.
    expect(fetchTransactionsMock.mock.calls[0]).toEqual(['', { categoryId: 1, ...december }])
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(1)
    expect(
      await screen.findByRole('button', { name: 'Remove Food filter' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: decemberChip })).toBeInTheDocument()
    expect(panelOf('Net Worth')).toHaveAttribute('hidden')
    expect(panelOf('New transaction')).not.toHaveAttribute('hidden')
  })

  it('the Uncategorized row on the Incomes side carries the Income type', async () => {
    await renderShell()
    await showPieMonth('2026-12')
    showIncomes()

    fireEvent.click(await screen.findByRole('button', { name: /Uncategorized/ }))

    await expectTab('transactions')
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenCalled())
    expect(fetchTransactionsMock.mock.calls[0]).toEqual([
      '',
      { uncategorized: true, type: 'income', ...december },
    ])
    expect(screen.getByRole('button', { name: 'Remove Income filter' })).toBeInTheDocument()
  })

  it('a later jump from the Categories screen carries no dates and clears the ones the dashboard jump left', async () => {
    await renderShell()
    await showPieMonth('2026-12')
    fireEvent.click(screen.getByRole('button', { name: /Uncategorized/ }))
    await expectTab('transactions')
    await screen.findByRole('button', { name: decemberChip })

    fetchTransactionsMock.mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'Categories' }))
    await expectTab('categories')
    fireEvent.click(await screen.findByRole('button', { name: /^Food/ }))

    await expectTab('transactions')
    // Exactly the Category, all time: no dates, no Type.
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenCalled())
    expect(fetchTransactionsMock.mock.calls[0]).toEqual(['', { categoryId: 1 }])
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('button', { name: 'Remove Food filter' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: decemberChip })).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Remove Expense filter' }),
    ).not.toBeInTheDocument()
  })

  it("the month is copied once: changing the pie's month afterwards leaves the ledger's filters alone", async () => {
    await renderShell()
    await showPieMonth('2026-12')
    fireEvent.click(screen.getByRole('button', { name: /Food/ }))
    await expectTab('transactions')
    await screen.findByRole('button', { name: decemberChip })

    // Back on the dashboard — an ordinary tab switch — the pie moves on.
    fetchTransactionsMock.mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'Dashboard' }))
    await expectTab('dashboard')
    await showPieMonth('2026-10')

    // The ledger did not refetch, and still shows December on return.
    fireEvent.click(screen.getByRole('button', { name: 'Transactions' }))
    await expectTab('transactions')
    expect(screen.getByRole('button', { name: decemberChip })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove Food filter' })).toBeInTheDocument()
    expect(fetchTransactionsMock).not.toHaveBeenCalled()

    // ...and the other way round: editing the ledger's dates does not
    // move the pie.
    fireEvent.click(screen.getByRole('button', { name: decemberChip }))
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { categoryId: 1 }),
    )
    expect(document.getElementById('pie-month')).toHaveValue('2026-10')
  })
})

describe('AppShell recurring ledger jump (ADR-0026)', () => {
  const createdAt = '2026-08-01T10:00:00Z'
  // One definition per side, so a card tap can jump from either.
  const costFixtures: RecurringCost[] = [
    {
      id: 11,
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
    },
  ]
  const incomeFixtures: RecurringIncome[] = [
    {
      id: 12,
      name: 'Salary',
      amount: '2100.00',
      interval_value: 1,
      interval_unit: 'months',
      start_date: '2026-09-01',
      next_due_date: '2026-09-01',
      next_unpaid_occurrence_date: '2026-09-01',
      backlog_count: 0,
      freeze_date: null,
      frozen: false,
      created_at: createdAt,
    },
  ]

  beforeEach(() => {
    fetchRecurringCostsMock.mockResolvedValue(costFixtures)
    fetchRecurringIncomesMock.mockResolvedValue(incomeFixtures)
  })

  it('a Recurring Cost card tap opens the Transactions tab filtered to that definition', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Recurring' }))
    await expectTab('recurring')

    // The card's main tap surface — never the ✎ Edit sibling.
    fireEvent.click(screen.getByRole('button', { name: /^Rent/ }))

    await expectTab('transactions')
    // The very first ledger fetch carries the jump's filter: no unfiltered
    // fetch first, and the chip line names the definition.
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', {
        recurringCostId: 11,
      }),
    )
    expect(
      screen.getByRole('button', { name: 'Remove Rent filter' }),
    ).toBeInTheDocument()
    expect(
      await screen.findByText('No transactions match these filters.'),
    ).toBeInTheDocument()
    expect(panelOf('New recurring cost')).toHaveAttribute('hidden')
    expect(panelOf('New transaction')).not.toHaveAttribute('hidden')
  })

  it('a Recurring Income card tap filters the ledger to that definition', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Recurring' }))
    await expectTab('recurring')
    fireEvent.click(screen.getByRole('button', { name: 'Incomes' }))
    await screen.findByRole('button', { name: 'New recurring income' })

    fireEvent.click(screen.getByRole('button', { name: /^Salary/ }))

    await expectTab('transactions')
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', {
        recurringIncomeId: 12,
      }),
    )
    expect(
      screen.getByRole('button', { name: 'Remove Salary filter' }),
    ).toBeInTheDocument()
  })

  it('a Transaction that pays two definitions is found from the card of each (issue #165)', async () => {
    // The Recurring screen's linked-Transactions view is the ledger its
    // cards jump to, filtered by the definition: one payment of Rent and
    // Gas is listed under both, whole.
    setRecurringSide('costs') // the case above left the Incomes side open
    const gas: RecurringCost = { ...costFixtures[0], id: 13, name: 'Gas' }
    fetchRecurringCostsMock.mockResolvedValue([...costFixtures, gas])
    fetchWalletsMock.mockResolvedValue([
      { id: 1, name: 'Bank', type: 'checking', balance: '0.00', frozen: false, created_at: createdAt },
    ])
    const bills = {
      id: 21,
      type: 'expense',
      amount: '200.00',
      date: '2026-09-02',
      wallet_id: 1,
      source_wallet_id: null,
      destination_wallet_id: null,
      category_id: null,
      links: [
        { id: 601, kind: 'cost', definition_id: 11, occurrence_date: '2026-09-01' },
        { id: 602, kind: 'cost', definition_id: 13, occurrence_date: '2026-09-01' },
      ],
      description: 'Bills',
      latitude: null,
      longitude: null,
      place_name: null,
      place_id: null,
      warning: false,
      created_at: createdAt,
    } as Transaction
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}) => ({
      items: filters.recurringCostId === 11 || filters.recurringCostId === 13 ? [bills] : [],
      next_cursor: null,
    }))
    await renderShell()

    for (const [name, id] of [['Rent', 11], ['Gas', 13]] as const) {
      fireEvent.click(screen.getByRole('button', { name: 'Recurring' }))
      await expectTab('recurring')
      fireEvent.click(await screen.findByRole('button', { name: new RegExp(`^${name}`) }))

      await expectTab('transactions')
      await waitFor(() =>
        expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { recurringCostId: id }),
      )
      expect(
        await screen.findByRole('button', { name: `Remove ${name} filter` }),
      ).toBeInTheDocument()
      const row = (await screen.findByText(/Bills/)).closest('li') as HTMLElement
      expect(within(row).getByText('Recurring: Rent, Gas')).toBeInTheDocument()
      expect(within(row).getByText(/200[.,]00/)).toBeInTheDocument()
    }
  })
})

describe('AppShell Locale (issue #114)', () => {
  beforeEach(() => {
    localStorage.setItem(TOKEN_KEY, 'test-token')
    fetchCurrentAccountMock.mockResolvedValue({
      id: 1,
      email: 'demo@budjetame.example',
      language: 'en',
    } satisfies Account)
  })

  afterEach(() => {
    localStorage.removeItem(TOKEN_KEY)
    setLocale('en')
  })

  /** The locale sync lives in App (issue #117), so these render the whole
   * app: the auth check resolves, the shell mounts, and App's locale
   * effect runs with the mocked Account language. */
  async function renderApp() {
    renderWithIntl(<App />)
    // The header email is locale-independent; the dashboard strings are
    // localized under `it`, so the tab's own marker is not reliable here.
    await screen.findByText('demo@budjetame.example')
  }

  it('auto-detects an Italian browser and saves the locale via the API once', async () => {
    // A first load with a stored 'en' locale and an Italian browser: the
    // app detects it, saves it, and switches display to it-IT.
    const languageSpy = vi.spyOn(navigator, 'language', 'get').mockReturnValue('it-IT')
    try {
      await renderApp()
      await waitFor(() =>
        expect(updateAccountLanguageMock).toHaveBeenCalledWith('test-token', 'it'),
      )
      expect(getLocale()).toBe('it')
    } finally {
      languageSpy.mockRestore()
    }
  })

  it('keeps en when the browser is not Italian', async () => {
    const languageSpy = vi.spyOn(navigator, 'language', 'get').mockReturnValue('en-GB')
    try {
      await renderApp()
      // No write: the stored en is correct.
      expect(updateAccountLanguageMock).not.toHaveBeenCalled()
      expect(getLocale()).toBe('en')
    } finally {
      languageSpy.mockRestore()
    }
  })

  it('uses the stored it locale as-is on subsequent loads', async () => {
    fetchAccountLanguageMock.mockResolvedValue('it')
    const languageSpy = vi.spyOn(navigator, 'language', 'get').mockReturnValue('en-US')
    try {
      await renderApp()
      await waitFor(() => expect(getLocale()).toBe('it'))
      // Stored it: never overwritten by an English browser.
      expect(updateAccountLanguageMock).not.toHaveBeenCalled()
    } finally {
      languageSpy.mockRestore()
    }
  })
})

describe('AppShell undo stack (ADR-0034)', () => {
  const createdAt = '2026-08-01T10:00:00Z'
  const frozenWallet = (id: number, name: string): Wallet => ({
    id,
    name,
    type: 'credit_card',
    balance: '0.00',
    frozen: true,
    created_at: createdAt,
  })
  const frozenCost = (id: number, name: string): RecurringCost => ({
    id,
    name,
    amount: '15.00',
    interval_value: 1,
    interval_unit: 'months',
    start_date: '2025-01-01',
    next_due_date: null,
    next_unpaid_occurrence_date: null,
    backlog_count: 0,
    frozen: true,
    freeze_date: '2026-11-01',
    created_at: createdAt,
  })
  const wallets = [
    { id: 1, name: 'Marco', type: 'contact' as const, balance: '10.00', frozen: false, created_at: createdAt },
    frozenWallet(3, 'Old Card'),
    frozenWallet(4, 'Older Card'),
  ]
  const costs = [frozenCost(7, 'Old Netflix'), frozenCost(8, 'Old Gym')]

  beforeEach(() => {
    // The Recurring tab remembers its last side for the session; these
    // cases delete Recurring Costs.
    setRecurringSide('costs')
    fetchWalletsMock.mockResolvedValue(wallets)
    fetchRecurringCostsMock.mockResolvedValue(costs)
    // Each delete answers with the row it removed — the Undo payload.
    deleteWalletMock.mockImplementation(async (_token, id) => wallets.find((w) => w.id === id)!)
    deleteRecurringCostMock.mockImplementation(async (_token, id) => costs.find((c) => c.id === id)!)
  })

  /** Delete a frozen Wallet from its modal on the Wallets tab. */
  async function deleteWalletFromTab(name: string, frozenCount: number) {
    fireEvent.click(screen.getByRole('button', { name: 'Wallets' }))
    await expectTab('wallets')
    const header = await screen.findByRole('button', {
      name: new RegExp(`Frozen wallets \\(${frozenCount}\\)`),
    })
    if (header.getAttribute('aria-expanded') === 'false') fireEvent.click(header)
    fireEvent.click(screen.getByRole('button', { name: `Edit ${name}` }))
    const dialog = await screen.findByRole('dialog', { name: 'Edit wallet' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete wallet' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  }

  /** Delete a frozen Recurring Cost from its modal on the Recurring tab. */
  async function deleteCostFromTab(name: string, frozenCount: number) {
    fireEvent.click(screen.getByRole('button', { name: 'Recurring' }))
    await expectTab('recurring')
    const header = await screen.findByRole('button', {
      name: new RegExp(`Frozen recurring costs \\(${frozenCount}\\)`),
    })
    if (header.getAttribute('aria-expanded') === 'false') fireEvent.click(header)
    fireEvent.click(screen.getByRole('button', { name: `Edit ${name}` }))
    const dialog = await screen.findByRole('dialog', { name: 'Edit recurring cost' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete recurring cost' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  }

  it('a toast pushed from one tab stays visible after switching tabs', async () => {
    await renderShell()
    await deleteWalletFromTab('Old Card', 2)
    expect(screen.getByRole('status')).toHaveTextContent('Wallet deleted · Old Card')

    fireEvent.click(screen.getByRole('button', { name: 'Dashboard' }))
    await expectTab('dashboard')

    expect(panelOf('New wallet')).toHaveAttribute('hidden')
    expect(screen.getByRole('status')).toHaveTextContent('Wallet deleted · Old Card')
    expect(screen.getByRole('button', { name: 'Undo' })).toBeInTheDocument()
  })

  it('three is the cap across kinds, newest on top', async () => {
    await renderShell()
    await deleteWalletFromTab('Old Card', 2)
    await deleteCostFromTab('Old Netflix', 2)
    await deleteCostFromTab('Old Gym', 1)
    expect(screen.getAllByRole('status')).toHaveLength(3)

    await deleteWalletFromTab('Older Card', 1)

    const toasts = screen.getAllByRole('status').map((toast) => toast.textContent ?? '')
    expect(toasts).toHaveLength(3)
    expect(toasts[0]).toContain('Wallet deleted · Older Card')
    expect(toasts[1]).toContain('Recurring cost deleted · Old Gym')
    expect(toasts[2]).toContain('Recurring cost deleted · Old Netflix')
    // The oldest opportunity (Old Card) retired.
    expect(screen.queryByText(/Old Card/)).not.toBeInTheDocument()
  })

  afterEach(() => {
    localStorage.removeItem(TOKEN_KEY)
  })

  it('a Restore clears the stack', async () => {
    // The restore flow reads the bearer token itself and does nothing
    // without one.
    localStorage.setItem(TOKEN_KEY, 'token')
    restoreBackupMock.mockResolvedValue({ status: 'ok' })
    await renderShell()
    await deleteWalletFromTab('Old Card', 2)
    expect(screen.getByRole('status')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Settings' }))
    const input = document.querySelector('input[type="file"]')
    if (!input) throw new Error('File input not found')
    fireEvent.change(input, { target: { files: [new File(['fake-content'], 'backup.xlsx')] } })
    fireEvent.click(screen.getByRole('button', { name: 'Restore from backup' }))

    await waitFor(() => expect(restoreBackupMock).toHaveBeenCalled())
    expect(await screen.findByText('Restore complete')).toBeInTheDocument()
    // The Restore's own "done" line is a status too; the toast is gone.
    expect(screen.queryByText(/Wallet deleted/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument()
  })
})

describe('AppShell Assistant (ADR-0035, issue #132)', () => {
  it('has no Assistant button without Assistant Settings', async () => {
    await renderShell()
    await waitFor(() => expect(fetchAssistantSettingsMock).toHaveBeenCalledWith(''))
    expect(screen.queryByRole('button', { name: 'Assistant' })).not.toBeInTheDocument()
  })

  it('shows the Assistant button on every tab when the Settings are configured', async () => {
    fetchAssistantSettingsMock.mockResolvedValue(CONFIGURED)
    await renderShell()
    expect(await screen.findByRole('button', { name: 'Assistant' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Recurring' }))
    await expectTab('recurring')
    expect(screen.getByRole('button', { name: 'Assistant' })).toBeInTheDocument()
  })

  it('hides the button right after the key is removed in Settings', async () => {
    fetchAssistantSettingsMock.mockResolvedValue(CONFIGURED)
    await renderShell()
    await screen.findByRole('button', { name: 'Assistant' })

    fireEvent.click(screen.getByRole('button', { name: 'Settings' }))
    await screen.findByRole('dialog', { name: 'Settings' })
    // The key is removed while Settings is open; the shell re-checks the
    // status as the modal closes.
    fetchAssistantSettingsMock.mockResolvedValue(NOT_CONFIGURED)
    fireEvent.click(screen.getByRole('button', { name: 'Close settings' }))

    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Assistant' })).not.toBeInTheDocument(),
    )
  })

  it('opens the Assistant modal, and closing it forgets the conversation', async () => {
    fetchAssistantSettingsMock.mockResolvedValue(CONFIGURED)
    sendAssistantTurnMock.mockResolvedValue({
      reply: 'Expense 30.00 € today: Food',
      transcript_tail: [
        { role: 'user', content: [{ type: 'text', text: '30 euro of food' }] },
        { role: 'assistant', content: [{ type: 'text', text: 'Expense 30.00 € today: Food' }] },
      ],
    })
    await renderShell()
    fireEvent.click(await screen.findByRole('button', { name: 'Assistant' }))
    const dialog = await screen.findByRole('dialog', { name: 'Assistant' })

    fireEvent.change(within(dialog).getByLabelText('Your sentence'), {
      target: { value: '30 euro of food' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Send' }))
    expect(await within(dialog).findByText('Expense 30.00 € today: Food')).toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Close the Assistant' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    // Reopened: the transcript lives in the modal only (ADR-0035).
    fireEvent.click(screen.getByRole('button', { name: 'Assistant' }))
    const reopened = await screen.findByRole('dialog', { name: 'Assistant' })
    expect(within(reopened).queryByText('Expense 30.00 € today: Food')).not.toBeInTheDocument()
    expect(within(reopened).queryByText('30 euro of food')).not.toBeInTheDocument()
  })

  it('a 409 from a turn closes the modal and hides the button', async () => {
    fetchAssistantSettingsMock.mockResolvedValue(CONFIGURED)
    sendAssistantTurnMock.mockRejectedValue(new ApiError('no settings', 409))
    await renderShell()
    fireEvent.click(await screen.findByRole('button', { name: 'Assistant' }))
    const dialog = await screen.findByRole('dialog', { name: 'Assistant' })

    fireEvent.change(within(dialog).getByLabelText('Your sentence'), {
      target: { value: '30 euro of food' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Send' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(screen.queryByRole('button', { name: 'Assistant' })).not.toBeInTheDocument()
  })

  it('is labelled in Italian for an Italian Account', async () => {
    fetchAssistantSettingsMock.mockResolvedValue(CONFIGURED)
    await renderShell('it')
    fireEvent.click(await screen.findByRole('button', { name: 'Assistente' }))
    const dialog = await screen.findByRole('dialog', { name: 'Assistente' })
    expect(within(dialog).getByRole('button', { name: 'Invia' })).toBeInTheDocument()
    expect(within(dialog).getByLabelText('La tua frase')).toBeInTheDocument()
  })
})

describe('AppShell live signal (issue #159)', () => {
  const openChangeStreamMock = vi.mocked(openChangeStream)
  const closeStream = vi.fn()

  beforeEach(() => {
    closeStream.mockClear()
    openChangeStreamMock.mockClear()
    openChangeStreamMock.mockReturnValue(closeStream)
    fetchCurrentAccountMock.mockResolvedValue({
      id: 1,
      email: 'demo@budjetame.example',
      language: 'en',
    } satisfies Account)
  })

  afterEach(() => {
    localStorage.removeItem(TOKEN_KEY)
    openChangeStreamMock.mockReturnValue(() => {})
  })

  it('does not open the stream while signed out', async () => {
    renderWithIntl(<App />)

    await screen.findByRole('button', { name: 'Sign in' })
    expect(openChangeStreamMock).not.toHaveBeenCalled()
  })

  it('opens one stream with the token once signed in, and closes it on sign out', async () => {
    localStorage.setItem(TOKEN_KEY, 'test-token')
    renderWithIntl(<App />)
    await screen.findByText('demo@budjetame.example')

    expect(openChangeStreamMock).toHaveBeenCalledTimes(1)
    expect(openChangeStreamMock).toHaveBeenCalledWith('test-token')
    expect(closeStream).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }))

    await screen.findByRole('button', { name: 'Sign in' })
    expect(closeStream).toHaveBeenCalledTimes(1)
    expect(openChangeStreamMock).toHaveBeenCalledTimes(1)
  })

  it('a signal re-fetches every mounted tab, like a local write', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Wallets' }))
    await expectTab('wallets')
    const dashboardReads = fetchDashboardSummaryMock.mock.calls.length
    const walletReads = fetchWalletsMock.mock.calls.length

    // What the stream does on a `changed` event (api/changeStream.ts).
    act(() => bumpDataVersion())

    await waitFor(() => {
      expect(fetchDashboardSummaryMock.mock.calls.length).toBeGreaterThan(dashboardReads)
      expect(fetchWalletsMock.mock.calls.length).toBeGreaterThan(walletReads)
    })
  })
})

describe('AppShell bottom nav and focus (WCAG 2.4.3, 4.1.2)', () => {
  it('names the nav and marks the active tab as the current page', async () => {
    await renderShell()
    const nav = screen.getByRole('navigation', { name: 'Main' })

    expect(within(nav).getByRole('button', { name: 'Dashboard' })).toHaveAttribute(
      'aria-current',
      'page',
    )
    expect(within(nav).getByRole('button', { name: 'Wallets' })).not.toHaveAttribute(
      'aria-current',
    )

    fireEvent.click(within(nav).getByRole('button', { name: 'Wallets' }))
    await expectTab('wallets')

    expect(within(nav).getByRole('button', { name: 'Wallets' })).toHaveAttribute(
      'aria-current',
      'page',
    )
    expect(within(nav).getByRole('button', { name: 'Dashboard' })).not.toHaveAttribute(
      'aria-current',
    )
  })

  it('names the nav in Italian', async () => {
    await renderShell('it')

    expect(screen.getByRole('navigation', { name: 'Principale' })).toBeInTheDocument()
  })

  it('a nav button activated from the keyboard keeps the focus', async () => {
    await renderShell()
    const wallets = screen.getByRole('button', { name: 'Wallets' })
    wallets.focus()

    fireEvent.click(wallets)
    await expectTab('wallets')

    expect(wallets).toHaveFocus()
  })

  it('a control focused inside the tab being left loses the focus, so nothing hidden holds it', async () => {
    await renderShell()
    fireEvent.click(screen.getByRole('button', { name: 'Wallets' }))
    await expectTab('wallets')
    const inPanel = screen.getByRole('button', { name: 'New wallet' })
    inPanel.focus()

    // A swipe: the tab changes without the focus moving to the nav.
    swipe(screen.getByRole('main'), { x: 400, y: 200 }, { x: 280, y: 205 })
    await expectTab('transactions')

    expect(inPanel).not.toHaveFocus()
    expect(document.body).toHaveFocus()
  })
})

describe('App document language (WCAG 3.1.1)', () => {
  beforeEach(() => {
    localStorage.setItem(TOKEN_KEY, 'test-token')
    fetchCurrentAccountMock.mockResolvedValue({
      id: 1,
      email: 'demo@budjetame.example',
      language: 'en',
    } satisfies Account)
  })

  afterEach(() => {
    localStorage.removeItem(TOKEN_KEY)
    setLocale('en')
    document.documentElement.lang = 'en'
  })

  it("follows the Account's stored Italian, whatever the browser says", async () => {
    fetchAccountLanguageMock.mockResolvedValue('it')
    const languageSpy = vi.spyOn(navigator, 'language', 'get').mockReturnValue('en-US')
    try {
      renderWithIntl(<App />)
      await screen.findByText('demo@budjetame.example')

      await waitFor(() => expect(document.documentElement).toHaveAttribute('lang', 'it'))
    } finally {
      languageSpy.mockRestore()
    }
  })

  it('is en for an English Account on an English browser', async () => {
    document.documentElement.lang = ''
    renderWithIntl(<App />)
    await screen.findByText('demo@budjetame.example')

    await waitFor(() => expect(fetchAccountLanguageMock).toHaveBeenCalled())
    expect(document.documentElement).toHaveAttribute('lang', 'en')
  })

  it('shows the sign-in screen in Italian, and says so, on an Italian browser', async () => {
    localStorage.removeItem(TOKEN_KEY)
    const languageSpy = vi.spyOn(navigator, 'language', 'get').mockReturnValue('it-IT')
    try {
      renderWithIntl(<App />)

      expect(await screen.findByRole('button', { name: 'Accedi' })).toBeInTheDocument()
      expect(document.documentElement).toHaveAttribute('lang', 'it')
    } finally {
      languageSpy.mockRestore()
    }
  })
})
