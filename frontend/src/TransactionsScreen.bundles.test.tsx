/** A Shared Expense the Assistant wrote, on the ledger screen (issue #161,
 * ADR-0040): its Draft Transactions — my Share as an Expense and a
 * Transfer per Contact Wallet, sharing one bundle key — are one card with
 * the paying Wallet and the Category chosen once, one Approve and one
 * Discard. A bundle the server cannot save opens the Shared Expense form
 * pre-filled. The api barrel is mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { TransactionsScreen } from './TransactionsScreen'
import { renderWithIntl } from './test/renderWithIntl'
import { useImportDraft } from './importDraft'
import type { Category, DraftTransaction, Wallet } from './api'

vi.mock('./api', () => {
  class ApiError extends Error {
    status: number
    code: string | null
    params: Record<string, string> | null = null
    constructor(message: string, status: number, code: string | null = null) {
      super(message)
      this.status = status
      this.code = code
    }
  }
  return {
    ApiError,
    TOKEN_KEY: 'budjetame.token',
    PAGE_LIMIT: 50,
    apiErrorMessage: (_error: unknown, _conflict: string, fallback: string) => fallback,
    formatEuros: (value: string) => `€${value}`,
    formatLedgerDate: (value: string) => value,
    fetchWallets: vi.fn(),
    fetchCategories: vi.fn(),
    fetchRecurringCosts: vi.fn(),
    fetchRecurringIncomes: vi.fn(),
    fetchTransactions: vi.fn(),
    fetchDraftTransactions: vi.fn(),
    discardDraftTransaction: vi.fn(),
    approveDraftTransaction: vi.fn(),
    approveDraftChange: vi.fn(),
    approveDraftBundle: vi.fn(),
    discardDraftBundle: vi.fn(),
    saveSharedExpense: vi.fn(),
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

vi.mock('./MapPicker', () => ({
  MapPicker: () => null,
}))

import {
  ApiError,
  approveDraftBundle,
  discardDraftBundle,
  fetchCategories,
  fetchDraftTransactions,
  fetchRecurringCosts,
  fetchRecurringIncomes,
  fetchTransactions,
  fetchWallets,
} from './api'

const approveMock = vi.mocked(approveDraftBundle)
const discardMock = vi.mocked(discardDraftBundle)

const createdAt = '2026-08-01T10:00:00Z'
const KEY = 'shared-expense:abc'

const wallets: Wallet[] = [
  { id: 1, name: 'Intesa', type: 'checking', balance: '1200.00', frozen: false, created_at: createdAt },
  { id: 3, name: 'Cash', type: 'cash', balance: '50.00', frozen: false, created_at: createdAt },
  { id: 2, name: 'Marco', type: 'contact', balance: '0.00', frozen: false, created_at: createdAt },
  { id: 4, name: 'Chicca', type: 'contact', balance: '0.00', frozen: false, created_at: createdAt },
]

const categories: Category[] = [
  { id: 7, name: 'Eating out', type: 'expense', color: '#ef4444', created_at: createdAt } as Category,
]

function line(id: number, fields: Partial<DraftTransaction>): DraftTransaction {
  return {
    id,
    type: 'expense',
    amount: '20.00',
    date: '2026-12-03',
    wallet_id: null,
    source_wallet_id: null,
    destination_wallet_id: null,
    category_id: null,
    recurring_cost_id: null,
    recurring_income_id: null,
    description: 'Dinner',
    origin: 'assistant',
    purpose: 'new',
    bundle_key: KEY,
    bundle_kind: 'shared_expense',
    entered_by: null,
    own_wallet_field: null,
    created_at: createdAt,
    ...fields,
  }
}

/** "I paid 60 for dinner with Marco and Chicca", the paying Wallet not said. */
const dinner = [
  line(50, {}),
  line(51, { type: 'transfer', destination_wallet_id: 2 }),
  line(52, { type: 'transfer', destination_wallet_id: 4 }),
]

function Harness() {
  const importState = useImportDraft()
  return (
    <TransactionsScreen
      importState={importState}
      pendingLedgerRequest={null}
      onConsumeLedgerRequest={() => {}}
    />
  )
}

beforeEach(() => {
  vi.mocked(fetchWallets).mockResolvedValue(wallets)
  vi.mocked(fetchCategories).mockResolvedValue(categories)
  vi.mocked(fetchTransactions).mockResolvedValue({ items: [], next_cursor: null })
  vi.mocked(fetchRecurringCosts).mockResolvedValue([])
  vi.mocked(fetchRecurringIncomes).mockResolvedValue([])
  vi.mocked(fetchDraftTransactions).mockResolvedValue(dinner)
})

afterEach(() => {
  vi.clearAllMocks()
})

async function card() {
  const block = await screen.findByRole('region', { name: 'Drafts' })
  const [only] = within(block).getAllByRole('article')
  return { block, card: only }
}

