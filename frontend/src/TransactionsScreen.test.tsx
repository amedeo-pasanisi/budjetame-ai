/** Transactions tab paging and filters (issues #31/#33): the first page
 * renders, the sentinel at the bottom loads the next page
 * (IntersectionObserver), pages accumulate without duplicates, any write
 * resets the list to the first page, and the merged History filters bar
 * (toggle, Frozen Wallet dropdown, refetch-on-filter) works. The tab's
 * chrome (issue #92) — toolbar row, filter chips with per-filter ✕, panel
 * footer — lives here too. The API client
 * and the map picker are mocked; the real form is driven like a user would
 * (click, type, submit) for the reset-on-write path. */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { useState } from 'react'

import type { LedgerFilterRequest } from './App'
import { renderWithIntl } from './test/renderWithIntl'

import { TransactionsScreen } from './TransactionsScreen'
import { useImportDraft } from './importDraft'
import type {
  Category,
  RecurringCost,
  RecurringIncome,
  Transaction,
  TransactionPage,
  Wallet,
} from './api'

vi.mock('./api', () => {
  class ApiError extends Error {
    status: number

    constructor(message: string, status: number) {
      super(message)
      this.status = status
    }
  }
  return {
    ApiError,
    TOKEN_KEY: 'budjetame.token',
    PAGE_LIMIT: 50,
    apiErrorMessage: (error: unknown, conflict: string, fallback: string) =>
      error instanceof ApiError
        ? error.status === 409
          ? conflict
          : fallback
        : fallback,
    formatEuros: (value: string) => `€${value}`,
    formatLedgerDate: (value: string) => value,
    fetchWallets: vi.fn(),
    fetchCategories: vi.fn(),
    fetchRecurringCosts: vi.fn(),
    fetchRecurringIncomes: vi.fn(),
    fetchTransactions: vi.fn(),
    // The pinned Drafts (ADR-0036): an auxiliary fetch on every reload;
    // none in this suite, so it resolves empty by default.
    fetchDraftTransactions: vi.fn(async () => []),
    discardDraftTransaction: vi.fn(),
    approveDraftTransaction: vi.fn(),
    createTransaction: vi.fn(),
    updateTransaction: vi.fn(),
    deleteTransaction: vi.fn(),
    exportTransactions: vi.fn(),
    createCategory: vi.fn(),
    createWallet: vi.fn(),
    createRecurringCost: vi.fn(),
    createRecurringIncome: vi.fn(),
  }
})

// The map picker is a separate seam (issue #27); this test is about paging.
vi.mock('./MapPicker', () => ({
  MapPicker: () => null,
}))

import {
  ApiError,
  createCategory,
  createRecurringCost,
  createRecurringIncome,
  createTransaction,
  createWallet,
  deleteTransaction,
  exportTransactions,
  fetchCategories,
  fetchRecurringCosts,
  fetchRecurringIncomes,
  fetchTransactions,
  fetchWallets,
  updateTransaction,
} from './api'
import { SENTINEL_VALUE } from './EntitySelect'

/** jsdom has no IntersectionObserver; a fake records instances so a test can
 * simulate the sentinel entering the viewport. */
class FakeIntersectionObserver {
  static instances: FakeIntersectionObserver[] = []

  private readonly callback: IntersectionObserverCallback

  constructor(callback: IntersectionObserverCallback) {
    this.callback = callback
    FakeIntersectionObserver.instances.push(this)
  }

  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}

  /** Simulate the sentinel becoming visible. */
  enter(): void {
    this.callback(
      [{ isIntersecting: true } as IntersectionObserverEntry],
      this as unknown as IntersectionObserver,
    )
  }
}

// The sentinel's observer is created in a passive effect that React can
// flush after the test's afterEach has run (its scheduler defers effect
// flushes to a macrotask). Stubbing and un-stubbing per test left a gap
// where a late flush ran with the global restored to undefined — the flaky
// "IntersectionObserver is not defined" from a passing test's teardown.
// jsdom has no real IntersectionObserver and nothing in this file needs
// the global to be absent, so the fake is installed for the whole file and
// never uninstalled; each test still starts with an empty instance list.
beforeAll(() => {
  vi.stubGlobal('IntersectionObserver', FakeIntersectionObserver)
})

/** The sentinel's observer is created in a passive effect that React can
 * flush after the visible commit (its scheduler defers effect flushes to a
 * macrotask), so it may not exist right after the rows render. Wait for the
 * fake to record the current mount's observer, then simulate the sentinel
 * entering the viewport. */
async function enterSentinel(): Promise<void> {
  await waitFor(() => {
    expect(FakeIntersectionObserver.instances.length).toBeGreaterThan(0)
  })
  act(() => FakeIntersectionObserver.instances.at(-1)!.enter())
}

/** The Import Draft lives in the app shell (issue #43); the screen takes its
 * controller as a prop. This harness owns a controller the way the shell
 * would — these tests never exercise the import flow, so it stays closed.
 *
 * The pending ledger jump (issue #90) is shell state too: the harness holds
 * it in local state, hands it to the screen with a consume callback, and
 * exposes `sendLedgerRequest` — the AppShell `requestLedgerFilter`
 * equivalent — for tests to fire a jump the way a Wallet/Category row will. */
let sendLedgerRequest: (request: LedgerFilterRequest) => void = () => {}

function Harness({
  initialRequest = null,
  onConsumed,
}: {
  /** A ledger jump pending when the screen first mounts — the
   * first-visit-via-jump case (issue #90). */
  initialRequest?: LedgerFilterRequest | null
  /** Observe the consume side of the jump, once per applied request. */
  onConsumed?: () => void
} = {}) {
  const controller = useImportDraft()
  const [pending, setPending] = useState<LedgerFilterRequest | null>(initialRequest)
  sendLedgerRequest = (request: LedgerFilterRequest) => setPending(request)
  return (
    <TransactionsScreen
      importState={controller}
      pendingLedgerRequest={pending}
      onConsumeLedgerRequest={() => {
        setPending(null)
        onConsumed?.()
      }}
    />
  )
}

const wallet: Wallet = {
  id: 1,
  name: 'Cash',
  type: 'cash',
  balance: '100.00',
  frozen: false,
  created_at: '2026-01-01T00:00:00Z',
}

const frozenWallet: Wallet = {
  id: 2,
  name: 'Old Card',
  type: 'credit_card',
  balance: '0.00',
  frozen: true,
  created_at: '2026-01-01T00:00:00Z',
}

// A Contact Wallet (ADR-0017): an Expense may record consumption the
// contact paid for on it, so the Expense Wallet select lists it — but the
// Income select never does, and inline creation from the Expense form must
// allow the Contact type (from the Income form it must not).
const marcoWallet: Wallet = {
  id: 4,
  name: 'Marco',
  type: 'contact',
  balance: '0.00',
  frozen: false,
  created_at: '2026-01-01T00:00:00Z',
}

const foodCategory: Category = {
  id: 1,
  name: 'Food',
  type: 'expense',
  icon: null,
  color: '#000000',
  created_at: '2026-01-01T00:00:00Z',
}

const salaryCategory: Category = {
  id: 2,
  name: 'Salary',
  type: 'income',
  icon: null,
  color: '#000000',
  created_at: '2026-01-01T00:00:00Z',
}

const groceryCategory: Category = {
  id: 5,
  name: 'Groceries',
  type: 'expense',
  icon: null,
  color: '#ef4444',
  created_at: '2026-01-01T00:00:00Z',
}

const freelanceCategory: Category = {
  id: 6,
  name: 'Freelance',
  type: 'income',
  icon: null,
  color: '#ef4444',
  created_at: '2026-01-01T00:00:00Z',
}

const baseTransaction: Transaction = {
  id: 1,
  type: 'expense',
  amount: '4.50',
  date: '2026-08-01',
  wallet_id: 1,
  source_wallet_id: null,
  destination_wallet_id: null,
  category_id: null,
  links: [],
  description: null,
  latitude: null,
  longitude: null,
  place_name: null,
  place_id: null,
  warning: false,
  created_at: '2026-08-01T10:00:00Z',
}

const coffee = { ...baseTransaction, id: 1, description: 'Coffee' }
const rent = { ...baseTransaction, id: 2, description: 'Rent', amount: '600.00' }
const newCoffee = { ...coffee, id: 3, description: 'New coffee', amount: '5.00' }
// An Income Transaction for the edit-mode sentinel coverage: the Category
// sentinel must ride the Income form too, with Income locked (ADR-0013).
const salary = { ...baseTransaction, id: 7, type: 'income', description: 'Salary' } as Transaction

// A Recurring Cost for the inline-creation coverage (issue #73): a fresh
// definition with no start date is due today, so its oldest Unpaid
// Occurrence — what a new linked Expense pays — is today.
const rentCost: RecurringCost = {
  id: 11,
  name: 'Rent',
  amount: '850.00',
  interval_value: 1,
  interval_unit: 'months',
  start_date: '2026-09-01',
  next_due_date: '2026-08-01',
  next_unpaid_occurrence_date: '2026-08-01',
  backlog_count: 0,
  freeze_date: null,
  frozen: false,
  created_at: '2026-08-01T10:00:00Z'
}

// The Recurring Income mirror (issue #73): same shape, income side.
const salaryIncome: RecurringIncome = {
  id: 12,
  name: 'Salary',
  amount: '2100.00',
  interval_value: 1,
  interval_unit: 'months',
  start_date: '2026-09-01',
  next_due_date: '2026-08-01',
  next_unpaid_occurrence_date: '2026-08-01',
  backlog_count: 0,
  freeze_date: null,
  frozen: false,
  created_at: '2026-08-01T10:00:00Z'
}

const page1: TransactionPage = { items: [coffee], next_cursor: 'c1' }
const page2: TransactionPage = { items: [rent], next_cursor: null }

const fetchTransactionsMock = vi.mocked(fetchTransactions)
const fetchWalletsMock = vi.mocked(fetchWallets)
const fetchCategoriesMock = vi.mocked(fetchCategories)
const fetchRecurringCostsMock = vi.mocked(fetchRecurringCosts)
const fetchRecurringIncomesMock = vi.mocked(fetchRecurringIncomes)
const createTransactionMock = vi.mocked(createTransaction)
const updateTransactionMock = vi.mocked(updateTransaction)
const deleteTransactionMock = vi.mocked(deleteTransaction)
const createCategoryMock = vi.mocked(createCategory)
const createWalletMock = vi.mocked(createWallet)
const createRecurringCostMock = vi.mocked(createRecurringCost)
const createRecurringIncomeMock = vi.mocked(createRecurringIncome)
const exportTransactionsMock = vi.mocked(exportTransactions)

beforeEach(() => {
  FakeIntersectionObserver.instances = []
  fetchWalletsMock.mockResolvedValue([wallet])
  fetchCategoriesMock.mockResolvedValue([])
  fetchRecurringCostsMock.mockResolvedValue([])
  fetchRecurringIncomesMock.mockResolvedValue([])
  fetchTransactionsMock.mockImplementation(async (_token, _filters, _limit, cursor) =>
    cursor === 'c1' ? page2 : page1,
  )
  createTransactionMock.mockResolvedValue(newCoffee)
  updateTransactionMock.mockResolvedValue(newCoffee)
  createCategoryMock.mockResolvedValue(groceryCategory)
  createWalletMock.mockResolvedValue({
    id: 7,
    name: 'Revolut',
    type: 'checking',
    balance: '0.00',
    frozen: false,
    created_at: '2026-01-01T00:00:00Z',
  })
  createRecurringCostMock.mockResolvedValue(rentCost)
  createRecurringIncomeMock.mockResolvedValue(salaryIncome)
  deleteTransactionMock.mockResolvedValue({ warning: false })
  exportTransactionsMock.mockResolvedValue({
    blob: new Blob(['xlsx']),
    filename: 'budjetame-2026-08-23.xlsx',
  })
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('TransactionsScreen row title (description-led)', () => {
  it('leads with the Category, then the Description, and keeps the type word as the fallback', async () => {
    fetchCategoriesMock.mockResolvedValue([foodCategory])
    fetchTransactionsMock.mockImplementation(async () => ({
      items: [{ ...coffee, category_id: 1 }, { ...baseTransaction, id: 2 }],
      next_cursor: null,
    }))
    renderWithIntl(<Harness />)

    // Category leads, the whole Description follows on the bold line.
    expect(await screen.findByText('Food · Coffee')).toBeInTheDocument()
    // Neither Category nor Description: the type word survives.
    expect(await screen.findByText('Expense')).toBeInTheDocument()
    // The Description no longer repeats in the subtitle line.
    expect(screen.getAllByText(/Coffee/)).toHaveLength(1)
  })
})

describe('TransactionsScreen row location pin (issue #91)', () => {
  it('reads `📍 <place_name>` after the wallet label when the Transaction carries a Place', async () => {
    fetchTransactionsMock.mockImplementation(async () => ({
      items: [
        {
          ...coffee,
          latitude: '41.9028',
          longitude: '12.4964',
          place_name: 'Esselunga',
          place_id: 'ChIJN1t_tDeuEmsRUsoyG83frY4',
        },
      ],
      next_cursor: null,
    }))
    renderWithIntl(<Harness />)

    // The pin reads the Place name instead of standing bare.
    expect(await screen.findByText('2026-08-01 · Cash · 📍 Esselunga')).toBeInTheDocument()
  })

  it('keeps the bare pin for a coordinates-only Transaction (GPS/Leaflet/import)', async () => {
    fetchTransactionsMock.mockImplementation(async () => ({
      items: [{ ...coffee, latitude: '41.9028', longitude: '12.4964' }],
      next_cursor: null,
    }))
    renderWithIntl(<Harness />)

    // No Place: the subtitle keeps the bare pin (the Place is cleared
    // together with the coordinates when the Location is not a Place).
    expect(await screen.findByText('2026-08-01 · Cash · 📍')).toBeInTheDocument()
  })

  it('shows neither pin nor Place when the Transaction has no location', async () => {
    renderWithIntl(<Harness />)

    expect(await screen.findByText('2026-08-01 · Cash')).toBeInTheDocument()
    expect(screen.queryByText('📍')).not.toBeInTheDocument()
  })
})

describe('TransactionsScreen infinite scroll', () => {
  it('renders the first page of the ledger', async () => {
    renderWithIntl(<Harness />)

    expect(await screen.findByText(/Coffee/)).toBeInTheDocument()
    expect(fetchTransactionsMock).toHaveBeenCalledWith('', {})
  })

  it('loads the next page when the sentinel enters the viewport, without duplicates', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    await enterSentinel()

    expect(await screen.findByText(/Rent/)).toBeInTheDocument()
    expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}, 50, 'c1')
    // Both pages are present, each row exactly once.
    expect(screen.getAllByRole('listitem')).toHaveLength(2)
    expect(screen.getAllByText(/Coffee/)).toHaveLength(1)
    expect(screen.getAllByText(/Rent/)).toHaveLength(1)
  })

  it('does not fetch further pages once the last page is reached', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    await enterSentinel()
    await screen.findByText(/Rent/)

    const callsAfterLastPage = fetchTransactionsMock.mock.calls.length
    // The sentinel is gone (next_cursor is null), so nothing can re-trigger.
    act(() => {
      for (const observer of FakeIntersectionObserver.instances) observer.enter()
    })
    expect(fetchTransactionsMock.mock.calls.length).toBe(callsAfterLastPage)
  })

  it('resets to the first page after saving a transaction', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)
    await enterSentinel()
    await screen.findByText(/Rent/)

    // Save a new transaction through the real modal.
    fireEvent.click(screen.getByRole('button', { name: 'New transaction' }))
    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '5.00' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))
    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())

    // The list reloads from the first page: the accumulated page 2 is gone
    // (the reload call carries no cursor).
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}))
    expect(await screen.findByText(/Coffee/)).toBeInTheDocument()
    expect(screen.queryByText(/Rent/)).not.toBeInTheDocument()
    expect(screen.getAllByRole('listitem')).toHaveLength(1)
  })
})

