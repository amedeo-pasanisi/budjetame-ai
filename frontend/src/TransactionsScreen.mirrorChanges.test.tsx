/** Corrections of a mirrored pair on the ledger screen (issue #158,
 * ADR-0039). When the other person corrects or deletes their half of a
 * pair I Approved, a replacement or a removal Draft is pinned with the
 * others: it says what Approving does, has nothing to complete and no
 * Discard, and its Approve changes or removes my Transaction. A
 * Transaction I corrected shows that the change is pending on the other
 * side. The api barrel is mocked. */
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
    params: Record<string, string> | null
    constructor(message: string, status: number, code: string | null = null) {
      super(message)
      this.status = status
      this.code = code
      this.params = null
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
  approveDraftChange,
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
const approveChangeMock = vi.mocked(approveDraftChange)

const createdAt = '2026-08-01T10:00:00Z'

const wallets: Wallet[] = [
  { id: 1, name: 'Intesa', type: 'checking', balance: '1200.00', frozen: false, created_at: createdAt },
  {
    id: 2,
    name: 'Ame',
    type: 'contact',
    balance: '-20.00',
    frozen: false,
    linked: true,
    linked_name: 'Ame',
    created_at: createdAt,
  },
]

const categories: Category[] = []

/** Ame corrected the twenty euros she sent me to thirty: my own Transfer,
 * Wallets and Description as I have them, with her new amount. */
const replacement: DraftTransaction = {
  id: 40,
  type: 'transfer',
  amount: '30.00',
  date: '2026-12-05',
  wallet_id: null,
  source_wallet_id: 2,
  destination_wallet_id: 1,
  category_id: null,
  recurring_cost_id: null,
  recurring_income_id: null,
  description: 'Ame paid me back',
  origin: 'mirror',
  purpose: 'replacement',
  bundle_key: 'mirror:abc',
  entered_by: 'Ame',
  own_wallet_field: null,
  created_at: createdAt,
}

const removal: DraftTransaction = {
  ...replacement,
  id: 41,
  amount: '20.00',
  date: '2026-12-02',
  purpose: 'removal',
  bundle_key: 'mirror:def',
}

const twin: Transaction = {
  id: 9,
  type: 'transfer',
  amount: '30.00',
  date: '2026-12-05',
  wallet_id: null,
  source_wallet_id: 2,
  destination_wallet_id: 1,
  category_id: null,
  recurring_cost_id: null,
  recurring_income_id: null,
  description: 'Ame paid me back',
  latitude: null,
  longitude: null,
  place_name: null,
  place_id: null,
  occurrence_date: null,
  mirror_role: 'twin',
  mirror_state: null,
  mirror_key: 'abc',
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
  fetchDraftsMock.mockResolvedValue([replacement, removal])
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('a correction or a removal proposed by the other person', () => {
  it('says what Approving does, with nothing to edit and no Discard', async () => {
    renderWithIntl(<Harness />)

    const block = await screen.findByRole('region', { name: 'Drafts' })
    const [corrected, deleted] = within(block).getAllByRole('listitem')
    expect(corrected).toHaveTextContent(
      'Ame corrected this transaction: Approve gives yours this amount and date, and keeps the rest.',
    )
    expect(within(corrected).getByText('€30.00')).toBeInTheDocument()
    expect(deleted).toHaveTextContent('Ame deleted this transaction: Approve removes yours.')
    for (const row of [corrected, deleted]) {
      expect(row).toHaveTextContent('No Discard. Wrong? Talk to Ame')
      expect(within(row).getByRole('button', { name: 'Approve' })).toBeInTheDocument()
      expect(within(row).queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument()
      expect(within(row).queryByRole('button', { name: 'Discard' })).not.toBeInTheDocument()
    }
  })

  it('Approves a correction as a change to my Transaction and reloads the ledger', async () => {
    approveChangeMock.mockResolvedValue([twin])
    renderWithIntl(<Harness />)
    const block = await screen.findByRole('region', { name: 'Drafts' })
    const [corrected] = within(block).getAllByRole('listitem')
    fetchDraftsMock.mockResolvedValue([removal])
    const ledgerReads = fetchTransactionsMock.mock.calls.length

    fireEvent.click(within(corrected).getByRole('button', { name: 'Approve' }))

    await waitFor(() => expect(approveChangeMock).toHaveBeenCalledWith('', 40))
    expect(vi.mocked(approveDraftTransaction)).not.toHaveBeenCalled()
    await waitFor(() => expect(within(block).getAllByRole('listitem')).toHaveLength(1))
    await waitFor(() =>
      expect(fetchTransactionsMock.mock.calls.length).toBeGreaterThan(ledgerReads),
    )
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('Approves a removal the same way', async () => {
    approveChangeMock.mockResolvedValue([])
    renderWithIntl(<Harness />)
    const block = await screen.findByRole('region', { name: 'Drafts' })
    const [, deleted] = within(block).getAllByRole('listitem')

    fireEvent.click(within(deleted).getByRole('button', { name: 'Approve' }))

    await waitFor(() => expect(approveChangeMock).toHaveBeenCalledWith('', 41))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('says a refused change from the catalog by its code, and keeps the row', async () => {
    approveChangeMock.mockRejectedValue(
      new ApiError('This is a correction or a removal…', 422, 'draft.is_change'),
    )
    renderWithIntl(<Harness />, { locale: 'it' })
    const block = await screen.findByRole('region', { name: 'Bozze' })
    const [corrected] = within(block).getAllByRole('listitem')

    fireEvent.click(within(corrected).getByRole('button', { name: 'Approva' }))

    expect(
      await within(block).findByText(
        "Questa è una correzione o un'eliminazione: approvala così com'è dalla sua scheda.",
      ),
    ).toBeInTheDocument()
    expect(within(block).getAllByRole('listitem')).toHaveLength(2)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it("says a change the ledger refuses — a frozen Wallet — from the catalog", async () => {
    approveChangeMock.mockRejectedValue(
      new ApiError('Frozen Wallets are read-only', 422, 'wallet.frozen'),
    )
    renderWithIntl(<Harness />)
    const block = await screen.findByRole('region', { name: 'Drafts' })
    const [corrected] = within(block).getAllByRole('listitem')

    fireEvent.click(within(corrected).getByRole('button', { name: 'Approve' }))

    expect(
      await within(block).findByText(
        'One of the wallets involved is frozen: frozen wallets are read-only.',
      ),
    ).toBeInTheDocument()
    expect(within(block).queryByText('Frozen Wallets are read-only')).not.toBeInTheDocument()
  })

  it('says it in Italian under Locale it', async () => {
    renderWithIntl(<Harness />, { locale: 'it' })

    const block = await screen.findByRole('region', { name: 'Bozze' })
    const [corrected, deleted] = within(block).getAllByRole('listitem')
    expect(corrected).toHaveTextContent(
      "Ame ha corretto questa transazione: Approva dà alla tua questo importo e questa data, e lascia il resto com'è.",
    )
    expect(deleted).toHaveTextContent('Ame ha eliminato questa transazione: Approva elimina la tua.')
  })
})

describe('a Transaction whose change waits on the other side', () => {
  beforeEach(() => {
    fetchDraftsMock.mockResolvedValue([])
  })

  it('says so on either half', async () => {
    const mine: Transaction = {
      ...twin,
      id: 5,
      source_wallet_id: 1,
      destination_wallet_id: 2,
      mirror_role: 'origin',
      mirror_state: 'change_pending',
    }
    fetchTransactionsMock.mockResolvedValue({
      items: [mine, { ...twin, mirror_state: 'change_pending' }],
      next_cursor: null,
    })
    renderWithIntl(<Harness />)

    expect(await screen.findAllByText('Your change: pending on their side')).toHaveLength(2)
    expect(screen.queryByText(/Their side/)).not.toBeInTheDocument()
    expect(screen.getByText('Mirror of their transaction')).toBeInTheDocument()
  })

  it('says it in Italian under Locale it', async () => {
    fetchTransactionsMock.mockResolvedValue({
      items: [{ ...twin, mirror_state: 'change_pending' }],
      next_cursor: null,
    })
    renderWithIntl(<Harness />, { locale: 'it' })

    expect(await screen.findByText("La tua modifica: in attesa dall'altra parte")).toBeInTheDocument()
  })
})