describe('a Shared Expense the Assistant wrote', () => {
  it('is one card listing its lines, with one Approve and one Discard', async () => {
    renderWithIntl(<Harness />)
    const { block, card: bundle } = await card()

    expect(within(block).getByRole('heading')).toHaveTextContent('Drafts (1)')
    const lines = within(within(bundle).getByRole('list', { name: 'Lines' })).getAllByRole(
      'listitem',
    )
    expect(lines.map((item) => item.textContent)).toEqual([
      'Expense · your share-€20.00',
      'Transfer → Marco€20.00',
      'Transfer → Chicca€20.00',
    ])
    expect(within(bundle).getAllByRole('button', { name: 'Approve' })).toHaveLength(1)
    expect(within(bundle).getAllByRole('button', { name: 'Discard' })).toHaveLength(1)
    expect(within(bundle).queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument()
  })

  it('approves whole with the paying Wallet and the Category chosen once', async () => {
    approveMock.mockImplementation(async () => {
      vi.mocked(fetchDraftTransactions).mockResolvedValue([])
      return { transactions: [], warning: false }
    })
    renderWithIntl(<Harness />)
    const { card: bundle } = await card()

    fireEvent.click(within(bundle).getByRole('button', { name: 'Approve' }))
    expect(await within(bundle).findByText('Choose a wallet.')).toBeInTheDocument()
    expect(approveMock).not.toHaveBeenCalled()

    fireEvent.change(within(bundle).getByLabelText('Paid with'), { target: { value: '3' } })
    fireEvent.change(within(bundle).getByLabelText('Category of your share'), {
      target: { value: '7' },
    })
    fireEvent.click(within(bundle).getByRole('button', { name: 'Approve' }))

    await waitFor(() =>
      expect(approveMock).toHaveBeenCalledWith('', KEY, { walletId: 3, categoryId: 7 }),
    )
    await waitFor(() =>
      expect(screen.queryByRole('region', { name: 'Drafts' })).not.toBeInTheDocument(),
    )
  })

  it('discards every line at once', async () => {
    discardMock.mockResolvedValue(undefined)
    renderWithIntl(<Harness />)
    const { card: bundle } = await card()

    fireEvent.click(within(bundle).getByRole('button', { name: 'Discard' }))

    expect(discardMock).toHaveBeenCalledWith('', KEY)
    await waitFor(() =>
      expect(screen.queryByRole('region', { name: 'Drafts' })).not.toBeInTheDocument(),
    )
  })

  it('opens the Shared Expense form pre-filled when the bundle cannot be saved, and saves through Approve', async () => {
    vi.mocked(fetchDraftTransactions).mockResolvedValue([
      line(60, { amount: '15.00', wallet_id: 1 }),
      line(61, { type: 'transfer', amount: '25.00', source_wallet_id: 1, destination_wallet_id: null }),
    ])
    approveMock
      .mockRejectedValueOnce(new ApiError('incomplete', 422, 'draft.bundle_incomplete'))
      .mockResolvedValueOnce({ transactions: [], warning: false })
    renderWithIntl(<Harness />, { locale: 'it' })
    const block = await screen.findByRole('region', { name: 'Bozze' })

    fireEvent.click(within(block).getByRole('button', { name: 'Approva' }))

    const dialog = await screen.findByRole('dialog')
    expect(
      within(dialog).getByText(
        'A questa spesa condivisa manca un importo, una data o una persona: completala nel modulo.',
      ),
    ).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Importo (€)')).toHaveValue('40.00')
    expect(within(dialog).getByLabelText('Data')).toHaveValue('2026-12-03')
    expect(within(dialog).getByLabelText('Pagata con')).toHaveValue('1')
    // Typed Shares: mine is 15, the person still to choose had 25.
    expect(within(dialog).getByLabelText('La tua quota')).toHaveValue('15.00')

    // The person still to choose is added, then gets their Share.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Aggiungi Marco' }))
    fireEvent.change(within(dialog).getByLabelText('Quota di Marco'), {
      target: { value: '25' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Salva' }))

    await waitFor(() =>
      expect(approveMock).toHaveBeenLastCalledWith('', KEY, {
        sharedExpense: expect.objectContaining({
          amount: '40.00',
          walletId: 1,
          contactWalletIds: [2],
          myShare: '15.00',
          contactShares: ['25.00'],
        }),
      }),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it("says a line's ledger rule from the catalog in the form it opens", async () => {
    approveMock.mockRejectedValueOnce(
      new ApiError('A Category attaches only…', 422, 'transaction.category_type'),
    )
    renderWithIntl(<Harness />)
    const { card: bundle } = await card()
    fireEvent.change(within(bundle).getByLabelText('Paid with'), { target: { value: '1' } })

    fireEvent.click(within(bundle).getByRole('button', { name: 'Approve' }))

    const dialog = await screen.findByRole('dialog')
    expect(
      within(dialog).getByText('The category is not of this kind of transaction.'),
    ).toBeInTheDocument()
    expect(within(dialog).queryByText('A Category attaches only…')).not.toBeInTheDocument()
  })
})