describe('TransactionsScreen merged filters (issue #33)', () => {
  it('keeps the filter bar closed by default and toggles it', async () => {
    renderWithIntl(<Harness />)

    const toggle = await screen.findByRole('button', { name: /filters/i })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByLabelText('Wallet')).not.toBeInTheDocument()

    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(await screen.findByLabelText('Wallet')).toBeInTheDocument()
    expect(screen.getByLabelText('From')).toBeInTheDocument()
    expect(screen.getByLabelText('To')).toBeInTheDocument()
    expect(screen.getByLabelText('Category')).toBeInTheDocument()
  })

  it('lists active and Frozen Wallets in the Wallet dropdown, marked and with balances', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, frozenWallet])
    renderWithIntl(<Harness />)

    fireEvent.click(await screen.findByRole('button', { name: /filters/i }))
    const select = await screen.findByLabelText('Wallet')
    const options = Array.from(select.querySelectorAll('option')).map(
      (option) => option.textContent,
    )
    expect(options).toEqual([
      'All wallets',
      'Cash (€100.00)',
      'Old Card · Frozen (€0.00)',
    ])
    // Frozen Wallets are fetched explicitly so the dropdown can offer them.
    expect(fetchWalletsMock).toHaveBeenCalledWith('', true)
  })

  it('selecting a Frozen Wallet shows the read-only banner and refetches the first page with the filter applied', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, frozenWallet])
    const frozenLunch = { ...baseTransaction, id: 4, wallet_id: 2, description: 'Frozen lunch' }
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}) =>
      filters.walletId === 2 ? { items: [frozenLunch], next_cursor: null } : page1,
    )
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    fireEvent.change(await screen.findByLabelText('Wallet'), { target: { value: '2' } })

    expect(
      await screen.findByText('This wallet is frozen — its history is viewable but read-only.'),
    ).toBeInTheDocument()
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { walletId: 2 }),
    )
    // First page reset: the unfiltered row is gone, the filtered one shown.
    expect(await screen.findByText(/Frozen lunch/)).toBeInTheDocument()
    expect(screen.queryByText(/Coffee/)).not.toBeInTheDocument()
  })

  it('changing a date filter refetches with it and shows the filtered empty state', async () => {
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}) =>
      filters.fromDate === '2026-01-01' ? { items: [], next_cursor: null } : page1,
    )
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    fireEvent.change(await screen.findByLabelText('From'), { target: { value: '2026-01-01' } })

    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { fromDate: '2026-01-01' }),
    )
    expect(
      await screen.findByText('No transactions match these filters.'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Coffee/)).not.toBeInTheDocument()
  })

  it('resets filters when the screen unmounts (a tab switch)', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, frozenWallet])
    const { unmount } = renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)
    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    fireEvent.change(await screen.findByLabelText('Wallet'), { target: { value: '2' } })
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { walletId: 2 }),
    )

    unmount()
    fetchTransactionsMock.mockClear()
    renderWithIntl(<Harness />)

    await screen.findByText(/Coffee/)
    // Fresh mount: bar closed, no wallet selected, unfiltered first page.
    expect(screen.getByRole('button', { name: /filters/i })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
    expect(screen.queryByLabelText('Wallet')).not.toBeInTheDocument()
    expect(fetchTransactionsMock).toHaveBeenCalledWith('', {})
  })
})

describe('TransactionsScreen search (issue #54)', () => {
  const typeSearch = async (value: string) => {
    fireEvent.change(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
      { target: { value } },
    )
  }

  /** Fake timers scoped to setTimeout/clearTimeout only, so promises and
   * React's scheduler keep running normally. */
  const debounce = async () => {
    act(() => {
      vi.advanceTimersByTime(300)
    })
  }

  const withFakeTimers = () => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })

  it('renders the toolbar row under the header: search with the Filters toggle to its right', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const search = screen.getByRole('searchbox', { name: 'Search transactions' })
    const toggle = screen.getByRole('button', { name: 'Filters ▸' })
    const header = screen.getByRole('heading', { name: 'Transactions' })
    const list = screen.getByRole('list')
    expect(
      header.compareDocumentPosition(search) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    expect(
      search.compareDocumentPosition(toggle) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    expect(
      search.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
  })

  it('hides the whole toolbar row when the ledger is truly empty', async () => {
    fetchTransactionsMock.mockImplementation(async () => ({
      items: [],
      next_cursor: null,
    }))
    renderWithIntl(<Harness />)

    expect(await screen.findByText('Nothing here yet.')).toBeInTheDocument()
    // Search AND the Filters toggle disappear together: with nothing to
    // search or filter there is no toolbar row at all (issue #92).
    expect(
      screen.queryByRole('searchbox', { name: 'Search transactions' }),
    ).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Filters ▸' })).not.toBeInTheDocument()
  })

  it('debounces typing into a first-page refetch with q', async () => {
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}) =>
      filters.q === 'caffe'
        ? { items: [newCoffee], next_cursor: null }
        : page1,
    )
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    withFakeTimers()
    await typeSearch('caf')
    await typeSearch('caffe')
    // Two keystrokes, one debounce window: nothing refetches yet.
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(1)
    await debounce()
    vi.useRealTimers()

    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { q: 'caffe' }),
    )
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(2)
    expect(await screen.findByText(/New coffee/)).toBeInTheDocument()
    expect(screen.queryByText(/Coffee/)).not.toBeInTheDocument()
  })

  it('keeps loading further pages within the search results', async () => {
    const secondCoffee = { ...baseTransaction, id: 6, description: 'Coffee two' }
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}, _limit, cursor) => {
      if (filters.q !== 'coffee') {
        return page1
      }
      return cursor === 'c1'
        ? { items: [secondCoffee], next_cursor: null }
        : { items: [coffee], next_cursor: 'c1' }
    })
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    withFakeTimers()
    await typeSearch('coffee')
    await debounce()
    vi.useRealTimers()
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { q: 'coffee' }),
    )

    await enterSentinel()

    expect(await screen.findByText(/Coffee two/)).toBeInTheDocument()
    // The next page is fetched with the search applied alongside the cursor.
    expect(fetchTransactionsMock).toHaveBeenLastCalledWith(
      '',
      { q: 'coffee' },
      50,
      'c1',
    )
    // Both pages of the search results are listed; nothing outside the
    // search leaks in (the unfiltered page-2 row is "Rent").
    expect(screen.getAllByRole('listitem')).toHaveLength(2)
    expect(screen.queryByText(/Rent/)).not.toBeInTheDocument()
  })

  it('shows the no-match message when nothing matches', async () => {
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}) =>
      filters.q === 'zzz' ? { items: [], next_cursor: null } : page1,
    )
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    withFakeTimers()
    await typeSearch('zzz')
    await debounce()
    vi.useRealTimers()

    expect(
      await screen.findByText('No transactions match your search.'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Coffee/)).not.toBeInTheDocument()
  })

  it('combines with the Filters bar and clearing restores the full list', async () => {
    const frozenCoffee = {
      ...baseTransaction,
      id: 4,
      wallet_id: 2,
      description: 'Frozen coffee',
    }
    const frozenLunch = {
      ...baseTransaction,
      id: 5,
      wallet_id: 2,
      description: 'Frozen lunch',
    }
    fetchWalletsMock.mockResolvedValue([wallet, frozenWallet])
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}) => {
      if (filters.walletId === 2 && filters.q === 'coffee') {
        return { items: [frozenCoffee], next_cursor: null }
      }
      if (filters.walletId === 2) {
        return { items: [frozenLunch], next_cursor: null }
      }
      return page1
    })
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    fireEvent.change(await screen.findByLabelText('Wallet'), { target: { value: '2' } })
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { walletId: 2 }),
    )
    await screen.findByText(/Frozen lunch/)

    // Searching narrows the already-filtered list: both travel together.
    withFakeTimers()
    await typeSearch('coffee')
    await debounce()
    vi.useRealTimers()

    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        walletId: 2,
        q: 'coffee',
      }),
    )
    expect(await screen.findByText(/Frozen coffee/)).toBeInTheDocument()
    expect(screen.queryByText(/Frozen lunch/)).not.toBeInTheDocument()

    // Clearing the search restores the filtered list, not the whole ledger.
    withFakeTimers()
    await typeSearch('')
    await debounce()
    vi.useRealTimers()

    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { walletId: 2 }),
    )
    expect(await screen.findByText(/Frozen lunch/)).toBeInTheDocument()

    // Clearing the filter restores the full ledger.
    fireEvent.change(screen.getByLabelText('Wallet'), { target: { value: '' } })
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}),
    )
    expect(await screen.findByText(/Coffee/)).toBeInTheDocument()
  })

  it('filters by a chosen recurring definition (issue #86)', async () => {
    // A linked Expense and a linked Income, so picking the Rent cost shows
    // only its rows and picking the Salary income only its own. The
    // select's options come from the link picker's fetches, which the
    // test drives like the screen's reload does.
    const linkedRent = {
      ...baseTransaction,
      id: 8,
      description: 'Linked rent',
      links: [{ id: 501, kind: 'cost', definition_id: 11, occurrence_date: '2026-08-01' }],
    } as Transaction
    const linkedSalary = {
      ...baseTransaction,
      id: 9,
      type: 'income',
      description: 'Linked salary',
      links: [{ id: 502, kind: 'income', definition_id: 12, occurrence_date: '2026-08-01' }],
    } as Transaction
    fetchRecurringCostsMock.mockResolvedValue([rentCost])
    fetchRecurringIncomesMock.mockResolvedValue([salaryIncome])
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}) => {
      if (filters.recurringCostId === 11) {
        return { items: [linkedRent], next_cursor: null }
      }
      if (filters.recurringIncomeId === 12) {
        return { items: [linkedSalary], next_cursor: null }
      }
      return page1
    })
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    const recurring = await screen.findByLabelText('Recurring')
    // Both created definitions are offered, grouped by kind.
    expect(within(recurring).getByRole('option', { name: 'Rent' })).toBeInTheDocument()
    expect(within(recurring).getByRole('option', { name: 'Salary' })).toBeInTheDocument()

    // Picking the Rent cost sends recurring_cost_id and lists only its rows.
    fireEvent.change(recurring, { target: { value: 'cost:11' } })
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { recurringCostId: 11 }),
    )
    expect(await screen.findByText(/Linked rent/)).toBeInTheDocument()
    expect(screen.queryByText(/Coffee/)).not.toBeInTheDocument()

    // Picking the Salary income sends recurring_income_id instead.
    fireEvent.change(recurring, { target: { value: 'income:12' } })
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        recurringIncomeId: 12,
      }),
    )
    expect(await screen.findByText(/Linked salary/)).toBeInTheDocument()
    expect(screen.queryByText(/Linked rent/)).not.toBeInTheDocument()

    // Clearing restores the full ledger.
    fireEvent.change(recurring, { target: { value: '' } })
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}),
    )
    expect(await screen.findByText(/Coffee/)).toBeInTheDocument()
  })

  it('resets the search when the screen unmounts (a tab switch)', async () => {
    const { unmount } = renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)
    withFakeTimers()
    await typeSearch('coffee')
    await debounce()
    vi.useRealTimers()
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { q: 'coffee' }),
    )

    unmount()
    fetchTransactionsMock.mockClear()
    renderWithIntl(<Harness />)

    await screen.findByText(/Coffee/)
    expect(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
    ).toHaveValue('')
    expect(fetchTransactionsMock).toHaveBeenCalledWith('', {})
  })

  it('refreshes with the search applied after saving a transaction', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)
    withFakeTimers()
    await typeSearch('coffee')
    await debounce()
    vi.useRealTimers()
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { q: 'coffee' }),
    )

    fireEvent.click(screen.getByRole('button', { name: 'New transaction' }))
    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '5.00' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))
    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())

    // The post-write refresh carries the search, so the list never goes stale.
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { q: 'coffee' }),
    )
  })

  it('refreshes with the search applied after deleting a transaction', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)
    withFakeTimers()
    await typeSearch('coffee')
    await debounce()
    vi.useRealTimers()
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { q: 'coffee' }),
    )

    fireEvent.click(screen.getByText('Coffee'))
    fireEvent.click(await screen.findByRole('button', { name: 'Delete transaction' }))
    await waitFor(() => expect(deleteTransactionMock).toHaveBeenCalled())

    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { q: 'coffee' }),
    )
  })
})

