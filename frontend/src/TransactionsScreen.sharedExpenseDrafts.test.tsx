/** A Draft Shared Expense in the pinned Drafts block (issue #149,
 * ADR-0036/0039): what the Assistant wrote for a Group, pinned with the
 * Draft Transactions and seen by its author only. Approve enters it into
 * the Group in one tap; when the server refuses it — no paying Wallet, no
 * Group — the Shared Expense form opens pre-filled and its Save goes
 * through Approve; Discard drops it. The api barrel is mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { TransactionsScreen } from './TransactionsScreen'
import { renderWithIntl } from './test/renderWithIntl'
import { useImportDraft } from './importDraft'
import type { Category, DraftSharedExpense, DraftTransaction, Group, Wallet } from './api'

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
    fetchDraftTransactions: vi.fn(),
    fetchDraftSharedExpenses: vi.fn(),
    approveDraftSharedExpense: vi.fn(),
    discardDraftSharedExpense: vi.fn(),
    fetchGroups: vi.fn(),
    fetchGroup: vi.fn(),
    createSharedExpense: vi.fn(),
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
  approveDraftSharedExpense,
  createSharedExpense,
  discardDraftSharedExpense,
  fetchCategories,
  fetchDraftSharedExpenses,
  fetchDraftTransactions,
  fetchGroup,
  fetchGroups,
  fetchRecurringCosts,
  fetchRecurringIncomes,
  fetchTransactions,
  fetchWallets,
} from './api'

const fetchSharedMock = vi.mocked(fetchDraftSharedExpenses)
const approveMock = vi.mocked(approveDraftSharedExpense)
const discardMock = vi.mocked(discardDraftSharedExpense)

const createdAt = '2026-08-01T10:00:00Z'

const wallet = (id: number, name: string, type: Wallet['type']): Wallet => ({
  id,
  name,
  type,
  balance: '0.00',
  frozen: false,
  created_at: createdAt,
})

const wallets: Wallet[] = [
  wallet(1, 'Intesa', 'checking'),
  wallet(5, 'Pocket', 'cash'),
  wallet(2, 'Bea', 'contact'),
  wallet(3, 'Carlo', 'contact'),
]

const categories: Category[] = [
  { id: 1, name: 'Food', icon: null, type: 'expense', color: '#ef4444', created_at: createdAt },
]

const member = (id: number, name: string, position: number, walletId: number | null) => ({
  id,
  name,
  position,
  claimed: walletId === null,
  is_me: walletId === null,
  wallet_id: walletId,
  match_wallet_id: null,
})

const sardinia: Group = {
  id: 7,
  name: 'Sardinia',
  invitation_token: 'token',
  members: [member(11, 'Ame', 0, null), member(12, 'Bea', 1, 2), member(13, 'Carlo', 2, 3)],
  shared_expenses: [],
}

/** "I paid sixty for dinner with the Sardinia group." */
const dinner: DraftSharedExpense = {
  id: 40,
  group_id: 7,
  group_name: 'Sardinia',
  date: '2026-12-01',
  amount: '60.00',
  description: 'Dinner',
  payer_member_id: 11,
  payer_name: 'Ame',
  member_ids: null,
  member_names: null,
  shares: null,
  wallet_id: null,
  category_id: null,
  created_at: createdAt,
}

