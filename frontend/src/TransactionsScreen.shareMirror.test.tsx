/** A Share on the ledger screen (issue #157, ADR-0040). What a linked
 * person paid for me with the Shared Expense form arrives as a Draft
 * Expense of my Share on my Contact Wallet for them, with the Description:
 * its form keeps the type, amount, date and that Wallet, and leaves the
 * Category mine to choose. The api barrel is mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { TransactionsScreen } from './TransactionsScreen'
import { renderWithIntl } from './test/renderWithIntl'
import { useImportDraft } from './importDraft'
import type { Category, DraftTransaction, Transaction, Wallet } from './api'

vi.mock('./api', () => {
  class ApiError extends Error {
    status: number
    code: string | null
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
  approveDraftTransaction,
  fetchCategories,
  fetchDraftTransactions,
  fetchRecurringCosts,
  fetchRecurringIncomes,
  fetchTransactions,
  fetchWallets,
} from './api'

const approveMock = vi.mocked(approveDraftTransaction)

const createdAt = '2026-08-01T10:00:00Z'

const wallets: Wallet[] = [
  { id: 1, name: 'Intesa', type: 'checking', balance: '1200.00', frozen: false, created_at: createdAt },
  {
    id: 2,
    name: 'Ame',
    type: 'contact',
    balance: '0.00',
    frozen: false,
    linked: true,
    linked_name: 'Ame',
    created_at: createdAt,
  },
]

const categories: Category[] = [
  { id: 7, name: 'Eating out', type: 'expense', color: '#ef4444', created_at: createdAt } as Category,
]

/** Marco's Share of the dinner Ame paid: twenty euros spent on his
 * Contact Wallet for Ame, the Category his to choose. */
const share: DraftTransaction = {
  id: 40,
  type: 'expense',
  amount: '20.00',
  date: '2026-12-03',
  wallet_id: 2,
  source_wallet_id: null,
  destination_wallet_id: null,
  category_id: null,
  recurring_cost_id: null,
  recurring_income_id: null,
  description: "Dinner at Gino's",
  origin: 'mirror',
  purpose: 'new',
  bundle_key: 'mirror:def',
  entered_by: 'Ame',
  own_wallet_field: null,
  created_at: createdAt,
}

const approved: Transaction = {
  id: 9,
  type: 'expense',
  amount: '20.00',
  date: '2026-12-03',
  wallet_id: 2,
  source_wallet_id: null,
  destination_wallet_id: null,
  category_id: 7,
  recurring_cost_id: null,
  recurring_income_id: null,
  description: "Dinner at Gino's",
  latitude: null,
  longitude: null,
  place_name: null,
  place_id: null,
  occurrence_date: null,
  mirror_role: 'twin',
  mirror_state: null,
  warning: false,
  created_at: createdAt,
}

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
  vi.mocked(fetchDraftTransactions).mockResolvedValue([share])
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('a Share a linked person paid for me', () => {
  it('is pinned as an Expense on my Contact Wallet for them, with its Description and no Discard', async () => {
    renderWithIntl(<Harness />)

    const block = await screen.findByRole('region', { name: 'Drafts' })
    const [row] = within(block).getAllByRole('listitem')
    expect(row).toHaveTextContent("Dinner at Gino's")
    expect(row).toHaveTextContent('2026-12-03 · Ame')
    expect(within(row).getByText('-€20.00')).toBeInTheDocument()
    expect(row).toHaveTextContent('Ame recorded this with you')
    expect(within(row).queryByRole('button', { name: 'Discard' })).not.toBeInTheDocument()
  })

  it('opens a form that keeps the Wallet and leaves the Category mine to choose', async () => {
    approveMock.mockResolvedValue(approved)
    renderWithIntl(<Harness />)
    const block = await screen.findByRole('region', { name: 'Drafts' })

    fireEvent.click(within(block).getByRole('button', { name: 'Edit' }))

    const dialog = await screen.findByRole('dialog', { name: 'New transaction' })
    expect(within(dialog).getByRole('button', { name: 'Transfer' })).toBeDisabled()
    expect(within(dialog).getByLabelText('Amount (€)')).toBeDisabled()
    expect(within(dialog).getByLabelText('Date')).toBeDisabled()
    expect(within(dialog).getByLabelText('Wallet')).toBeDisabled()
    expect(within(dialog).getByLabelText('Wallet')).toHaveValue('2')
    expect(within(dialog).getByLabelText('Category')).toBeEnabled()

    fireEvent.change(within(dialog).getByLabelText('Category'), { target: { value: '7' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save transaction' }))

    await waitFor(() =>
      expect(approveMock).toHaveBeenLastCalledWith(
        '',
        40,
        expect.objectContaining({
          type: 'expense',
          amount: '20.00',
          date: '2026-12-03',
          walletId: 2,
          categoryId: 7,
          description: "Dinner at Gino's",
        }),
      ),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('asks me to check the Category, not to pick a Wallet, when one tap is refused', async () => {
    approveMock.mockRejectedValueOnce(new ApiError('Frozen Wallets are read-only', 422))
    renderWithIntl(<Harness />, { locale: 'it' })
    const block = await screen.findByRole('region', { name: 'Bozze' })

    fireEvent.click(within(block).getByRole('button', { name: 'Approva' }))

    const dialog = await screen.findByRole('dialog')
    expect(
      within(dialog).getByText('Scegli la tua categoria per questa quota, poi salva.'),
    ).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Categoria')).toBeEnabled()
    expect(within(dialog).getByLabelText('Portafoglio')).toBeDisabled()
  })
})