describe('TransactionsScreen inline category creation (ADR-0013)', () => {
  const openCreateForm = async () => {
    fireEvent.click(screen.getByRole('button', { name: 'New transaction' }))
    return await screen.findByRole('dialog', { name: 'New transaction' })
  }

  /** The Category select's options, in order. */
  const categoryOptions = (dialog: HTMLElement) =>
    Array.from(
      within(dialog)
        .getByLabelText('Category')
        .querySelectorAll('option'),
    ).map((option) => option.textContent)

  it('shows the sentinel as the last option, after None, in create and edit modes, for Expense and Income', async () => {
    fetchCategoriesMock.mockResolvedValue([foodCategory, salaryCategory])
    fetchTransactionsMock.mockImplementation(async () => ({
      items: [coffee, salary],
      next_cursor: null,
    }))
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    // Create mode, Expense (the default type): the sentinel sits last.
    const dialog = await openCreateForm()
    expect(categoryOptions(dialog)).toEqual(['None', 'Food', '＋ Add category…'])

    // Switching to Income filters to income Categories; the sentinel stays last.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Income' }))
    expect(categoryOptions(dialog)).toEqual(['None', 'Salary', '＋ Add category…'])
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    // Edit mode carries the same sentinel, for both kinds of Transaction.
    fireEvent.click(screen.getByText('Coffee'))
    let editDialog = await screen.findByRole('dialog', { name: 'Edit transaction' })
    expect(categoryOptions(editDialog)).toEqual(['None', 'Food', '＋ Add category…'])
    fireEvent.click(within(editDialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    fireEvent.click(screen.getByText('Salary'))
    editDialog = await screen.findByRole('dialog', { name: 'Edit transaction' })
    expect(categoryOptions(editDialog)).toEqual(['None', 'Salary', '＋ Add category…'])
  })

  it('picking the sentinel opens the New category modal locked to the current type and reverts the dropdown', async () => {
    fetchCategoriesMock.mockResolvedValue([foodCategory, salaryCategory])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    const categorySelect = within(dialog).getByLabelText('Category')
    // A real selection first, so the revert is observable.
    fireEvent.change(categorySelect, { target: { value: '1' } })
    expect(categorySelect).toHaveValue('1')

    // Expense (the default): the Type selector is hidden and the type fixed.
    fireEvent.change(categorySelect, { target: { value: SENTINEL_VALUE } })
    let categoryDialog = await screen.findByRole('dialog', { name: 'New category' })
    expect(within(categoryDialog).queryByLabelText('Type')).not.toBeInTheDocument()
    expect(
      within(categoryDialog).getByText('Expense · fixed for this form'),
    ).toBeInTheDocument()
    // The dropdown reverted to its previous value; the outer draft is intact.
    expect(categorySelect).toHaveValue('1')
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('')

    // The lock follows the type: switch to Income and re-pick.
    fireEvent.click(within(categoryDialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'New category' })).not.toBeInTheDocument(),
    )
    fireEvent.click(within(dialog).getByRole('button', { name: 'Income' }))
    fireEvent.change(categorySelect, { target: { value: SENTINEL_VALUE } })
    categoryDialog = await screen.findByRole('dialog', { name: 'New category' })
    expect(
      within(categoryDialog).getByText('Income · fixed for this form'),
    ).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('')
  })

  it('the full flow — sentinel, create, auto-select, submit — carries the new category id', async () => {
    fetchCategoriesMock.mockResolvedValue([foodCategory])
    createCategoryMock.mockResolvedValue(groceryCategory)
    createTransactionMock.mockResolvedValue({ ...newCoffee, category_id: 5 })
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    fireEvent.change(within(dialog).getByLabelText('Amount (€)'), {
      target: { value: '12.50' },
    })

    const categorySelect = within(dialog).getByLabelText('Category')
    fireEvent.change(categorySelect, { target: { value: SENTINEL_VALUE } })
    const categoryDialog = await screen.findByRole('dialog', { name: 'New category' })
    fireEvent.change(within(categoryDialog).getByLabelText('Name'), {
      target: { value: 'Groceries' },
    })
    fireEvent.click(within(categoryDialog).getByRole('button', { name: 'Create category' }))

    // The Category is created with the locked Expense type.
    await waitFor(() =>
      expect(createCategoryMock).toHaveBeenCalledWith('', {
        name: 'Groceries',
        type: 'expense',
        icon: '',
        color: '#ef4444',
      }),
    )
    // Only the inner modal closes; the form and its draft survive.
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'New category' })).not.toBeInTheDocument(),
    )
    expect(screen.getByRole('dialog', { name: 'New transaction' })).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('12.50')
    // The new Category is selected and offered in the dropdown.
    await waitFor(() => expect(categorySelect).toHaveValue('5'))
    expect(categoryOptions(dialog)).toEqual([
      'None',
      'Food',
      'Groceries',
      '＋ Add category…',
    ])
    expect(createTransactionMock).not.toHaveBeenCalled()

    // Submitting the outer form sends the new Category's id.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save transaction' }))
    await waitFor(() =>
      expect(createTransactionMock).toHaveBeenCalledWith(
        '',
        expect.objectContaining({ categoryId: 5 }),
      ),
    )
  })

  it('an Income transaction creates an Income category inline and carries its id', async () => {
    createCategoryMock.mockResolvedValue(freelanceCategory)
    createTransactionMock.mockResolvedValue({
      ...newCoffee,
      type: 'income',
      category_id: 6,
    })
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Income' }))
    fireEvent.change(within(dialog).getByLabelText('Amount (€)'), {
      target: { value: '200.00' },
    })

    const categorySelect = within(dialog).getByLabelText('Category')
    fireEvent.change(categorySelect, { target: { value: SENTINEL_VALUE } })
    const categoryDialog = await screen.findByRole('dialog', { name: 'New category' })
    fireEvent.change(within(categoryDialog).getByLabelText('Name'), {
      target: { value: 'Freelance' },
    })
    fireEvent.click(within(categoryDialog).getByRole('button', { name: 'Create category' }))

    // Created with the locked Income type.
    await waitFor(() =>
      expect(createCategoryMock).toHaveBeenCalledWith('', {
        name: 'Freelance',
        type: 'income',
        icon: '',
        color: '#ef4444',
      }),
    )
    // Auto-selected in the form; the Income draft survives.
    await waitFor(() => expect(categorySelect).toHaveValue('6'))
    expect(screen.getByRole('dialog', { name: 'New transaction' })).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('200.00')

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save transaction' }))
    await waitFor(() =>
      expect(createTransactionMock).toHaveBeenCalledWith(
        '',
        expect.objectContaining({ type: 'income', categoryId: 6 }),
      ),
    )
  })

  it('Cancel, backdrop tap, and Escape close only the category modal and leave the form draft intact', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    fireEvent.change(within(dialog).getByLabelText('Amount (€)'), {
      target: { value: '9.99' },
    })

    // Opens the stacked Category modal on top of the open form.
    const openCategoryModal = async () => {
      fireEvent.change(within(dialog).getByLabelText('Category'), {
        target: { value: SENTINEL_VALUE },
      })
      return await screen.findByRole('dialog', { name: 'New category' })
    }
    const formSurvives = () => {
      expect(screen.getByRole('dialog', { name: 'New transaction' })).toBeInTheDocument()
      expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('9.99')
    }

    // Cancel closes only the inner modal.
    let categoryDialog = await openCategoryModal()
    fireEvent.click(within(categoryDialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'New category' })).not.toBeInTheDocument(),
    )
    formSurvives()

    // Backdrop tap closes only the inner modal.
    categoryDialog = await openCategoryModal()
    fireEvent.click(categoryDialog.previousElementSibling as Element)
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'New category' })).not.toBeInTheDocument(),
    )
    formSurvives()

    // One Escape closes only the topmost modal; a second closes the form.
    categoryDialog = await openCategoryModal()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'New category' })).not.toBeInTheDocument(),
    )
    formSurvives()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    expect(createCategoryMock).not.toHaveBeenCalled()
    expect(createTransactionMock).not.toHaveBeenCalled()
  })

  it('a duplicate category name shows the validation error inside the modal and selects nothing', async () => {
    fetchCategoriesMock.mockResolvedValue([foodCategory])
    createCategoryMock.mockRejectedValue(new ApiError('Conflict', 409))
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    const categorySelect = within(dialog).getByLabelText('Category')
    fireEvent.change(categorySelect, { target: { value: '1' } })
    fireEvent.change(categorySelect, { target: { value: SENTINEL_VALUE } })
    const categoryDialog = await screen.findByRole('dialog', { name: 'New category' })
    fireEvent.change(within(categoryDialog).getByLabelText('Name'), {
      target: { value: 'Food' },
    })
    fireEvent.click(within(categoryDialog).getByRole('button', { name: 'Create category' }))

    expect(
      await within(categoryDialog).findByText('A category with this name already exists.'),
    ).toHaveAttribute('role', 'alert')
    // The modal stays open and nothing is selected; the outer draft is intact.
    expect(screen.getByRole('dialog', { name: 'New category' })).toBeInTheDocument()
    expect(categorySelect).toHaveValue('1')

    fireEvent.click(within(categoryDialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'New category' })).not.toBeInTheDocument(),
    )
    expect(screen.getByRole('dialog', { name: 'New transaction' })).toBeInTheDocument()
    expect(createTransactionMock).not.toHaveBeenCalled()
  })

  it('the Transfer form shows no Category field and no sentinel', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Transfer' }))
    expect(within(dialog).queryByLabelText('Category')).not.toBeInTheDocument()
    expect(within(dialog).queryByText('＋ Add category…')).not.toBeInTheDocument()
  })

  it('works in edit mode: the inline Category is auto-selected and the edit carries its id', async () => {
    createCategoryMock.mockResolvedValue(groceryCategory)
    updateTransactionMock.mockResolvedValue({ ...baseTransaction, category_id: 5 })
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    fireEvent.click(screen.getByText('Coffee'))
    const dialog = await screen.findByRole('dialog', { name: 'Edit transaction' })
    const categorySelect = within(dialog).getByLabelText('Category')
    expect(categorySelect).toHaveValue('')

    fireEvent.change(categorySelect, { target: { value: SENTINEL_VALUE } })
    const categoryDialog = await screen.findByRole('dialog', { name: 'New category' })
    expect(
      within(categoryDialog).getByText('Expense · fixed for this form'),
    ).toBeInTheDocument()
    fireEvent.change(within(categoryDialog).getByLabelText('Name'), {
      target: { value: 'Groceries' },
    })
    fireEvent.click(within(categoryDialog).getByRole('button', { name: 'Create category' }))

    // Auto-selected in the open edit form, nothing else touched.
    await waitFor(() => expect(categorySelect).toHaveValue('5'))
    expect(screen.getByRole('dialog', { name: 'Edit transaction' })).toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(updateTransactionMock).toHaveBeenCalledWith(
        '',
        1,
        expect.objectContaining({ categoryId: 5 }),
      ),
    )
  })
})