const coffee: DraftTransaction = {
  id: 41,
  type: 'expense',
  amount: '1.20',
  date: '2026-12-01',
  wallet_id: 5,
  source_wallet_id: null,
  destination_wallet_id: null,
  category_id: 1,
  recurring_cost_id: null,
  recurring_income_id: null,
  description: 'Coffee',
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

const cards = (block: HTMLElement) =>
  Array.from(block.querySelectorAll<HTMLElement>(':scope > ul > li'))

async function renderBlock(locale?: 'it') {
  renderWithIntl(<Harness />, locale === undefined ? undefined : { locale })
  return screen.findByRole('region', { name: locale === 'it' ? 'Bozze' : 'Drafts' })
}

// A refusal as the server sends it: the English detail and the rule's
// code, which is what the app says from its catalog (issue #138).
const refusal = (message: string, code: string) =>
  Object.assign(new ApiError(message, 422), { code })

beforeEach(() => {
  vi.mocked(fetchWallets).mockResolvedValue(wallets)
  vi.mocked(fetchCategories).mockResolvedValue(categories)
  vi.mocked(fetchTransactions).mockResolvedValue({ items: [], next_cursor: null })
  vi.mocked(fetchRecurringCosts).mockResolvedValue([])
  vi.mocked(fetchRecurringIncomes).mockResolvedValue([])
  vi.mocked(fetchDraftTransactions).mockResolvedValue([])
  vi.mocked(fetchGroups).mockResolvedValue([{ id: 7, name: 'Sardinia', member_count: 3 }])
  vi.mocked(fetchGroup).mockResolvedValue(sardinia)
  fetchSharedMock.mockResolvedValue([dinner])
  approveMock.mockResolvedValue(sardinia)
  discardMock.mockResolvedValue(undefined)
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('a Draft Shared Expense in the pinned Drafts block', () => {
  it('is pinned with the Draft Transactions, as one card that says what it is', async () => {
    vi.mocked(fetchDraftTransactions).mockResolvedValue([coffee])
    const block = await renderBlock()

    expect(within(block).getByRole('heading', { name: 'Drafts (2)' })).toBeInTheDocument()
    const card = cards(block).find((item) => item.textContent?.includes('Dinner'))
    expect(card).toBeDefined()
    expect(card).toHaveTextContent('Sardinia')
    expect(card).toHaveTextContent('paid by Ame')
    expect(card).toHaveTextContent('€60.00')
    expect(card).toHaveTextContent('Split equally among all members')
    expect(card).toHaveTextContent('Only you see this')
    for (const name of ['Approve', 'Edit', 'Discard']) {
      expect(within(card!).getByRole('button', { name })).toBeInTheDocument()
    }
  })

  it('marks what the Assistant did not catch and names who it was for', async () => {
    fetchSharedMock.mockResolvedValue([
      {
        ...dinner,
        id: 42,
        group_id: null,
        group_name: null,
        payer_member_id: null,
        payer_name: null,
        amount: null,
        date: null,
        description: null,
      },
      { ...dinner, id: 43, member_ids: [11, 12], member_names: ['Ame', 'Bea'] },
      {
        ...dinner,
        id: 44,
        member_ids: [11, 12],
        member_names: ['Ame', 'Bea'],
        shares: [
          { member_id: 11, amount: '40.00' },
          { member_id: 12, amount: '20.00' },
        ],
      },
    ])
    const block = await renderBlock()

    const [empty, some, typed] = cards(block)
    expect(empty).toHaveTextContent('Draft shared expense')
    for (const mark of ['Group missing', 'Payer missing', 'Amount missing', 'Date missing']) {
      expect(empty).toHaveTextContent(mark)
    }
    expect(some).toHaveTextContent('Split equally among Ame, Bea')
    expect(typed).toHaveTextContent('Shares: Ame €40.00, Bea €20.00')
  })

  it('shows alone, with no Draft Transaction beside it', async () => {
    const block = await renderBlock()

    expect(within(block).getByRole('heading', { name: 'Drafts (1)' })).toBeInTheDocument()
    expect(cards(block)).toHaveLength(1)
  })

  it('Approve enters it in one tap and the card goes', async () => {
    const block = await renderBlock()
    fetchSharedMock.mockResolvedValue([])

    fireEvent.click(within(block).getByRole('button', { name: 'Approve' }))

    await waitFor(() => expect(approveMock).toHaveBeenCalledWith('', 40))
    await waitFor(() =>
      expect(screen.queryByRole('region', { name: 'Drafts' })).not.toBeInTheDocument(),
    )
    // The author's own Transactions exist now: the ledger is read again.
    expect(vi.mocked(fetchTransactions).mock.calls.length).toBeGreaterThan(1)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('a refused Approve opens the Shared Expense form pre-filled, and Save approves', async () => {
    approveMock.mockRejectedValueOnce(refusal('Choose the Wallet you paid with', 'paying_wallet.missing'))
    const block = await renderBlock()

    fireEvent.click(within(block).getByRole('button', { name: 'Approve' }))

    const dialog = await screen.findByRole('dialog', { name: 'New shared expense' })
    await within(dialog).findByLabelText('Amount (€)')
    expect(within(dialog).getByText('Choose the wallet you paid with.')).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('60.00')
    expect(within(dialog).getByLabelText('Date')).toHaveValue('2026-12-01')
    expect(within(dialog).getByLabelText('Description')).toHaveValue('Dinner')
    expect(within(dialog).getByLabelText('Paid by')).toHaveValue('11')
    for (const name of [/^Ame \(you\)/, /^Bea/, /^Carlo/]) {
      expect(within(dialog).getByRole('checkbox', { name })).toBeChecked()
    }
    expect(vi.mocked(fetchGroup)).toHaveBeenCalledWith('', 7)

    fireEvent.change(within(dialog).getByLabelText('Paid with'), { target: { value: '1' } })
    fetchSharedMock.mockResolvedValue([])
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(approveMock).toHaveBeenLastCalledWith('', 40, {
        groupId: 7,
        input: {
          date: '2026-12-01',
          amount: '60.00',
          description: 'Dinner',
          payerMemberId: 11,
          memberIds: [11, 12, 13],
          walletId: 1,
          categoryId: null,
        },
      }),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await waitFor(() =>
      expect(screen.queryByRole('region', { name: 'Drafts' })).not.toBeInTheDocument(),
    )
    // Never the form's own create: it would leave the Draft behind.
    expect(vi.mocked(createSharedExpense)).not.toHaveBeenCalled()
  })

  it('the form keeps what the Assistant caught: payer, Members, typed Shares, Wallet', async () => {
    fetchSharedMock.mockResolvedValue([
      {
        ...dinner,
        payer_member_id: 11,
        member_ids: [11, 12],
        member_names: ['Ame', 'Bea'],
        shares: [
          { member_id: 11, amount: '40.00' },
          { member_id: 12, amount: '20.00' },
        ],
        wallet_id: 5,
        category_id: 1,
      },
    ])
    const block = await renderBlock()

    fireEvent.click(within(block).getByRole('button', { name: 'Edit' }))

    const dialog = await screen.findByRole('dialog', { name: 'New shared expense' })
    expect(await within(dialog).findByLabelText('Share of Ame')).toHaveValue('40.00')
    expect(within(dialog).getByLabelText('Share of Bea')).toHaveValue('20.00')
    expect(within(dialog).getByLabelText('Share of Carlo')).toHaveValue('')
    expect(within(dialog).getByLabelText('Paid with')).toHaveValue('5')
    expect(within(dialog).getByLabelText('Category of your share')).toHaveValue('1')
    // Edit asks the server nothing first.
    expect(approveMock).not.toHaveBeenCalled()
  })

  it('a Draft with no Group asks for the Group first', async () => {
    fetchSharedMock.mockResolvedValue([
      { ...dinner, group_id: null, group_name: null, payer_member_id: null, payer_name: null },
    ])
    approveMock.mockRejectedValueOnce(refusal('Choose the Group', 'draft_shared_expense.no_group'))
    const block = await renderBlock()

    fireEvent.click(within(block).getByRole('button', { name: 'Approve' }))

    const dialog = await screen.findByRole('dialog', { name: 'New shared expense' })
    expect(within(dialog).getByText('Choose the group.')).toBeInTheDocument()
    const select = await within(dialog).findByLabelText('Group')
    expect(within(dialog).queryByLabelText('Amount (€)')).not.toBeInTheDocument()
    await within(dialog).findByRole('option', { name: 'Sardinia' })

    fireEvent.change(select, { target: { value: '7' } })

    expect(await within(dialog).findByLabelText('Amount (€)')).toHaveValue('60.00')
    // With no payer caught, the form's own default: me.
    // The Group was what was missing: the refusal is answered.
    expect(within(dialog).queryByText('Choose the Group')).not.toBeInTheDocument()
    expect(within(dialog).getByLabelText('Paid by')).toHaveValue('11')
  })

  it('any other Approve failure stays in the block', async () => {
    approveMock.mockRejectedValueOnce(new ApiError('gone', 403))
    const block = await renderBlock()

    fireEvent.click(within(block).getByRole('button', { name: 'Approve' }))

    expect(await within(block).findByText('Could not approve the draft.')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('Discard drops it at once', async () => {
    const block = await renderBlock()
    fetchSharedMock.mockResolvedValue([])

    fireEvent.click(within(block).getByRole('button', { name: 'Discard' }))

    await waitFor(() =>
      expect(screen.queryByRole('region', { name: 'Drafts' })).not.toBeInTheDocument(),
    )
    expect(discardMock).toHaveBeenCalledWith('', 40)
    expect(approveMock).not.toHaveBeenCalled()
  })

  it('a failed Discard puts it back with a message', async () => {
    discardMock.mockRejectedValueOnce(new Error('offline'))
    const block = await renderBlock()

    fireEvent.click(within(block).getByRole('button', { name: 'Discard' }))

    expect(await screen.findByText('Could not discard the draft.')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Drafts' })).toHaveTextContent('Dinner')
  })

  it('speaks Italian', async () => {
    fetchSharedMock.mockResolvedValue([
      dinner,
      { ...dinner, id: 45, group_id: null, group_name: null, payer_member_id: null, payer_name: null },
    ])
    approveMock.mockRejectedValueOnce(refusal('Choose the Group', 'draft_shared_expense.no_group'))
    const block = await renderBlock('it')

    const [caught, empty] = cards(block)
    expect(caught).toHaveTextContent('pagata da Ame')
    expect(caught).toHaveTextContent('Divisa in parti uguali tra tutti i membri')
    expect(caught).toHaveTextContent('La vedi solo tu')
    expect(empty).toHaveTextContent('Gruppo mancante')
    expect(empty).toHaveTextContent('Pagante mancante')

    fireEvent.click(within(empty).getByRole('button', { name: 'Approva' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nuova spesa condivisa' })
    expect(await within(dialog).findByLabelText('Gruppo')).toBeInTheDocument()
    expect(within(dialog).getByRole('option', { name: 'Scegli un gruppo…' })).toBeInTheDocument()
  })
})
