/** Edits and deletions of a mirrored Transaction on the ledger screen
 * (issue #147, ADR-0039). What the other person changed or deleted on
 * their side reaches me as a card about my own Transaction: Approve only,
 * nothing to pick. A change I made that waits for their Approve shows on
 * my Transaction. The api barrel is mocked. */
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
    approveDraftBundle: vi.fn(),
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
const approveBundleMock = vi.mocked(approveDraftBundle)

const createdAt = '2026-08-01T10:00:00Z'

const wallets: Wallet[] = [
  { id: 1, name: 'Intesa', type: 'checking', balance: '1200.00', frozen: false, created_at: createdAt },
  { id: 2, name: 'Ame', type: 'contact', balance: '0.00', frozen: false, created_at: createdAt },
]

const categories: Category[] = []

/** My Approved mirror of the twenty euros Ame sent me, which she then
 * changed to thirty on the fifth: my own Transfer as it would become. */
const replacement: DraftTransaction = {
  id: 31,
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
  shared_expense_id: null,
  bundle_key: 'mirror:abc',
  purpose: 'replacement',
  group_id: null,
  group_name: null,
  entered_by: 'Ame',
  own_wallet_field: null,
  created_at: createdAt,
}

/** …or deleted: my own Transfer, to remove. */
const removal: DraftTransaction = {
  ...replacement,
  id: 32,
  amount: '20.00',
  date: '2026-12-02',
  purpose: 'removal',
}

const twin: Transaction = {
  id: 2,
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
  shared_expense_id: null,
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

async function card(locale: 'en' | 'it' = 'en'): Promise<HTMLElement> {
  renderWithIntl(<Harness />, { locale })
  const block = await screen.findByRole('region', { name: locale === 'en' ? 'Drafts' : 'Bozze' })
  return within(block).getAllByRole('listitem')[0]
}

beforeEach(() => {
  vi.mocked(fetchWallets).mockResolvedValue(wallets)
  vi.mocked(fetchCategories).mockResolvedValue(categories)
  fetchTransactionsMock.mockResolvedValue({ items: [], next_cursor: null })
  vi.mocked(fetchRecurringCosts).mockResolvedValue([])
  vi.mocked(fetchRecurringIncomes).mockResolvedValue([])
  fetchDraftsMock.mockResolvedValue([replacement])
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('a change the other person made to a mirrored Transaction', () => {
  it('a replacement shows my own Transaction as it would become, Approve only', async () => {
    approveBundleMock.mockResolvedValue([twin])
    const bundle = await card()

    expect(bundle).toHaveTextContent('Ame paid me back')
    expect(bundle).toHaveTextContent('2026-12-05')
    expect(bundle).toHaveTextContent(
      'Correction: Ame changed the amount or date on their side. Approving changes this transaction of yours.',
    )
    expect(bundle).toHaveTextContent('Transfer · Ame → Intesa€30.00')
    expect(bundle).toHaveTextContent(
      'No Discard. Wrong? Talk to Ame: only they can correct or delete it.',
    )
    expect(bundle).not.toHaveTextContent('From the group')
    expect(within(bundle).queryByLabelText('Paid with')).not.toBeInTheDocument()
    expect(within(bundle).queryByLabelText('Category')).not.toBeInTheDocument()
    expect(within(bundle).getAllByRole('button').map((button) => button.textContent)).toEqual([
      'Approve',
    ])
    fetchDraftsMock.mockResolvedValue([])

    fireEvent.click(within(bundle).getByRole('button', { name: 'Approve' }))

    await waitFor(() =>
      expect(approveBundleMock).toHaveBeenCalledWith('', 'mirror:abc', {
        walletId: null,
        categoryId: null,
      }),
    )
    expect(vi.mocked(approveDraftTransaction)).not.toHaveBeenCalled()
    await waitFor(() =>
      expect(screen.queryByRole('region', { name: 'Drafts' })).not.toBeInTheDocument(),
    )
  })

  it('a removal says my Transaction goes, and asks for nothing', async () => {
    fetchDraftsMock.mockResolvedValue([removal])
    approveBundleMock.mockResolvedValue([])
    const bundle = await card()

    expect(bundle).toHaveTextContent(
      'Withdrawn: Ame deleted it on their side. Approving removes this transaction of yours.',
    )
    expect(bundle).toHaveTextContent('Transfer · Ame → Intesa€20.00')
    expect(within(bundle).getAllByRole('button').map((button) => button.textContent)).toEqual([
      'Approve',
    ])

    fireEvent.click(within(bundle).getByRole('button', { name: 'Approve' }))

    await waitFor(() =>
      expect(approveBundleMock).toHaveBeenCalledWith('', 'mirror:abc', {
        walletId: null,
        categoryId: null,
      }),
    )
  })

  it('keeps the card, with the rule, when the ledger refuses', async () => {
    approveBundleMock.mockRejectedValue(
      Object.assign(new ApiError('Frozen Wallets are read-only', 422), { code: 'wallet.frozen' }),
    )
    const bundle = await card()

    fireEvent.click(within(bundle).getByRole('button', { name: 'Approve' }))

    expect(
      await within(bundle).findByText(
        'One of the wallets involved is frozen: frozen wallets are read-only.',
      ),
    ).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('says both in Italian under Locale it', async () => {
    fetchDraftsMock.mockResolvedValue([replacement, { ...removal, bundle_key: 'mirror:def' }])
    renderWithIntl(<Harness />, { locale: 'it' })
    const block = await screen.findByRole('region', { name: 'Bozze' })

    expect(block).toHaveTextContent(
      'Correzione: Ame ha cambiato importo o data dalla sua parte. Approvando modifichi questa tua transazione.',
    )
    expect(block).toHaveTextContent(
      "Ritirata: Ame l'ha eliminata dalla sua parte. Approvando rimuovi questa tua transazione.",
    )
  })

  it('a mirror still new stays a row with its form', async () => {
    fetchDraftsMock.mockResolvedValue([
      { ...replacement, purpose: 'new', destination_wallet_id: null, own_wallet_field: 'destination_wallet_id' },
    ])
    const row = await card()

    expect(row).toHaveTextContent('Ame recorded a transaction with you (date and amount only)')
    expect(within(row).getByRole('button', { name: 'Edit' })).toBeInTheDocument()
  })
})

describe('a change of mine that waits for their Approve', () => {
  beforeEach(() => {
    fetchDraftsMock.mockResolvedValue([])
  })

  it('shows on the Transaction I recorded and on my Approved mirror of theirs', async () => {
    fetchTransactionsMock.mockResolvedValue({
      items: [
        { ...twin, id: 5, mirror_role: 'origin', mirror_state: 'change_pending' },
        { ...twin, id: 6, mirror_state: 'change_pending' },
      ],
      next_cursor: null,
    })
    renderWithIntl(<Harness />)

    expect(await screen.findAllByText('Their side: your change is pending')).toHaveLength(2)
    expect(screen.getAllByText('Mirror of their transaction')).toHaveLength(1)
    expect(screen.queryByText('Their side: approved')).not.toBeInTheDocument()
  })

  it('says it in Italian under Locale it', async () => {
    fetchTransactionsMock.mockResolvedValue({
      items: [{ ...twin, id: 5, mirror_role: 'origin', mirror_state: 'change_pending' }],
      next_cursor: null,
    })
    renderWithIntl(<Harness />, { locale: 'it' })

    expect(
      await screen.findByText("Dall'altra parte: la tua modifica è in attesa"),
    ).toBeInTheDocument()
  })
})