describe('TransactionsScreen inline wallet creation (issue #72)', () => {
  const openCreateForm = async () => {
    fireEvent.click(screen.getByRole('button', { name: 'New transaction' }))
    return await screen.findByRole('dialog', { name: 'New transaction' })
  }

  /** The single Wallet select's options, in order. */
  const walletOptions = (dialog: HTMLElement) =>
    Array.from(
      within(dialog).getByLabelText('Wallet').querySelectorAll('option'),
    ).map((option) => option.textContent)

  /** A Transfer's From/To select options, in order. */
  const transferOptions = (dialog: HTMLElement, label: string) =>
    Array.from(
      within(dialog).getByLabelText(label).querySelectorAll('option'),
    ).map((option) => option.textContent)

  it('shows the sentinel as the last option in the Expense/Income Wallet select, in create and edit modes', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, frozenWallet])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    // Create mode: the sentinel sits after the spendable Wallet. This
    // fixture has no Contact Wallet; the Expense form's Contact handling
    // is covered by the dedicated tests below.
    const dialog = await openCreateForm()
    expect(walletOptions(dialog)).toEqual(['Cash (€100.00)', '＋ Add wallet…'])
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    // Edit mode carries the same sentinel.
    fireEvent.click(screen.getByText('Coffee'))
    const editDialog = await screen.findByRole('dialog', { name: 'Edit transaction' })
    expect(walletOptions(editDialog)).toEqual(['Cash (€100.00)', '＋ Add wallet…'])
  })

  it('offers a Contact Wallet in the Expense form and explains it, but never in the Income form', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, marcoWallet])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    // Expense (the default type): Marco is offered — an Expense on a
    // Contact Wallet records consumption the contact paid for (ADR-0017) —
    // with the helper that says so.
    const dialog = await openCreateForm()
    expect(walletOptions(dialog)).toEqual([
      'Cash (€100.00)',
      'Marco (€0.00)',
      '＋ Add wallet…',
    ])
    expect(
      within(dialog).getByText('An expense on a contact wallet means the contact paid for this.'),
    ).toBeInTheDocument()

    // Income: Marco disappears and the helper says Incomes never touch
    // Contact Wallets.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Income' }))
    expect(walletOptions(dialog)).toEqual(['Cash (€100.00)', '＋ Add wallet…'])
    expect(
      within(dialog).getByText("Incomes can't be recorded on contact wallets."),
    ).toBeInTheDocument()
  })

  it('creates an Expense on a Contact Wallet and submits its id', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, marcoWallet])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    fireEvent.change(within(dialog).getByLabelText('Amount (€)'), {
      target: { value: '10.00' },
    })
    fireEvent.change(within(dialog).getByLabelText('Wallet'), {
      target: { value: '4' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save transaction' }))

    await waitFor(() =>
      expect(createTransactionMock).toHaveBeenCalledWith(
        '',
        expect.objectContaining({ type: 'expense', walletId: 4, amount: '10.00' }),
      ),
    )
  })

  it('switching an Expense that picked a Contact Wallet to Income keeps the Wallet and blocks Save with a Field Error', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, marcoWallet])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    const walletSelect = within(dialog).getByLabelText('Wallet')
    fireEvent.change(walletSelect, { target: { value: '4' } })
    expect(walletSelect).toHaveValue('4')

    // Income cannot record on a Contact Wallet — but there is no silent
    // reset anymore (ADR-0029): the selection stays (Marco is still the
    // form's Wallet), and Save reveals the Field Error instead of swapping
    // the Wallet or shipping a 422 to the backend.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Income' }))
    fireEvent.change(within(dialog).getByLabelText('Amount (€)'), {
      target: { value: '10.00' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save transaction' }))

    expect(within(dialog).getByRole('alert')).toHaveTextContent(
      "Incomes can't be recorded on contact wallets.",
    )
    expect(createTransactionMock).not.toHaveBeenCalled()

    // Picking a valid Wallet fixes it: Save submits the Income on Cash.
    fireEvent.change(walletSelect, { target: { value: '1' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save transaction' }))
    await waitFor(() =>
      expect(createTransactionMock).toHaveBeenCalledWith(
        '',
        expect.objectContaining({ type: 'income', walletId: 1, amount: '10.00' }),
      ),
    )
  })

  it('shows the sentinel as the only row in the Income form when only Frozen and Contact Wallets exist', async () => {
    // Only ineligible wallets for an Income: a Frozen one and a Contact
    // one. The sentinel is the only row, so a wallet can still be created
    // inline. The Expense form, by contrast, may record on the Contact
    // Wallet (ADR-0017).
    fetchWalletsMock.mockResolvedValue([frozenWallet, marcoWallet])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    expect(walletOptions(dialog)).toEqual(['Marco (€0.00)', '＋ Add wallet…'])
    fireEvent.click(within(dialog).getByRole('button', { name: 'Income' }))
    expect(walletOptions(dialog)).toEqual(['＋ Add wallet…'])
  })

  it('the Expense sentinel opens the New wallet modal with all four types, the Income sentinel without Contact', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    // Expense: Contact Wallets belong in the modal too (ADR-0017).
    const dialog = await openCreateForm()
    const walletSelect = within(dialog).getByLabelText('Wallet')
    expect(walletSelect).toHaveValue('1')

    fireEvent.change(walletSelect, { target: { value: SENTINEL_VALUE } })
    const walletDialog = await screen.findByRole('dialog', { name: 'New wallet' })
    const typeSelect = within(walletDialog).getByLabelText('Type')
    expect(
      Array.from(typeSelect.querySelectorAll('option')).map((option) => option.textContent),
    ).toEqual(['Checking', 'Credit Card', 'Cash', 'Contact'])
    // The dropdown reverted to its previous value; the outer draft is intact.
    expect(walletSelect).toHaveValue('1')
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('')

    // Income: the modal stays restricted to the three spendable types.
    fireEvent.click(within(walletDialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'New wallet' })).not.toBeInTheDocument(),
    )
    fireEvent.click(within(dialog).getByRole('button', { name: 'Income' }))
    fireEvent.change(walletSelect, { target: { value: SENTINEL_VALUE } })
    const incomeWalletDialog = await screen.findByRole('dialog', { name: 'New wallet' })
    const incomeTypeSelect = within(incomeWalletDialog).getByLabelText('Type')
    expect(
      Array.from(incomeTypeSelect.querySelectorAll('option')).map((option) => option.textContent),
    ).toEqual(['Checking', 'Credit Card', 'Cash'])
    expect(walletSelect).toHaveValue('1')
  })

  it('a Transfer From/To sentinel opens the modal with all four types and reverts only the picked field', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, marcoWallet])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Transfer' }))

    // Contact Wallets are offered for Transfers, plus the sentinel, in both
    // selects.
    expect(transferOptions(dialog, 'From')).toEqual([
      'Cash (€100.00)',
      'Marco (€0.00)',
      '＋ Add wallet…',
    ])
    expect(transferOptions(dialog, 'To')).toEqual([
      'Cash (€100.00)',
      'Marco (€0.00)',
      '＋ Add wallet…',
    ])

    const fromSelect = within(dialog).getByLabelText('From')
    const toSelect = within(dialog).getByLabelText('To')
    // Swap both so the revert is observable on the picked field.
    fireEvent.change(fromSelect, { target: { value: '4' } })
    fireEvent.change(toSelect, { target: { value: '1' } })

    fireEvent.change(fromSelect, { target: { value: SENTINEL_VALUE } })
    const walletDialog = await screen.findByRole('dialog', { name: 'New wallet' })
    // Transfers are where Contact Wallets belong: all four types offered.
    const typeSelect = within(walletDialog).getByLabelText('Type')
    expect(
      Array.from(typeSelect.querySelectorAll('option')).map((option) => option.textContent),
    ).toEqual(['Checking', 'Credit Card', 'Cash', 'Contact'])
    // Only the From select reverted; To is untouched.
    expect(fromSelect).toHaveValue('4')
    expect(toSelect).toHaveValue('1')

    // The same from the To side: only To reverts.
    fireEvent.click(within(walletDialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'New wallet' })).not.toBeInTheDocument(),
    )
    fireEvent.change(toSelect, { target: { value: SENTINEL_VALUE } })
    await screen.findByRole('dialog', { name: 'New wallet' })
    expect(fromSelect).toHaveValue('4')
    expect(toSelect).toHaveValue('1')
  })

  it('the full flow for an Expense — sentinel, create, auto-select, submit — carries the new wallet id as wallet_id', async () => {
    createWalletMock.mockResolvedValue({
      id: 7,
      name: 'Revolut',
      type: 'checking',
      balance: '0.00',
      frozen: false,
      created_at: '2026-01-01T00:00:00Z',
    })
    createTransactionMock.mockResolvedValue({ ...newCoffee, wallet_id: 7 })
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    fireEvent.change(within(dialog).getByLabelText('Amount (€)'), {
      target: { value: '12.50' },
    })

    const walletSelect = within(dialog).getByLabelText('Wallet')
    fireEvent.change(walletSelect, { target: { value: SENTINEL_VALUE } })
    const walletDialog = await screen.findByRole('dialog', { name: 'New wallet' })
    fireEvent.change(within(walletDialog).getByLabelText('Name'), {
      target: { value: 'Revolut' },
    })
    fireEvent.click(within(walletDialog).getByRole('button', { name: 'Create wallet' }))

    // The wallet is created with the default non-Contact type.
    await waitFor(() =>
      expect(createWalletMock).toHaveBeenCalledWith('', {
        name: 'Revolut',
        type: 'checking',
        openingBalance: '',
      }),
    )
    // Only the inner modal closes; the form and its draft survive.
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'New wallet' })).not.toBeInTheDocument(),
    )
    expect(screen.getByRole('dialog', { name: 'New transaction' })).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('12.50')
    // The new wallet is selected and offered in the dropdown.
    await waitFor(() => expect(walletSelect).toHaveValue('7'))
    expect(walletOptions(dialog)).toEqual([
      'Cash (€100.00)',
      'Revolut (€0.00)',
      '＋ Add wallet…',
    ])
    expect(createTransactionMock).not.toHaveBeenCalled()

    // Submitting the outer form sends the new wallet's id as wallet_id.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save transaction' }))
    await waitFor(() =>
      expect(createTransactionMock).toHaveBeenCalledWith(
        '',
        expect.objectContaining({ walletId: 7 }),
      ),
    )
  })

  it('the full flow for a Transfer — sentinel on From, create, auto-select — carries the new wallet id as source_wallet_id only', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, marcoWallet])
    createWalletMock.mockResolvedValue({
      id: 7,
      name: 'Revolut',
      type: 'checking',
      balance: '0.00',
      frozen: false,
      created_at: '2026-01-01T00:00:00Z',
    })
    createTransactionMock.mockResolvedValue({
      ...newCoffee,
      type: 'transfer',
      source_wallet_id: 7,
      destination_wallet_id: 4,
    })
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Transfer' }))
    fireEvent.change(within(dialog).getByLabelText('Amount (€)'), {
      target: { value: '30.00' },
    })

    // From defaults to Cash (1), To to the Contact wallet (4).
    const fromSelect = within(dialog).getByLabelText('From')
    const toSelect = within(dialog).getByLabelText('To')
    expect(fromSelect).toHaveValue('1')
    expect(toSelect).toHaveValue('4')

    fireEvent.change(fromSelect, { target: { value: SENTINEL_VALUE } })
    const walletDialog = await screen.findByRole('dialog', { name: 'New wallet' })
    fireEvent.change(within(walletDialog).getByLabelText('Name'), {
      target: { value: 'Revolut' },
    })
    fireEvent.click(within(walletDialog).getByRole('button', { name: 'Create wallet' }))

    await waitFor(() => expect(createWalletMock).toHaveBeenCalled())
    // The new wallet lands in the exact field whose sentinel was picked
    // (From); To keeps its draft value.
    await waitFor(() => expect(fromSelect).toHaveValue('7'))
    expect(toSelect).toHaveValue('4')
    expect(screen.getByRole('dialog', { name: 'New transaction' })).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('30.00')
    // The new wallet is offered in both Transfer selects.
    expect(transferOptions(dialog, 'From')).toEqual([
      'Cash (€100.00)',
      'Marco (€0.00)',
      'Revolut (€0.00)',
      '＋ Add wallet…',
    ])

    // Submitting carries the new wallet's id as the source leg.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save transaction' }))
    await waitFor(() =>
      expect(createTransactionMock).toHaveBeenCalledWith(
        '',
        expect.objectContaining({
          type: 'transfer',
          sourceWalletId: 7,
          destinationWalletId: 4,
        }),
      ),
    )
  })

  it('Cancel, backdrop tap, and Escape close only the wallet modal and leave the form draft intact', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    fireEvent.change(within(dialog).getByLabelText('Amount (€)'), {
      target: { value: '9.99' },
    })

    // Opens the stacked Wallet modal on top of the open form.
    const openWalletModal = async () => {
      fireEvent.change(within(dialog).getByLabelText('Wallet'), {
        target: { value: SENTINEL_VALUE },
      })
      return await screen.findByRole('dialog', { name: 'New wallet' })
    }
    const formSurvives = () => {
      expect(screen.getByRole('dialog', { name: 'New transaction' })).toBeInTheDocument()
      expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('9.99')
    }

    // Cancel closes only the inner modal.
    let walletDialog = await openWalletModal()
    fireEvent.click(within(walletDialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'New wallet' })).not.toBeInTheDocument(),
    )
    formSurvives()

    // Backdrop tap closes only the inner modal.
    walletDialog = await openWalletModal()
    fireEvent.click(walletDialog.previousElementSibling as Element)
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'New wallet' })).not.toBeInTheDocument(),
    )
    formSurvives()

    // One Escape closes only the topmost modal; a second closes the form.
    walletDialog = await openWalletModal()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'New wallet' })).not.toBeInTheDocument(),
    )
    formSurvives()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    expect(createWalletMock).not.toHaveBeenCalled()
    expect(createTransactionMock).not.toHaveBeenCalled()
  })

  it('a duplicate wallet name shows the validation error inside the modal and selects nothing', async () => {
    createWalletMock.mockRejectedValue(new ApiError('Conflict', 409))
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    const walletSelect = within(dialog).getByLabelText('Wallet')
    fireEvent.change(walletSelect, { target: { value: SENTINEL_VALUE } })
    const walletDialog = await screen.findByRole('dialog', { name: 'New wallet' })
    fireEvent.change(within(walletDialog).getByLabelText('Name'), {
      target: { value: 'Cash' },
    })
    fireEvent.click(within(walletDialog).getByRole('button', { name: 'Create wallet' }))

    expect(
      await within(walletDialog).findByText('A wallet with this name already exists.'),
    ).toHaveAttribute('role', 'alert')
    // The modal stays open and nothing is selected; the outer draft is intact.
    expect(screen.getByRole('dialog', { name: 'New wallet' })).toBeInTheDocument()
    expect(walletSelect).toHaveValue('1')

    fireEvent.click(within(walletDialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'New wallet' })).not.toBeInTheDocument(),
    )
    expect(screen.getByRole('dialog', { name: 'New transaction' })).toBeInTheDocument()
    expect(createTransactionMock).not.toHaveBeenCalled()
  })

  it('edit mode locks the Wallet select, so the sentinel is inert there', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    fireEvent.click(screen.getByText('Coffee'))
    const dialog = await screen.findByRole('dialog', { name: 'Edit transaction' })

    // Wallets are locked while editing (issue #24): the sentinel is visible
    // but the select cannot be touched, so no wallet modal can open.
    expect(within(dialog).getByLabelText('Wallet')).toBeDisabled()
    expect(walletOptions(dialog)).toEqual(['Cash (€100.00)', '＋ Add wallet…'])
    expect(screen.queryByRole('dialog', { name: 'New wallet' })).not.toBeInTheDocument()
  })
})

