/** A Shared Expense entered from the Transactions tab (issue #153,
 * ADR-0040): "New transaction" offers it in the Type picker, and after
 * Save the form closes, the ledger is read again — the Transactions it
 * wrote are ordinary rows — and the write's Cash warning shows like any
 * Transaction's. The api barrel is mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor } from '@testing-library/react'

import { TransactionsScreen } from './TransactionsScreen'
import { renderWithIntl } from './test/renderWithIntl'
import { useImportDraft } from './importDraft'
import type { Transaction, Wallet } from './api'

vi.mock('./api', () => ({
  ApiError: class ApiError extends Error {},
  TOKEN_KEY: 'budjetame.token',
  PAGE_LIMIT: 50,
  apiErrorMessage: () => 'Could not save.',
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
  saveSharedExpense: vi.fn(),
  exportTransactions: vi.fn(),
}))

vi.mock('./MapPicker', () => ({ MapPicker: () => null }))

import {
  fetchCategories,
  fetchDraftTransactions,
  fetchRecurringCosts,
  fetchRecurringIncomes,
  fetchTransactions,
  fetchWallets,
  saveSharedExpense,
} from './api'

const fetchTransactionsMock = vi.mocked(fetchTransactions)
const saveSharedExpenseMock = vi.mocked(saveSharedExpense)

const createdAt = '2026-08-01T10:00:00Z'

const wallets: Wallet[] = [
  { id: 1, name: 'Pocket', type: 'cash', balance: '10.00', frozen: false, created_at: createdAt },
  { id: 2, name: 'Marco', type: 'contact', balance: '0.00', frozen: false, created_at: createdAt },
]

const line = (id: number, fields: Partial<Transaction>): Transaction => ({
  id,
  type: 'expense',
  amount: '30.00',
  date: '2026-12-01',
  wallet_id: null,
  source_wallet_id: null,
  destination_wallet_id: null,
  category_id: null,
  recurring_cost_id: null,
  recurring_income_id: null,
  occurrence_date: null,
  description: 'Dinner',
  latitude: null,
  longitude: null,
  place_name: null,
  place_id: null,
  warning: true,
  created_at: createdAt,
  ...fields,
})

const mine = line(21, { wallet_id: 1 })
const marcos = line(22, {
  type: 'transfer',
  source_wallet_id: 1,
  destination_wallet_id: 2,
  is_share: true,
})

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
  vi.mocked(fetchCategories).mockResolvedValue([])
  vi.mocked(fetchRecurringCosts).mockResolvedValue([])
  vi.mocked(fetchRecurringIncomes).mockResolvedValue([])
  vi.mocked(fetchDraftTransactions).mockResolvedValue([])
  fetchTransactionsMock.mockResolvedValue({ items: [], next_cursor: null })
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('a Shared Expense from the Transactions tab', () => {
  it('closes the form, shows what was written as ordinary rows and the Cash warning', async () => {
    saveSharedExpenseMock.mockImplementation(async () => {
      // From now on the ledger holds the two Transactions.
      fetchTransactionsMock.mockResolvedValue({ items: [marcos, mine], next_cursor: null })
      return { transactions: [mine, marcos], warning: true }
    })
    renderWithIntl(<Harness />)

    fireEvent.click(await screen.findByRole('button', { name: 'New transaction' }))
    fireEvent.click(screen.getByRole('button', { name: 'Shared expense' }))
    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '60' } })
    fireEvent.click(screen.getByRole('checkbox', { name: /^Marco/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    expect(
      await screen.findByText('Saved — this made a Cash wallet negative.'),
    ).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Shared expense' })).not.toBeInTheDocument(),
    )
    expect(saveSharedExpenseMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({ amount: '60.00', walletId: 1, contactWalletIds: [2] }),
    )
    // Two plain rows: nothing marks the Transfer as a Share.
    expect(await screen.findByText(/Pocket → Marco/)).toBeInTheDocument()
    expect(screen.queryByText(/share/i)).not.toBeInTheDocument()
  })
})
