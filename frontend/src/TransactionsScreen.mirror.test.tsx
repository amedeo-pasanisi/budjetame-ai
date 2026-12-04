/** Mirroring on the ledger screen (issue #156, ADR-0039/0040). A Draft
 * that mirrors what a linked person recorded with me is pinned with the
 * Assistant's, says who it came from, has Approve and no Discard, and its
 * form lets me pick the one Wallet that is mine. A Transaction I recorded
 * on that person's Contact Wallet shows whether their side is pending or
 * Approved. The api barrel is mocked. */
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

const fetchDraftsMock = vi.mocked(fetchDraftTransactions)
const fetchTransactionsMock = vi.mocked(fetchTransactions)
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

const categories: Category[] = []

/** Marco's side of the twenty euros Ame sent him: a Transfer from his
 * Contact Wallet for Ame to a Wallet he has not picked yet. */
const mirrored: DraftTransaction = {
  id: 30,
  type: 'transfer',
  amount: '20.00',
  date: '2026-12-02',
  wallet_id: null,
  source_wallet_id: 2,
  destination_wallet_id: null,
  category_id: null,
  recurring_cost_id: null,
  recurring_income_id: null,
  description: null,
  origin: 'mirror',
  purpose: 'new',
  bundle_key: 'mirror:abc',
  entered_by: 'Ame',
  own_wallet_field: 'destination_wallet_id',
  created_at: createdAt,
}

/** What Ame's own Assistant wrote: Discard stays. */
const dictated: DraftTransaction = {
  ...mirrored,
  id: 31,
  type: 'expense',
  amount: '4.00',
  wallet_id: 1,
  source_wallet_id: null,
  description: 'Coffee',
  origin: 'assistant',
  bundle_key: null,
  entered_by: null,
  own_wallet_field: null,
}

