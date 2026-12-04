/** A Draft Transaction that came from another person (issue #141,
 * ADR-0039) as a row of the pinned Drafts block: it names the Group and
 * the Member who entered it, has Approve and no Discard, and its form —
 * reached to set the Category — keeps the amount, date and Wallet its
 * origin fixed. A rule the server refuses the one-tap Approve with is
 * shown in the block: the form could not fix it. The Drafts of a Shared
 * Expense carry a bundle key and are a card instead (issue #142,
 * TransactionsScreen.bundles.test.tsx); the fixture here has none, so it
 * stays the row every other foreign Draft is. The api barrel is mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { TransactionsScreen } from './TransactionsScreen'
import { renderWithIntl } from './test/renderWithIntl'
import { useImportDraft } from './importDraft'
import type { Category, DraftTransaction, Transaction, Wallet } from './api'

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
    apiErrorMessage: (_error: unknown, _conflict: string, fallback: string) => fallback,
    formatEuros: (value: string) => `€${value}`,
    formatLedgerDate: (value: string) => value,
    fetchWallets: vi.fn(),
    fetchCategories: vi.fn(),
    fetchRecurringCosts: vi.fn(),
    fetchRecurringIncomes: vi.fn(),
    fetchTransactions: vi.fn(),
    fetchDraftSharedExpenses: vi.fn(async () => []),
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
  discardDraftTransaction,
  fetchCategories,
  fetchDraftTransactions,
  fetchRecurringCosts,
  fetchRecurringIncomes,
  fetchTransactions,
  fetchWallets,
} from './api'

const fetchDraftsMock = vi.mocked(fetchDraftTransactions)
const approveMock = vi.mocked(approveDraftTransaction)
const discardMock = vi.mocked(discardDraftTransaction)

const createdAt = '2026-08-01T10:00:00Z'

const wallets: Wallet[] = [
  { id: 1, name: 'Intesa', type: 'checking', balance: '1200.00', frozen: false, created_at: createdAt },
  { id: 2, name: 'Ame', type: 'contact', balance: '0.00', frozen: false, created_at: createdAt },
]

const categories: Category[] = [
  { id: 1, name: 'Food', icon: '🍕', type: 'expense', color: '#ef4444', created_at: createdAt },
]

/** Marco's side of the dinner Ame paid: an Expense on Ame's Contact Wallet. */
const fromGroup: DraftTransaction = {
  id: 20,
  type: 'expense',
  amount: '33.33',
  date: '2026-12-01',
  wallet_id: 2,
  source_wallet_id: null,
  destination_wallet_id: null,
  category_id: null,
  recurring_cost_id: null,
  recurring_income_id: null,
  description: 'Dinner',
  origin: 'shared_expense',
  shared_expense_id: 500,
  bundle_key: null,
  purpose: 'new',
  group_id: 7,
  group_name: 'Sardinia',
  entered_by: 'Ame',
  created_at: createdAt,
}

const fromAssistant: DraftTransaction = {
  ...fromGroup,
  id: 21,
  wallet_id: 1,
  description: 'Esselunga',
  origin: 'assistant',
  shared_expense_id: null,
  bundle_key: null,
  purpose: null,
  group_id: null,
  group_name: null,
  entered_by: null,
}