describe('TransactionsScreen inline recurring cost creation (issue #73)', () => {
  const openCreateForm = async () => {
    fireEvent.click(screen.getByRole('button', { name: 'New transaction' }))
    return await screen.findByRole('dialog', { name: 'New transaction' })
  }

  /** The Recurring Cost select's options, in order. */
  const recurringCostOptions = (dialog: HTMLElement) =>
    Array.from(
      within(dialog).getByLabelText('Recurring Cost').querySelectorAll('option'),
    ).map((option) => option.textContent)

  /** The Recurring Income select's options, in order. */
  const recurringIncomeOptions = (dialog: HTMLElement) =>
    Array.from(
      within(dialog).getByLabelText('Recurring Income').querySelectorAll('option'),
    ).map((option) => option.textContent)

  it('shows the sentinel as the last option, after None, in create and edit modes, for Expense and Income', async () => {
    fetchRecurringCostsMock.mockResolvedValue([rentCost])
    fetchRecurringIncomesMock.mockResolvedValue([salaryIncome])
    fetchTransactionsMock.mockImplementation(async () => ({
      items: [coffee, salary],
      next_cursor: null,
    }))
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    // Create mode, Expense (the default type): the sentinel sits last.
    const dialog = await openCreateForm()
    expect(recurringCostOptions(dialog)).toEqual([
      'None',
      'Rent',
      '＋ Add recurring cost…',
    ])

    // Switching to Income swaps the picker for the Recurring Income one;
    // its sentinel mirrors it.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Income' }))
    expect(within(dialog).queryByLabelText('Recurring Cost')).not.toBeInTheDocument()
    expect(recurringIncomeOptions(dialog)).toEqual([
      'None',
      'Salary',
      '＋ Add recurring income…',
    ])
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    // Edit mode carries the same sentinel, for both kinds of Transaction.
    fireEvent.click(screen.getByText('Coffee'))
    let editDialog = await screen.findByRole('dialog', { name: 'Edit transaction' })
    expect(recurringCostOptions(editDialog)).toEqual([
      'None',
      'Rent',
      '＋ Add recurring cost…',
    ])
    fireEvent.click(within(editDialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    fireEvent.click(screen.getByText('Salary'))
    editDialog = await screen.findByRole('dialog', { name: 'Edit transaction' })
    expect(recurringIncomeOptions(editDialog)).toEqual([
      'None',
      'Salary',
      '＋ Add recurring income…',
    ])
  })

  it('picking the sentinel opens the New recurring cost modal and reverts the dropdown', async () => {
    fetchRecurringCostsMock.mockResolvedValue([rentCost])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    const costSelect = within(dialog).getByLabelText('Recurring Cost')
    // A real selection first, so the revert is observable.
    fireEvent.change(costSelect, { target: { value: '11' } })
    expect(costSelect).toHaveValue('11')

    fireEvent.change(costSelect, { target: { value: SENTINEL_VALUE } })
    const costDialog = await screen.findByRole('dialog', { name: 'New recurring cost' })
    // The dropdown reverted to its previous value; the outer draft is intact.
    expect(costSelect).toHaveValue('11')
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('')
    // The recurring form's own Name field is the first field — it has no
    // Wallet or Category of its own to carry sentinels for (the definition
    // never carries them).
    expect(within(costDialog).getByLabelText('Name')).toBeInTheDocument()
  })

  it('the full flow — sentinel, create, auto-select, submit — carries the new cost id and shows the paid occurrence', async () => {
    fetchRecurringCostsMock.mockResolvedValue([])
    createTransactionMock.mockResolvedValue({
      ...newCoffee,
      links: [{ id: 501, kind: 'cost', definition_id: 11, occurrence_date: '2026-08-01' }],
    })
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    fireEvent.change(within(dialog).getByLabelText('Amount (€)'), {
      target: { value: '850.00' },
    })

    const costSelect = within(dialog).getByLabelText('Recurring Cost')
    fireEvent.change(costSelect, { target: { value: SENTINEL_VALUE } })
    const costDialog = await screen.findByRole('dialog', { name: 'New recurring cost' })
    fireEvent.change(within(costDialog).getByLabelText('Name'), {
      target: { value: 'Rent' },
    })
    fireEvent.change(within(costDialog).getByLabelText('Amount'), {
      target: { value: '850.00' },
    })
    fireEvent.click(
      within(costDialog).getByRole('button', { name: 'Create recurring cost' }),
    )

    // The definition is created through the existing endpoint.
    await waitFor(() =>
      expect(createRecurringCostMock).toHaveBeenCalledWith(
        '',
        expect.objectContaining({ name: 'Rent', amount: '850.00' }),
      ),
    )
    // Only the recurring modal closes; the form and its draft survive.
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'New recurring cost' }),
      ).not.toBeInTheDocument(),
    )
    expect(screen.getByRole('dialog', { name: 'New transaction' })).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('850.00')
    // The new definition is auto-selected, offered in the dropdown, and the
    // linking helper names the Occurrence it pays (due today for a fresh
    // definition with no start date).
    await waitFor(() => expect(costSelect).toHaveValue('11'))
    expect(recurringCostOptions(dialog)).toEqual([
      'None',
      'Rent',
      '＋ Add recurring cost…',
    ])
    expect(
      within(dialog).getByText('Pays the occurrence of 2026-08-01.'),
    ).toBeInTheDocument()
    expect(createTransactionMock).not.toHaveBeenCalled()

    // Submitting the outer form sends the new definition's id as the link.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save transaction' }))
    await waitFor(() =>
      expect(createTransactionMock).toHaveBeenCalledWith(
        '',
        expect.objectContaining({ links: [{ definitionId: 11 }] }),
      ),
    )
  })

  it('the full flow for an Income — sentinel, create, auto-select, submit — carries the new income id', async () => {
    fetchRecurringIncomesMock.mockResolvedValue([])
    createTransactionMock.mockResolvedValue({
      ...newCoffee,
      type: 'income',
      links: [{ id: 502, kind: 'income', definition_id: 12, occurrence_date: '2026-08-01' }],
    })
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Income' }))
    fireEvent.change(within(dialog).getByLabelText('Amount (€)'), {
      target: { value: '2100.00' },
    })

    const incomeSelect = within(dialog).getByLabelText('Recurring Income')
    fireEvent.change(incomeSelect, { target: { value: SENTINEL_VALUE } })
    const incomeDialog = await screen.findByRole('dialog', { name: 'New recurring income' })
    fireEvent.change(within(incomeDialog).getByLabelText('Name'), {
      target: { value: 'Salary' },
    })
    fireEvent.change(within(incomeDialog).getByLabelText('Amount'), {
      target: { value: '2100.00' },
    })
    fireEvent.click(
      within(incomeDialog).getByRole('button', { name: 'Create recurring income' }),
    )

    await waitFor(() =>
      expect(createRecurringIncomeMock).toHaveBeenCalledWith(
        '',
        expect.objectContaining({ name: 'Salary', amount: '2100.00' }),
      ),
    )
    // Auto-selected in the Income form; the draft and the helper survive.
    await waitFor(() => expect(incomeSelect).toHaveValue('12'))
    expect(screen.getByRole('dialog', { name: 'New transaction' })).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('2100.00')
    expect(
      within(dialog).getByText('Pays the occurrence of 2026-08-01.'),
    ).toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save transaction' }))
    await waitFor(() =>
      expect(createTransactionMock).toHaveBeenCalledWith(
        '',
        expect.objectContaining({ type: 'income', links: [{ definitionId: 12 }] }),
      ),
    )
  })

  it('a Recurring Income created inline after a Recurring Cost was, on the same form, lands in its row', async () => {
    fetchRecurringCostsMock.mockResolvedValue([])
    fetchRecurringIncomesMock.mockResolvedValue([])
    createTransactionMock.mockResolvedValue({ ...newCoffee, type: 'income' })
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    // An Expense first: its Recurring Cost is created from the row.
    const dialog = await openCreateForm()
    fireEvent.change(within(dialog).getByLabelText('Recurring Cost'), {
      target: { value: SENTINEL_VALUE },
    })
    const costDialog = await screen.findByRole('dialog', { name: 'New recurring cost' })
    fireEvent.change(within(costDialog).getByLabelText('Name'), { target: { value: 'Rent' } })
    fireEvent.change(within(costDialog).getByLabelText('Amount'), {
      target: { value: '850.00' },
    })
    fireEvent.click(within(costDialog).getByRole('button', { name: 'Create recurring cost' }))
    await waitFor(() => expect(within(dialog).getByLabelText('Recurring Cost')).toHaveValue('11'))

    // It was an Income after all: the cost row goes, and the Recurring
    // Income created from the new row is selected in it.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Income' }))
    const incomeSelect = within(dialog).getByLabelText('Recurring Income')
    expect(incomeSelect).toHaveValue('')
    fireEvent.change(incomeSelect, { target: { value: SENTINEL_VALUE } })
    const incomeDialog = await screen.findByRole('dialog', { name: 'New recurring income' })
    fireEvent.change(within(incomeDialog).getByLabelText('Name'), {
      target: { value: 'Salary' },
    })
    fireEvent.change(within(incomeDialog).getByLabelText('Amount'), {
      target: { value: '2100.00' },
    })
    fireEvent.click(
      within(incomeDialog).getByRole('button', { name: 'Create recurring income' }),
    )

    await waitFor(() => expect(incomeSelect).toHaveValue('12'))
    fireEvent.change(within(dialog).getByLabelText('Amount (€)'), {
      target: { value: '2100.00' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save transaction' }))
    await waitFor(() =>
      expect(createTransactionMock).toHaveBeenCalledWith(
        '',
        expect.objectContaining({ type: 'income', links: [{ definitionId: 12 }] }),
      ),
    )
  })

  it('Cancel, backdrop tap, and Escape close only the recurring modal and leave the form draft intact', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const dialog = await openCreateForm()
    fireEvent.change(within(dialog).getByLabelText('Amount (€)'), {
      target: { value: '9.99' },
    })

    // Opens the stacked Recurring Cost modal on top of the open form.
    const openCostModal = async () => {
      fireEvent.change(within(dialog).getByLabelText('Recurring Cost'), {
        target: { value: SENTINEL_VALUE },
      })
      return await screen.findByRole('dialog', { name: 'New recurring cost' })
    }
    const formSurvives = () => {
      expect(screen.getByRole('dialog', { name: 'New transaction' })).toBeInTheDocument()
      expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('9.99')
    }

    // Cancel closes only the inner modal.
    let costDialog = await openCostModal()
    fireEvent.click(within(costDialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'New recurring cost' }),
      ).not.toBeInTheDocument(),
    )
    formSurvives()

    // Backdrop tap closes only the inner modal.
    costDialog = await openCostModal()
    fireEvent.click(costDialog.previousElementSibling as Element)
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'New recurring cost' }),
      ).not.toBeInTheDocument(),
    )
    formSurvives()

    // One Escape closes only the topmost modal; a second closes the form.
    costDialog = await openCostModal()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'New recurring cost' }),
      ).not.toBeInTheDocument(),
    )
    formSurvives()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    expect(createRecurringCostMock).not.toHaveBeenCalled()
    expect(createTransactionMock).not.toHaveBeenCalled()
  })

  it('works in edit mode: the inline Recurring Cost is auto-selected and the edit carries its id', async () => {
    fetchRecurringCostsMock.mockResolvedValue([])
    updateTransactionMock.mockResolvedValue({
      ...baseTransaction,
      links: [{ id: 501, kind: 'cost', definition_id: 11, occurrence_date: '2026-08-01' }],
    })
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    fireEvent.click(screen.getByText('Coffee'))
    const dialog = await screen.findByRole('dialog', { name: 'Edit transaction' })
    const costSelect = within(dialog).getByLabelText('Recurring Cost')
    expect(costSelect).toHaveValue('')

    fireEvent.change(costSelect, { target: { value: SENTINEL_VALUE } })
    const costDialog = await screen.findByRole('dialog', { name: 'New recurring cost' })
    fireEvent.change(within(costDialog).getByLabelText('Name'), {
      target: { value: 'Rent' },
    })
    fireEvent.change(within(costDialog).getByLabelText('Amount'), {
      target: { value: '850.00' },
    })
    fireEvent.click(
      within(costDialog).getByRole('button', { name: 'Create recurring cost' }),
    )

    // Auto-selected in the open edit form; the helper names the paid
    // Occurrence (the new definition's oldest Unpaid one).
    await waitFor(() => expect(costSelect).toHaveValue('11'))
    expect(screen.getByRole('dialog', { name: 'Edit transaction' })).toBeInTheDocument()
    expect(
      within(dialog).getByText('Pays the occurrence of 2026-08-01.'),
    ).toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(updateTransactionMock).toHaveBeenCalledWith(
        '',
        1,
        expect.objectContaining({ links: [{ definitionId: 11 }] }),
      ),
    )
  })
})