const transfer: Transaction = {
  id: 2,
  type: 'transfer',
  amount: '20.00',
  date: '2026-12-02',
  wallet_id: null,
  source_wallet_id: 2,
  destination_wallet_id: 1,
  category_id: null,
  recurring_cost_id: null,
  recurring_income_id: null,
  description: null,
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
  fetchTransactionsMock.mockResolvedValue({ items: [], next_cursor: null })
  vi.mocked(fetchRecurringCosts).mockResolvedValue([])
  vi.mocked(fetchRecurringIncomes).mockResolvedValue([])
  fetchDraftsMock.mockResolvedValue([mirrored])
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('a Draft that mirrors a Transaction a linked person recorded', () => {
  it('is pinned with the Assistant’s, names who it came from, with Approve and no Discard', async () => {
    fetchDraftsMock.mockResolvedValue([dictated, mirrored])
    renderWithIntl(<Harness />)

    const block = await screen.findByRole('region', { name: 'Drafts' })
    const [own, row] = within(block).getAllByRole('listitem')
    expect(within(own).getByRole('button', { name: 'Discard' })).toBeInTheDocument()
    expect(own).not.toHaveTextContent('recorded this with you')

    expect(row).toHaveTextContent('2026-12-02 · Ame → Destination missing')
    expect(within(row).getByText('€20.00')).toBeInTheDocument()
    expect(row).toHaveTextContent('Ame recorded this with you')
    expect(row).toHaveTextContent(
      'No Discard. Wrong? Talk to Ame: only they can correct or delete it.',
    )
    expect(within(row).getByRole('button', { name: 'Approve' })).toBeInTheDocument()
    expect(within(row).queryByRole('button', { name: 'Discard' })).not.toBeInTheDocument()
  })

  it('opens the form when one tap is refused, where only my own Wallet can be picked', async () => {
    approveMock.mockRejectedValueOnce(new ApiError('A destination wallet is required', 422))
    approveMock.mockResolvedValue(transfer)
    renderWithIntl(<Harness />)
    const block = await screen.findByRole('region', { name: 'Drafts' })

    fireEvent.click(within(block).getByRole('button', { name: 'Approve' }))

    const dialog = await screen.findByRole('dialog', { name: 'New transaction' })
    // Not the ledger's English: what is left to do, from the catalog.
    expect(
      within(dialog).getByText('Choose which of your wallets this moves, then save.'),
    ).toBeInTheDocument()
    expect(within(dialog).queryByText('A destination wallet is required')).not.toBeInTheDocument()
    expect(within(dialog).getByLabelText('Amount (€)')).toBeDisabled()
    expect(within(dialog).getByLabelText('Date')).toBeDisabled()
    expect(within(dialog).getByRole('button', { name: 'Expense' })).toBeDisabled()
    expect(within(dialog).getByLabelText('From')).toBeDisabled()
    expect(within(dialog).getByLabelText('From')).toHaveValue('2')
    expect(within(dialog).getByLabelText('To')).toBeEnabled()

    fireEvent.change(within(dialog).getByLabelText('To'), { target: { value: '1' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save transaction' }))

    await waitFor(() =>
      expect(approveMock).toHaveBeenLastCalledWith(
        '',
        30,
        expect.objectContaining({
          type: 'transfer',
          amount: '20.00',
          date: '2026-12-02',
          sourceWalletId: 2,
          destinationWalletId: 1,
        }),
      ),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('says a refused rule from the catalog by its code', async () => {
    approveMock.mockRejectedValueOnce(
      new ApiError('A Draft that mirrors a Transaction keeps…', 422, 'draft.fixed_by_mirror'),
    )
    renderWithIntl(<Harness />, { locale: 'it' })
    const block = await screen.findByRole('region', { name: 'Bozze' })

    fireEvent.click(within(block).getByRole('button', { name: 'Approva' }))

    const dialog = await screen.findByRole('dialog')
    expect(
      within(dialog).getByText(
        'Questa bozza mantiene importo, data e portafoglio Contatto: puoi scegliere solo il tuo portafoglio.',
      ),
    ).toBeInTheDocument()
  })

  it('says it in Italian under Locale it', async () => {
    renderWithIntl(<Harness />, { locale: 'it' })

    const block = await screen.findByRole('region', { name: 'Bozze' })
    const [row] = within(block).getAllByRole('listitem')
    expect(row).toHaveTextContent('Ame l\'ha registrata con te')
    expect(row).toHaveTextContent(
      'Non si può scartare. È sbagliata? Parlane con Ame: solo chi l\'ha registrata può correggerla o eliminarla.',
    )
    expect(within(row).queryByRole('button', { name: 'Scarta' })).not.toBeInTheDocument()
  })
})

describe('a Transaction of a mirrored pair in the ledger', () => {
  const mine: Transaction = {
    ...transfer,
    id: 5,
    source_wallet_id: 1,
    destination_wallet_id: 2,
    mirror_role: 'origin',
    mirror_state: 'pending',
  }

  beforeEach(() => {
    fetchDraftsMock.mockResolvedValue([])
  })

  it('shows the other side as pending or Approved on the one I recorded', async () => {
    fetchTransactionsMock.mockResolvedValue({
      items: [mine, { ...mine, id: 6, mirror_state: 'approved' }],
      next_cursor: null,
    })
    renderWithIntl(<Harness />)

    expect(await screen.findByText('Their side: pending')).toBeInTheDocument()
    expect(screen.getByText('Their side: approved')).toBeInTheDocument()
  })

  it('marks an Approved mirror of theirs, and says nothing on any other row', async () => {
    fetchTransactionsMock.mockResolvedValue({
      items: [
        transfer,
        { ...transfer, id: 7, mirror_role: null, mirror_state: null },
        // The link was cut: nothing of the other side is shown any more.
        { ...mine, id: 8, mirror_state: null },
      ],
      next_cursor: null,
    })
    renderWithIntl(<Harness />)

    expect(await screen.findAllByText('Mirror of their transaction')).toHaveLength(1)
    expect(screen.queryByText(/Their side/)).not.toBeInTheDocument()
  })

  it('says it in Italian under Locale it', async () => {
    fetchTransactionsMock.mockResolvedValue({
      items: [mine, { ...mine, id: 6, mirror_state: 'approved' }, transfer],
      next_cursor: null,
    })
    renderWithIntl(<Harness />, { locale: 'it' })

    expect(await screen.findByText("Dall'altra parte: in attesa")).toBeInTheDocument()
    expect(screen.getByText("Dall'altra parte: approvata")).toBeInTheDocument()
    expect(screen.getByText('Specchio di una sua transazione')).toBeInTheDocument()
  })
})