const approved: Transaction = {
  id: 2,
  type: 'expense',
  amount: '33.33',
  date: '2026-12-01',
  wallet_id: 2,
  source_wallet_id: null,
  destination_wallet_id: null,
  category_id: 1,
  recurring_cost_id: null,
  recurring_income_id: null,
  description: 'Dinner',
  latitude: null,
  longitude: null,
  place_name: null,
  place_id: null,
  occurrence_date: null,
  shared_expense_id: 500,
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
  fetchDraftsMock.mockResolvedValue([fromGroup, fromAssistant])
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('a Draft that came from a Shared Expense', () => {
  it('names the Group and who entered it, with Approve and no Discard', async () => {
    renderWithIntl(<Harness />)

    const block = await screen.findByRole('region', { name: 'Drafts' })
    const [shared, own] = within(block).getAllByRole('listitem')
    expect(within(shared).getByText('Dinner')).toBeInTheDocument()
    expect(shared).toHaveTextContent('2026-12-01 · Ame')
    expect(within(shared).getByText('-€33.33')).toBeInTheDocument()
    expect(shared).toHaveTextContent('From the group Sardinia · entered by Ame')
    expect(shared).toHaveTextContent(
      'No Discard. Wrong? Talk to Ame: only they can correct or delete it.',
    )
    expect(within(shared).getByRole('button', { name: 'Approve' })).toBeInTheDocument()
    expect(within(shared).queryByRole('button', { name: 'Discard' })).not.toBeInTheDocument()
    // The Assistant's own Draft keeps its Discard and says nothing of a Group.
    expect(within(own).getByRole('button', { name: 'Discard' })).toBeInTheDocument()
    expect(own).not.toHaveTextContent('From the group')
    expect(discardMock).not.toHaveBeenCalled()
  })

  it('approves in one tap', async () => {
    approveMock.mockResolvedValue(approved)
    renderWithIntl(<Harness />)
    const block = await screen.findByRole('region', { name: 'Drafts' })
    fetchDraftsMock.mockResolvedValue([fromAssistant])

    fireEvent.click(
      within(within(block).getAllByRole('listitem')[0]).getByRole('button', { name: 'Approve' }),
    )

    await waitFor(() => expect(approveMock).toHaveBeenCalledWith('', 20))
    await waitFor(() => expect(within(block).getAllByRole('listitem')).toHaveLength(1))
  })

  it('shows a refused Approve in the block: the form could not fix it', async () => {
    approveMock.mockRejectedValue(
      Object.assign(
        new ApiError(
          'Open the Group and say which of your Contact Wallets Ame is, then Approve',
          422,
        ),
        { code: 'draft.contact_unresolved', params: { name: 'Ame' } },
      ),
    )
    renderWithIntl(<Harness />)
    const block = await screen.findByRole('region', { name: 'Drafts' })

    fireEvent.click(
      within(within(block).getAllByRole('listitem')[0]).getByRole('button', { name: 'Approve' }),
    )

    expect(
      await within(block).findByText(
        'Open the group and say which of your Contact wallets Ame is, then approve.',
      ),
    ).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(within(block).getAllByRole('listitem')).toHaveLength(2)
  })

  it('opens a form where only what is mine can change, and saves through Approve', async () => {
    approveMock.mockResolvedValue(approved)
    renderWithIntl(<Harness />)
    const block = await screen.findByRole('region', { name: 'Drafts' })

    fireEvent.click(
      within(within(block).getAllByRole('listitem')[0]).getByRole('button', { name: 'Edit' }),
    )

    const dialog = await screen.findByRole('dialog', { name: 'New transaction' })
    expect(within(dialog).getByLabelText('Amount (€)')).toBeDisabled()
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('33.33')
    expect(within(dialog).getByLabelText('Date')).toBeDisabled()
    expect(within(dialog).getByLabelText('Wallet')).toBeDisabled()
    expect(within(dialog).getByLabelText('Wallet')).toHaveValue('2')
    expect(within(dialog).getByRole('button', { name: 'Income' })).toBeDisabled()
    expect(within(dialog).getByLabelText('Category')).toBeEnabled()

    fireEvent.change(within(dialog).getByLabelText('Category'), { target: { value: '1' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save transaction' }))

    await waitFor(() =>
      expect(approveMock).toHaveBeenCalledWith(
        '',
        20,
        expect.objectContaining({
          type: 'expense',
          amount: '33.33',
          date: '2026-12-01',
          walletId: 2,
          categoryId: 1,
        }),
      ),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('says it in Italian under Locale it', async () => {
    renderWithIntl(<Harness />, { locale: 'it' })

    const block = await screen.findByRole('region', { name: 'Bozze' })
    const [shared] = within(block).getAllByRole('listitem')
    expect(shared).toHaveTextContent('Dal gruppo Sardinia · inserita da Ame')
    expect(shared).toHaveTextContent(
      "Non si può scartare. È sbagliata? Parlane con Ame: solo chi l'ha inserita può correggerla o eliminarla.",
    )
    expect(within(shared).queryByRole('button', { name: 'Scarta' })).not.toBeInTheDocument()
  })
})