describe('TransactionsScreen chrome (issue #92)', () => {
  /** Fake timers scoped to setTimeout/clearTimeout only, so promises and
   * React's scheduler keep running normally (same as the search suite). */
  const debounce = async () => {
    act(() => {
      vi.advanceTimersByTime(300)
    })
  }
  const withFakeTimers = () => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })

  it('has no "All transactions" heading row under the header', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    // The Transactions h2 is the only heading: the duplicate h3 row that
    // used to sit above the toolbar is gone (issue #92).
    expect(screen.getByRole('heading', { name: 'Transactions' })).toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: 'All transactions' }),
    ).not.toBeInTheDocument()
  })

  it('never shows a count on the Filters toggle — the chips on the filtered line say what is applied', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, frozenWallet])
    fetchCategoriesMock.mockResolvedValue([foodCategory])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    // The toggle never carries a count: even with filters set it reads
    // plain Filters ▸/▾ — the chips on the filtered line say what is set.
    expect(screen.getByRole('button', { name: 'Filters ▸' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Filters ▸' }))
    fireEvent.change(await screen.findByLabelText('Wallet'), { target: { value: '2' } })
    fireEvent.change(await screen.findByLabelText('Category'), { target: { value: '1' } })
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', {
        walletId: 2,
        categoryId: 1,
      }),
    )
    expect(screen.getByRole('button', { name: 'Filters ▾' })).toBeInTheDocument()

    // Two filters set, still no count; search text changes nothing on
    // the toggle either: only the box shows it.
    withFakeTimers()
    fireEvent.change(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
      { target: { value: 'coffee' } },
    )
    expect(screen.getByRole('button', { name: 'Filters ▾' })).toBeInTheDocument()
    await debounce()
    vi.useRealTimers()
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        walletId: 2,
        categoryId: 1,
        q: 'coffee',
      }),
    )
    expect(screen.getByRole('button', { name: 'Filters ▾' })).toBeInTheDocument()
  })

  it('shows the filtered line with one chip per set panel filter, dates merged', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, frozenWallet])
    fetchCategoriesMock.mockResolvedValue([foodCategory])
    fetchRecurringCostsMock.mockResolvedValue([rentCost])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    fireEvent.click(screen.getByRole('button', { name: 'Filters ▸' }))
    fireEvent.change(await screen.findByLabelText('Wallet'), { target: { value: '2' } })
    fireEvent.change(await screen.findByLabelText('Category'), { target: { value: '1' } })
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-01-01' } })
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-01-31' } })
    fireEvent.change(screen.getByLabelText('Recurring'), { target: { value: 'cost:11' } })
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        walletId: 2,
        categoryId: 1,
        fromDate: '2026-01-01',
        toDate: '2026-01-31',
        recurringCostId: 11,
      }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Filters ▾' }))

    // One chip per filter — wallet, category, the two dates merged into a
    // single range chip, recurring — each carrying its own ✕, with Clear
    // all on the right. Export never rides the line: it lives only inside
    // the Filters panel (closed here).
    expect(
      screen.getByRole('button', { name: 'Remove Old Card filter' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove Food filter' })).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Remove 2026-01-01 – 2026-01-31 filter' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove Rent filter' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Clear all' })).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Export to Excel' }),
    ).not.toBeInTheDocument()

    // The chips read in the spec's order: wallet, category, dates, recurring.
    const chips = ['Old Card', 'Food', '2026-01-01 – 2026-01-31', 'Rent'].map(
      (label) => screen.getByText(label),
    )
    for (let i = 1; i < chips.length; i += 1) {
      expect(
        chips[i - 1].compareDocumentPosition(chips[i]) &
          Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy()
    }
  })

  it('a chip ✕ removes just that filter and refetches, leaving the rest', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, frozenWallet])
    fetchCategoriesMock.mockResolvedValue([foodCategory])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    fireEvent.click(screen.getByRole('button', { name: 'Filters ▸' }))
    fireEvent.change(await screen.findByLabelText('Wallet'), { target: { value: '2' } })
    fireEvent.change(screen.getByLabelText('Category'), { target: { value: '1' } })
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        walletId: 2,
        categoryId: 1,
      }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Filters ▾' }))

    // The Category chip's ✕ removes only the Category: the wallet chip
    // and the rest of the view survive, and the first page refetches.
    fireEvent.click(screen.getByRole('button', { name: 'Remove Food filter' }))
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { walletId: 2 }),
    )
    expect(
      screen.getByRole('button', { name: 'Remove Old Card filter' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Remove Food filter' }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Filters ▸' })).toBeInTheDocument()
  })

  it('the date chips read From …/To … alone and merge into one chip that clears both', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    // From alone: one chip named From …, and its ✕ clears just that side.
    fireEvent.click(screen.getByRole('button', { name: 'Filters ▸' }))
    fireEvent.change(await screen.findByLabelText('From'), {
      target: { value: '2026-01-01' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Filters ▾' }))
    expect(
      screen.getByRole('button', { name: 'Remove From 2026-01-01 filter' }),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Remove From 2026-01-01 filter' }))
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}),
    )
    expect(screen.queryByRole('button', { name: /^Remove / })).not.toBeInTheDocument()

    // To alone reads To …
    fireEvent.click(screen.getByRole('button', { name: 'Filters ▸' }))
    fireEvent.change(await screen.findByLabelText('To'), {
      target: { value: '2026-01-31' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Filters ▾' }))
    expect(
      screen.getByRole('button', { name: 'Remove To 2026-01-31 filter' }),
    ).toBeInTheDocument()

    // Both set: ONE merged chip … – … whose single ✕ clears both dates.
    fireEvent.click(screen.getByRole('button', { name: 'Filters ▸' }))
    fireEvent.change(await screen.findByLabelText('From'), {
      target: { value: '2026-01-01' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Filters ▾' }))
    expect(
      screen.getByRole('button', { name: 'Remove 2026-01-01 – 2026-01-31 filter' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Remove To 2026-01-31 filter' }),
    ).not.toBeInTheDocument()
    fireEvent.click(
      screen.getByRole('button', { name: 'Remove 2026-01-01 – 2026-01-31 filter' }),
    )
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}),
    )
    expect(screen.queryByRole('button', { name: /^Remove / })).not.toBeInTheDocument()
  })

  it('the line Clear all removes the five filters AND the search in one tap', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, frozenWallet])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    fireEvent.click(screen.getByRole('button', { name: 'Filters ▸' }))
    fireEvent.change(await screen.findByLabelText('Wallet'), { target: { value: '2' } })
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { walletId: 2 }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Filters ▾' }))
    withFakeTimers()
    fireEvent.change(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
      { target: { value: 'coffee' } },
    )
    await debounce()
    vi.useRealTimers()
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        walletId: 2,
        q: 'coffee',
      }),
    )

    // The line shows only the wallet chip — the search never appears on it.
    expect(
      screen.getByRole('button', { name: 'Remove Old Card filter' }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Remove .*coffee/ })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Clear all' }))

    // One tap: the search input and needle clear with the five filters,
    // and the first page refetches clean.
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}),
    )
    expect(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
    ).toHaveValue('')
    expect(
      screen.queryByRole('button', { name: 'Remove Old Card filter' }),
    ).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Clear all' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Filters ▸' })).toBeInTheDocument()
    expect(await screen.findByText(/Coffee/)).toBeInTheDocument()
  })

  it('a search-only state shows no filtered line', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    withFakeTimers()
    fireEvent.change(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
      { target: { value: 'coffee' } },
    )
    await debounce()
    vi.useRealTimers()
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { q: 'coffee' }),
    )

    // The box holds the text and its own ✕; the line stays hidden.
    expect(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
    ).toHaveValue('coffee')
    expect(screen.queryByRole('button', { name: 'Clear all' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Export to Excel' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Filters ▸' })).toBeInTheDocument()
  })

  it('the panel footer Clear all filters clears only the five, leaving the search', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, frozenWallet])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    fireEvent.click(screen.getByRole('button', { name: 'Filters ▸' }))
    fireEvent.change(await screen.findByLabelText('Wallet'), { target: { value: '2' } })
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { walletId: 2 }),
    )
    withFakeTimers()
    fireEvent.change(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
      { target: { value: 'coffee' } },
    )
    await debounce()
    vi.useRealTimers()
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        walletId: 2,
        q: 'coffee',
      }),
    )

    // Footer: Clear all filters on the left, Export on the right — the
    // filtered line above carries Clear all only, so the footer is
    // Export's one home, always there while the panel is open.
    const clearFilters = screen.getByRole('button', { name: 'Clear all filters' })
    const footer = clearFilters.parentElement as HTMLElement
    expect(within(footer).getByRole('button', { name: 'Export to Excel' })).toBeInTheDocument()
    fireEvent.click(clearFilters)

    // Only the five reset: the search keeps filtering, and the footer
    // keeps its Export while losing Clear all filters.
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { q: 'coffee' }),
    )
    expect(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
    ).toHaveValue('coffee')
    expect(
      screen.queryByRole('button', { name: 'Remove Old Card filter' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Clear all filters' }),
    ).not.toBeInTheDocument()
    expect(within(footer).getByRole('button', { name: 'Export to Excel' })).toBeInTheDocument()
    // The panel is still open, so the toggle reads ▾ — with no count now.
    expect(screen.getByRole('button', { name: 'Filters ▾' })).toBeInTheDocument()
  })

  it('header actions: Import is a muted text link left of New transaction', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    const importButton = screen.getByRole('button', { name: 'Import' })
    const newTransaction = screen.getByRole('button', { name: 'New transaction' })
    expect(
      importButton.compareDocumentPosition(newTransaction) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    // Demoted from the bordered button it was: a text link, no border and
    // no background, next to the unchanged primary button. Export left the
    // header entirely — with no filter set and the panel closed, nothing
    // offers it.
    expect(importButton.className).not.toMatch(/border|bg-/)
    expect(screen.queryByRole('button', { name: 'Export to Excel' })).not.toBeInTheDocument()
  })
})

describe('TransactionsScreen type and Uncategorized filters (issue #136)', () => {
  /** Pick an option of a panel select by what the user reads, never by the
   * value the screen happens to give it. */
  const choose = (label: string, option: string) => {
    const select = screen.getByLabelText(label)
    const target = within(select).getByRole('option', { name: option }) as HTMLOptionElement
    fireEvent.change(select, { target: { value: target.value } })
  }
  const option = (label: string, name: string) =>
    within(screen.getByLabelText(label)).getByRole('option', { name }) as HTMLOptionElement
  const selectedOption = (label: string) =>
    (screen.getByLabelText(label) as HTMLSelectElement).selectedOptions[0].textContent

  const openPanel = async () => {
    fetchCategoriesMock.mockResolvedValue([foodCategory, salaryCategory])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)
    fireEvent.click(screen.getByRole('button', { name: 'Filters ▸' }))
    await screen.findByLabelText('Type')
  }

  it('with neither chosen offers every type and the Categories of both types, all selectable', async () => {
    await openPanel()

    expect(selectedOption('Type')).toBe('All types')
    for (const name of ['All types', 'Expense', 'Income', 'Transfer', 'Opening Balance']) {
      expect(option('Type', name)).toBeEnabled()
    }
    expect(selectedOption('Category')).toBe('All categories')
    expect(screen.getByLabelText('Category')).toBeEnabled()
    for (const name of ['All categories', 'Uncategorized', 'Food', 'Salary']) {
      expect(option('Category', name)).toBeEnabled()
    }
    // Nothing chosen sends nothing: the ledger as it always was.
    expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {})
  })

  it('a chosen Type refetches with it and shows a chip whose ✕ clears it', async () => {
    await openPanel()

    choose('Type', 'Transfer')
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { type: 'transfer' }),
    )

    fireEvent.click(screen.getByRole('button', { name: 'Remove Transfer filter' }))
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}))
    expect(selectedOption('Type')).toBe('All types')
    expect(
      screen.queryByRole('button', { name: 'Remove Transfer filter' }),
    ).not.toBeInTheDocument()
  })

  it('Uncategorized in the Category filter refetches with it and shows the Category chip', async () => {
    await openPanel()

    choose('Category', 'Uncategorized')
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { uncategorized: true }),
    )

    fireEvent.click(screen.getByRole('button', { name: 'Remove Uncategorized filter' }))
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}))
    expect(selectedOption('Category')).toBe('All categories')
  })

  it('both clear-all actions clear the Type and Uncategorized', async () => {
    await openPanel()

    choose('Type', 'Income')
    choose('Category', 'Uncategorized')
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        type: 'income',
        uncategorized: true,
      }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Clear all filters' }))
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}))
    expect(selectedOption('Type')).toBe('All types')
    expect(selectedOption('Category')).toBe('All categories')

    choose('Type', 'Expense')
    choose('Category', 'Uncategorized')
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        type: 'expense',
        uncategorized: true,
      }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Clear all' }))
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}))
    expect(selectedOption('Type')).toBe('All types')
    expect(selectedOption('Category')).toBe('All categories')
  })

  it('a chosen Type leaves only its own Categories selectable, greyed not hidden', async () => {
    await openPanel()

    choose('Type', 'Expense')
    expect(option('Category', 'Food')).toBeEnabled()
    expect(option('Category', 'Salary')).toBeDisabled()
    expect(option('Category', 'All categories')).toBeEnabled()
    expect(option('Category', 'Uncategorized')).toBeEnabled()

    choose('Type', 'Income')
    expect(option('Category', 'Food')).toBeDisabled()
    expect(option('Category', 'Salary')).toBeEnabled()
  })

  it('Transfer and Opening Balance disable the Category filter and reset it', async () => {
    await openPanel()

    for (const type of ['Transfer', 'Opening Balance']) {
      choose('Type', 'All types')
      choose('Category', 'Food')
      choose('Type', type)

      expect(screen.getByLabelText('Category')).toBeDisabled()
      expect(selectedOption('Category')).toBe('All categories')
      expect(
        screen.queryByRole('button', { name: 'Remove Food filter' }),
      ).not.toBeInTheDocument()
    }
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        type: 'opening_balance',
      }),
    )

    // Back to a type that takes a Category: the filter is usable again.
    choose('Type', 'Expense')
    expect(screen.getByLabelText('Category')).toBeEnabled()
  })

  it('a chosen Category leaves only its own type selectable, and does not set it', async () => {
    await openPanel()

    choose('Category', 'Salary')
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { categoryId: 2 }),
    )
    expect(selectedOption('Type')).toBe('All types')
    expect(option('Type', 'All types')).toBeEnabled()
    expect(option('Type', 'Income')).toBeEnabled()
    for (const name of ['Expense', 'Transfer', 'Opening Balance']) {
      expect(option('Type', name)).toBeDisabled()
    }
  })

  it('Uncategorized leaves Expense and Income selectable', async () => {
    await openPanel()

    choose('Category', 'Uncategorized')
    expect(option('Type', 'All types')).toBeEnabled()
    expect(option('Type', 'Expense')).toBeEnabled()
    expect(option('Type', 'Income')).toBeEnabled()
    expect(option('Type', 'Transfer')).toBeDisabled()
    expect(option('Type', 'Opening Balance')).toBeDisabled()
  })

  it('the Export carries the Type and Uncategorized like the list', async () => {
    await openPanel()

    choose('Type', 'Expense')
    choose('Category', 'Uncategorized')
    fireEvent.click(screen.getByRole('button', { name: 'Export to Excel' }))

    await waitFor(() =>
      expect(exportTransactionsMock).toHaveBeenCalledWith('', {
        type: 'expense',
        uncategorized: true,
      }),
    )
  })

  it.each<[string, LedgerFilterRequest, Record<string, number>]>([
    ['Wallet', { kind: 'wallet', id: 1 }, { walletId: 1 }],
    ['Category', { kind: 'category', id: 2 }, { categoryId: 2 }],
    ['Recurring Cost', { kind: 'recurring-cost', id: 11 }, { recurringCostId: 11 }],
    ['Recurring Income', { kind: 'recurring-income', id: 12 }, { recurringIncomeId: 12 }],
  ])('a %s Ledger jump clears a previously set Type', async (_name, request, expected) => {
    fetchRecurringCostsMock.mockResolvedValue([rentCost])
    fetchRecurringIncomesMock.mockResolvedValue([salaryIncome])
    await openPanel()
    choose('Type', 'Expense')
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { type: 'expense' }),
    )

    act(() => {
      sendLedgerRequest(request)
    })

    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', expected),
    )
    expect(
      screen.queryByRole('button', { name: 'Remove Expense filter' }),
    ).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Filters ▸' }))
    expect(selectedOption('Type')).toBe('All types')
  })
})

describe('TransactionsScreen export (US 7.3)', () => {
  it('downloads the full ledger from the panel footer when nothing is filtered', async () => {
    const createObjectURL = vi.fn(() => 'blob:export')
    const revokeObjectURL = vi.fn()
    // Restore URL by hand instead of unstubAllGlobals: the file-wide
    // IntersectionObserver stub (beforeAll) must survive this test.
    const realURL = URL
    vi.stubGlobal('URL', { ...realURL, createObjectURL, revokeObjectURL })
    // Mutated by the click spy (a closure assignment would not widen the
    // outer flow's narrowing), so the read below stays typed.
    const downloaded = { href: '', name: '' }
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(function (this: HTMLAnchorElement) {
        downloaded.href = this.href
        downloaded.name = this.download
      })

    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)
    // The panel footer's Export is always there once the panel opens; with
    // nothing set this is the full-ledger export path.
    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    fireEvent.click(await screen.findByRole('button', { name: 'Export to Excel' }))

    await waitFor(() => expect(exportTransactionsMock).toHaveBeenCalledWith('', {}))
    expect(createObjectURL).toHaveBeenCalledWith(expect.any(Blob))
    expect(downloaded.name).toBe('budjetame-2026-08-23.xlsx')
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:export')

    click.mockRestore()
    vi.stubGlobal('URL', realURL)
  })

  it('downloads the current filtered view from the panel footer', async () => {
    // Frozen Wallets are fetched explicitly so the dropdown can offer them;
    // override before render, so the select has the option when the change
    // fires.
    fetchWalletsMock.mockResolvedValue([wallet, frozenWallet])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    // Set a filter through the panel...
    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    fireEvent.change(await screen.findByLabelText('Wallet'), {
      target: { value: '2' },
    })
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { walletId: 2 }),
    )
    // ...and export from the footer while it stays open: the only Export,
    // with the panel closed the filtered line offers none (covered above).
    fireEvent.click(screen.getByRole('button', { name: 'Export to Excel' }))

    await waitFor(() =>
      expect(exportTransactionsMock).toHaveBeenCalledWith('', { walletId: 2 }),
    )
  })

  it('shows an error banner when the export fails', async () => {
    exportTransactionsMock.mockRejectedValue(
      new ApiError('Could not export transactions', 500),
    )

    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)
    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    fireEvent.click(await screen.findByRole('button', { name: 'Export to Excel' }))

    expect(
      await screen.findByText(/could not export transactions/i),
    ).toHaveAttribute('role', 'alert')
  })

  it('hides Import, New transaction, and Export while the import draft is open', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)
    fireEvent.click(screen.getByRole('button', { name: 'Import' }))

    // The draft replaces the whole chrome, header actions included.
    expect(screen.queryByRole('button', { name: 'Import' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New transaction' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Export to Excel' })).not.toBeInTheDocument()
  })
})

describe('TransactionsScreen ledger jump (issue #90)', () => {
  /** Fake timers scoped to setTimeout/clearTimeout only, so promises and
   * React's scheduler keep running normally (same as the search suite). */
  const debounce = async () => {
    act(() => {
      vi.advanceTimersByTime(300)
    })
  }
  const withFakeTimers = () => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })

  it('first visit with a request pending: the initial fetch carries the filter and the request is consumed once', async () => {
    const onConsumed = vi.fn()
    // A wallet with no transactions: the seeded filter is visible in what
    // the screen renders, not just in the request.
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}) =>
      filters.walletId === 2 ? { items: [], next_cursor: null } : page1,
    )
    const view = renderWithIntl(
      <Harness initialRequest={{ kind: 'wallet', id: 2 }} onConsumed={onConsumed} />,
    )

    // Initial state applied the request: the one mount fetch already asks
    // for wallet 2 — no unfiltered fetch first, no apply-then-refetch.
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenCalledTimes(1))
    expect(fetchTransactionsMock).toHaveBeenCalledWith('', { walletId: 2 })
    expect(
      await screen.findByText('No transactions match these filters.'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Coffee/)).not.toBeInTheDocument()

    // Consumed exactly once on mount: the shell's pending is cleared...
    await waitFor(() => expect(onConsumed).toHaveBeenCalledTimes(1))
    // ...so a later render of the still-mounted screen never reapplies it.
    fetchTransactionsMock.mockClear()
    view.rerender(
      <Harness initialRequest={{ kind: 'wallet', id: 2 }} onConsumed={onConsumed} />,
    )
    await act(async () => {})
    expect(fetchTransactionsMock).not.toHaveBeenCalled()
    expect(onConsumed).toHaveBeenCalledTimes(1)
  })

  it('a request while mounted replaces the whole filter state, clears the search, closes the bar, and refetches once', async () => {
    fetchWalletsMock.mockResolvedValue([
      wallet,
      { ...wallet, id: 2, name: 'Bank', type: 'checking' },
    ])
    fetchCategoriesMock.mockResolvedValue([foodCategory])
    fetchRecurringCostsMock.mockResolvedValue([rentCost])
    // The jumped-to Category has no transactions: the replaced state shows
    // in what the screen renders, not just in the request.
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}) =>
      filters.categoryId === 5 ? { items: [], next_cursor: null } : page1,
    )
    const onConsumed = vi.fn()
    renderWithIntl(<Harness onConsumed={onConsumed} />)
    await screen.findByText(/Coffee/)

    // Dirty every piece of state the jump must replace: an open Filters
    // bar with a wallet, both dates, a recurring definition, a category...
    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    fireEvent.change(await screen.findByLabelText('Wallet'), { target: { value: '2' } })
    fireEvent.change(await screen.findByLabelText('From'), {
      target: { value: '2026-01-01' },
    })
    fireEvent.change(await screen.findByLabelText('To'), {
      target: { value: '2026-01-31' },
    })
    fireEvent.change(await screen.findByLabelText('Recurring'), {
      target: { value: 'cost:11' },
    })
    fireEvent.change(await screen.findByLabelText('Category'), { target: { value: '1' } })
    // ...and a debounced search needle.
    withFakeTimers()
    fireEvent.change(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
      { target: { value: 'coffee' } },
    )
    await debounce()
    vi.useRealTimers()
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        walletId: 2,
        fromDate: '2026-01-01',
        toDate: '2026-01-31',
        recurringCostId: 11,
        categoryId: 1,
        q: 'coffee',
      }),
    )

    // The jump arrives: every filter resets except the jumped-to Category,
    // the search clears, the bar closes, and the first page refetches once.
    fetchTransactionsMock.mockClear()
    act(() => {
      sendLedgerRequest({ kind: 'category', id: 5 })
    })

    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { categoryId: 5 }),
    )
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(1)
    expect(
      await screen.findByText('No transactions match these filters.'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Coffee/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /filters/i })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
    expect(screen.queryByLabelText('Wallet')).not.toBeInTheDocument()
    expect(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
    ).toHaveValue('')
    expect(onConsumed).toHaveBeenCalledTimes(1)
  })

  it('a newer request replaces one still pending, applying only the latest', async () => {
    const onConsumed = vi.fn()
    renderWithIntl(<Harness onConsumed={onConsumed} />)
    await screen.findByText(/Coffee/)
    fetchTransactionsMock.mockClear()

    // Two jumps back to back, before the first is consumed: the shell's
    // pending slot holds one request, so the second replaces the first —
    // only it applies, exactly once.
    act(() => {
      sendLedgerRequest({ kind: 'wallet', id: 2 })
      sendLedgerRequest({ kind: 'category', id: 5 })
    })

    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { categoryId: 5 }),
    )
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(1)
    expect(fetchTransactionsMock).not.toHaveBeenCalledWith('', { walletId: 2 })
    expect(onConsumed).toHaveBeenCalledTimes(1)
  })

  it('a request while an Import Draft is open applies underneath and is there when the draft closes', async () => {
    fetchWalletsMock.mockResolvedValue([wallet, frozenWallet])
    // A wallet-2 Transaction: after the draft closes, the ledger shows the
    // jump's filter was applied — not lost while the draft covered it.
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}) =>
      filters.walletId === 2
        ? {
            items: [
              { ...baseTransaction, id: 4, wallet_id: 2, description: 'Frozen lunch' },
            ],
            next_cursor: null,
          }
        : page1,
    )
    const onConsumed = vi.fn()
    renderWithIntl(<Harness onConsumed={onConsumed} />)
    await screen.findByText(/Coffee/)

    // Open the Import Draft: the screen swaps to the Import screen.
    fireEvent.click(screen.getByRole('button', { name: 'Import' }))
    expect(await screen.findByRole('heading', { name: 'Import' })).toBeInTheDocument()

    // The jump arrives while the draft is open: it applies underneath (one
    // filtered refetch) and the Import screen keeps showing.
    fetchTransactionsMock.mockClear()
    act(() => {
      sendLedgerRequest({ kind: 'wallet', id: 2 })
    })
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { walletId: 2 }),
    )
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('heading', { name: 'Import' })).toBeInTheDocument()
    expect(onConsumed).toHaveBeenCalledTimes(1)

    // Exit the draft: the ledger appears already filtered.
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(await screen.findByText(/Frozen lunch/)).toBeInTheDocument()
    expect(screen.queryByText(/Coffee/)).not.toBeInTheDocument()
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(1)
  })

  it('first visit with a Recurring Cost request pending: the initial fetch carries that filter (ADR-0026)', async () => {
    const onConsumed = vi.fn()
    fetchRecurringCostsMock.mockResolvedValue([rentCost])
    // The jumped-to definition has no linked Transactions: the seeded
    // filter is visible in what the screen renders, not just in the
    // request.
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}) =>
      filters.recurringCostId === 11 ? { items: [], next_cursor: null } : page1,
    )
    const view = renderWithIntl(
      <Harness
        initialRequest={{ kind: 'recurring-cost', id: 11 }}
        onConsumed={onConsumed}
      />,
    )

    // Initial state applied the request: the one mount fetch already asks
    // for recurring cost 11 — no unfiltered fetch first.
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenCalledTimes(1))
    expect(fetchTransactionsMock).toHaveBeenCalledWith('', { recurringCostId: 11 })
    expect(
      await screen.findByText('No transactions match these filters.'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Coffee/)).not.toBeInTheDocument()
    // The filtered line shows the definition's chip once the lists land,
    // and the panel's Recurring select carries the seed.
    expect(
      await screen.findByRole('button', { name: 'Remove Rent filter' }),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /^Filters/ }))
    expect(await screen.findByLabelText('Recurring')).toHaveValue('cost:11')
    fireEvent.click(screen.getByRole('button', { name: /^Filters/ }))

    // Consumed exactly once on mount: the shell's pending is cleared, so a
    // later render of the still-mounted screen never reapplies it.
    await waitFor(() => expect(onConsumed).toHaveBeenCalledTimes(1))
    fetchTransactionsMock.mockClear()
    view.rerender(
      <Harness
        initialRequest={{ kind: 'recurring-cost', id: 11 }}
        onConsumed={onConsumed}
      />,
    )
    await act(async () => {})
    expect(fetchTransactionsMock).not.toHaveBeenCalled()
    expect(onConsumed).toHaveBeenCalledTimes(1)
  })

  it('a Recurring Income request while mounted replaces the whole filter state and refetches once (ADR-0026)', async () => {
    fetchWalletsMock.mockResolvedValue([
      wallet,
      { ...wallet, id: 2, name: 'Bank', type: 'checking' },
    ])
    fetchCategoriesMock.mockResolvedValue([foodCategory])
    fetchRecurringIncomesMock.mockResolvedValue([salaryIncome])
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}) =>
      filters.recurringIncomeId === 12 ? { items: [], next_cursor: null } : page1,
    )
    const onConsumed = vi.fn()
    renderWithIntl(<Harness onConsumed={onConsumed} />)
    await screen.findByText(/Coffee/)

    // Dirty every piece of state the jump must replace: an open Filters
    // bar with a wallet, both dates, a category, and the search.
    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    fireEvent.change(await screen.findByLabelText('Wallet'), { target: { value: '2' } })
    fireEvent.change(await screen.findByLabelText('From'), {
      target: { value: '2026-01-01' },
    })
    fireEvent.change(await screen.findByLabelText('To'), {
      target: { value: '2026-01-31' },
    })
    fireEvent.change(await screen.findByLabelText('Category'), { target: { value: '1' } })
    withFakeTimers()
    fireEvent.change(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
      { target: { value: 'coffee' } },
    )
    await debounce()
    vi.useRealTimers()

    // The jump arrives: only the recurring filter survives — the whole
    // filter state replaced by the jumped-to income — the search clears,
    // the bar closes, and the first page refetches once.
    fetchTransactionsMock.mockClear()
    act(() => {
      sendLedgerRequest({ kind: 'recurring-income', id: 12 })
    })

    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', {
        recurringIncomeId: 12,
      }),
    )
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(1)
    expect(
      await screen.findByText('No transactions match these filters.'),
    ).toBeInTheDocument()
    // The jump replaced the whole state: the filtered line shows Salary's
    // chip, and the bar is closed again (no wallet, no search).
    expect(
      await screen.findByRole('button', { name: 'Remove Salary filter' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /filters/i })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
    expect(screen.queryByLabelText('Wallet')).not.toBeInTheDocument()
    expect(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
    ).toHaveValue('')
    // Re-opening the bar shows the seeded select values: the recurring
    // filter set to the jumped-to income, everything else cleared.
    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    expect(await screen.findByLabelText('Recurring')).toHaveValue('income:12')
    expect(screen.getByLabelText('Wallet')).toHaveValue('')
    expect(onConsumed).toHaveBeenCalledTimes(1)
  })
})

describe('TransactionsScreen dashboard pie ledger jump (issue #137)', () => {
  const debounce = async () => {
    act(() => {
      vi.advanceTimersByTime(300)
    })
  }
  const empty = { items: [], next_cursor: null }

  beforeEach(() => {
    fetchCategoriesMock.mockResolvedValue([foodCategory, salaryCategory])
  })

  it('first visit with a dated Category request: the one mount fetch carries the Category and the range, and both chips clear on their own', async () => {
    fetchTransactionsMock.mockResolvedValue(empty)
    renderWithIntl(
      <Harness
        initialRequest={{
          kind: 'category',
          id: 1,
          range: { fromDate: '2026-12-01', toDate: '2026-12-31' },
        }}
      />,
    )

    // No unfiltered fetch first, no apply-then-refetch.
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenCalledTimes(1))
    expect(fetchTransactionsMock).toHaveBeenCalledWith('', {
      categoryId: 1,
      fromDate: '2026-12-01',
      toDate: '2026-12-31',
    })
    // The month shows through the ordinary date-range chip; no Type chip.
    expect(
      await screen.findByRole('button', { name: 'Remove Food filter' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Remove 2026-12-01 – 2026-12-31 filter' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Remove Expense filter' }),
    ).not.toBeInTheDocument()

    // Each chip clears alone: the dates first, the Category stays...
    fireEvent.click(
      screen.getByRole('button', { name: 'Remove 2026-12-01 – 2026-12-31 filter' }),
    )
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { categoryId: 1 }),
    )
    // ...then the Category.
    fireEvent.click(screen.getByRole('button', { name: 'Remove Food filter' }))
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}))
  })

  it('first visit with an Uncategorized request: the mount fetch carries Uncategorized, the Type and the range, with three clearable chips', async () => {
    fetchTransactionsMock.mockResolvedValue(empty)
    renderWithIntl(
      <Harness
        initialRequest={{
          kind: 'uncategorized',
          type: 'income',
          range: { fromDate: '2026-11-01', toDate: '2026-11-30' },
        }}
      />,
    )

    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenCalledTimes(1))
    expect(fetchTransactionsMock).toHaveBeenCalledWith('', {
      uncategorized: true,
      type: 'income',
      fromDate: '2026-11-01',
      toDate: '2026-11-30',
    })
    for (const label of ['Uncategorized', 'Income', '2026-11-01 – 2026-11-30']) {
      expect(
        screen.getByRole('button', { name: `Remove ${label} filter` }),
      ).toBeInTheDocument()
    }

    fireEvent.click(screen.getByRole('button', { name: 'Remove Income filter' }))
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        uncategorized: true,
        fromDate: '2026-11-01',
        toDate: '2026-11-30',
      }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Remove Uncategorized filter' }))
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        fromDate: '2026-11-01',
        toDate: '2026-11-30',
      }),
    )
    fireEvent.click(
      screen.getByRole('button', { name: 'Remove 2026-11-01 – 2026-11-30 filter' }),
    )
    await waitFor(() => expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {}))
  })

  it('a dated Category request while mounted replaces filters, Type and search, closes the panel, and refetches once', async () => {
    fetchWalletsMock.mockResolvedValue([wallet])
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)

    // Dirty what the jump must replace: an open panel with a Wallet, a
    // Type, other dates — and a debounced search.
    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    fireEvent.change(await screen.findByLabelText('Wallet'), { target: { value: '1' } })
    fireEvent.change(screen.getByLabelText('Type'), { target: { value: 'transfer' } })
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-01-01' } })
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-01-31' } })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    fireEvent.change(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
      { target: { value: 'coffee' } },
    )
    await debounce()
    vi.useRealTimers()
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', {
        walletId: 1,
        type: 'transfer',
        fromDate: '2026-01-01',
        toDate: '2026-01-31',
        q: 'coffee',
      }),
    )

    fetchTransactionsMock.mockClear()
    act(() => {
      sendLedgerRequest({
        kind: 'category',
        id: 2,
        range: { fromDate: '2026-12-01', toDate: '2026-12-31' },
      })
    })

    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', {
        categoryId: 2,
        fromDate: '2026-12-01',
        toDate: '2026-12-31',
      }),
    )
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('button', { name: /filters/i })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
    expect(screen.queryByLabelText('Wallet')).not.toBeInTheDocument()
    expect(
      screen.getByRole('searchbox', { name: 'Search transactions' }),
    ).toHaveValue('')
    expect(
      screen.getByRole('button', { name: 'Remove Salary filter' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Remove 2026-12-01 – 2026-12-31 filter' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Remove Transfer filter' }),
    ).not.toBeInTheDocument()
    // The panel's From/To are the ordinary date filter, now the month.
    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    expect(await screen.findByLabelText('From')).toHaveValue('2026-12-01')
    expect(screen.getByLabelText('To')).toHaveValue('2026-12-31')
    expect(screen.getByLabelText('Type')).toHaveValue('')
  })

  it('an Uncategorized request while mounted sets Uncategorized, the Type of the side and the range', async () => {
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)
    fetchTransactionsMock.mockClear()

    act(() => {
      sendLedgerRequest({
        kind: 'uncategorized',
        type: 'expense',
        range: { fromDate: '2026-12-01', toDate: '2026-12-31' },
      })
    })

    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', {
        uncategorized: true,
        type: 'expense',
        fromDate: '2026-12-01',
        toDate: '2026-12-31',
      }),
    )
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(1)
    for (const label of ['Uncategorized', 'Expense', '2026-12-01 – 2026-12-31']) {
      expect(
        screen.getByRole('button', { name: `Remove ${label} filter` }),
      ).toBeInTheDocument()
    }
  })

  it('a later jump without dates — the Categories screen — clears the dates and Type a dashboard jump left', async () => {
    fetchTransactionsMock.mockResolvedValue(empty)
    renderWithIntl(
      <Harness
        initialRequest={{
          kind: 'uncategorized',
          type: 'expense',
          range: { fromDate: '2026-12-01', toDate: '2026-12-31' },
        }}
      />,
    )
    await screen.findByRole('button', { name: 'Remove 2026-12-01 – 2026-12-31 filter' })
    fetchTransactionsMock.mockClear()

    act(() => {
      sendLedgerRequest({ kind: 'category', id: 1 })
    })

    // Exactly the Category: all time, no Type.
    await waitFor(() =>
      expect(fetchTransactionsMock).toHaveBeenCalledWith('', { categoryId: 1 }),
    )
    expect(fetchTransactionsMock).toHaveBeenCalledTimes(1)
    expect(
      screen.queryByRole('button', { name: 'Remove 2026-12-01 – 2026-12-31 filter' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Remove Expense filter' }),
    ).not.toBeInTheDocument()
  })
})

// --- Several Recurring links (ADR-0041, issue #165) -------------------

describe('TransactionsScreen Recurring links on a row (issue #165)', () => {
  const gasCost: RecurringCost = { ...rentCost, id: 13, name: 'Gas' }
  const bills = {
    ...baseTransaction,
    id: 21,
    description: 'Bills',
    links: [
      { id: 601, kind: 'cost', definition_id: 11, occurrence_date: '2026-08-01' },
      { id: 602, kind: 'cost', definition_id: 13, occurrence_date: '2026-08-01' },
      { id: 603, kind: 'cost', definition_id: 11, occurrence_date: '2026-09-01' },
    ],
  } as Transaction

  it('names every Recurring definition a Transaction pays, in the order of its links', async () => {
    fetchRecurringCostsMock.mockResolvedValue([rentCost, gasCost])
    fetchTransactionsMock.mockResolvedValue({ items: [bills, coffee], next_cursor: null })
    renderWithIntl(<Harness />)

    const row = (await screen.findByText(/Bills/)).closest('li') as HTMLElement
    expect(within(row).getByText('Recurring: Rent, Gas, Rent')).toBeInTheDocument()
    // A Transaction that pays nothing recurring says nothing about it.
    const plain = screen.getByText(/Coffee/).closest('li') as HTMLElement
    expect(within(plain).queryByText(/Recurring:/)).not.toBeInTheDocument()
  })

  it('lists the Transaction under each definition it pays', async () => {
    // The Recurring screen's linked-Transactions view is the ledger
    // filtered by one definition: the same Transaction answers both.
    fetchRecurringCostsMock.mockResolvedValue([rentCost, gasCost])
    fetchTransactionsMock.mockImplementation(async (_token, filters = {}) =>
      filters.recurringCostId === 11 || filters.recurringCostId === 13
        ? { items: [bills], next_cursor: null }
        : page1,
    )
    renderWithIntl(<Harness />)
    await screen.findByText(/Coffee/)
    fireEvent.click(screen.getByRole('button', { name: /filters/i }))
    const recurring = await screen.findByLabelText('Recurring')

    for (const [value, id] of [['cost:11', 11], ['cost:13', 13]] as const) {
      fireEvent.change(recurring, { target: { value } })
      await waitFor(() =>
        expect(fetchTransactionsMock).toHaveBeenLastCalledWith('', { recurringCostId: id }),
      )
      expect(await screen.findByText('Recurring: Rent, Gas, Rent')).toBeInTheDocument()
    }
  })

  it('opens the edit form on every link of the row', async () => {
    fetchRecurringCostsMock.mockResolvedValue([rentCost, gasCost])
    fetchTransactionsMock.mockResolvedValue({ items: [bills], next_cursor: null })
    renderWithIntl(<Harness />)

    fireEvent.click(await screen.findByText(/Bills/))
    const dialog = await screen.findByRole('dialog', { name: 'Edit transaction' })

    expect(within(dialog).getByLabelText('Recurring Cost')).toHaveDisplayValue('Rent')
    expect(within(dialog).getByLabelText('Recurring Cost 2')).toHaveDisplayValue('Gas')
    expect(within(dialog).getByLabelText('Recurring Cost 3')).toHaveDisplayValue('Rent')
    expect(within(dialog).getByText('Pays the occurrence of 2026-09-01.')).toBeInTheDocument()
  })
})
