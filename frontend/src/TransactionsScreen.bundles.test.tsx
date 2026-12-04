/** A bundle in the pinned Drafts block (issue #142, ADR-0039): the Drafts
 * one Shared Expense means for the Account are one card — its lines, who
 * entered it, one Approve, no Discard. The paying Wallet and the Category
 * are chosen once on the card and sent with the one Approve; a refusal
 * leaves the card as it was, with the rule. The api barrel is mocked. */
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
const approveBundleMock = vi.mocked(approveDraftBundle)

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
  wallet(2, 'Ame', 'contact'),
  wallet(3, 'Chiara', 'contact'),
]

const categories: Category[] = [
  { id: 1, name: 'Food', icon: null, type: 'expense', color: '#ef4444', created_at: createdAt },
  { id: 9, name: 'Salary', icon: null, type: 'income', color: '#22c55e', created_at: createdAt },
]

/** Marco's own Share of the dinner he paid and Ame entered for him. */
const ownShare: DraftTransaction = {
  id: 30,
  type: 'expense',
  amount: '20.00',
  date: '2026-12-01',
  wallet_id: null,
  source_wallet_id: null,
  destination_wallet_id: null,
  category_id: null,
  recurring_cost_id: null,
  recurring_income_id: null,
  description: 'Dinner',
  origin: 'shared_expense',
  shared_expense_id: 501,
  bundle_key: 'shared-expense:501',
  purpose: 'new',
  group_id: 7,
  group_name: 'Sardinia',
  entered_by: 'Ame',
  contact_member_id: null,
  contact_name: null,
  created_at: createdAt,
}

const transferTo = (
  id: number,
  walletId: number | null,
  memberId: number,
  name: string,
): DraftTransaction => ({
  ...ownShare,
  id,
  type: 'transfer',
  destination_wallet_id: walletId,
  contact_member_id: memberId,
  contact_name: name,
})

const payersBundle = [ownShare, transferTo(31, 2, 70, 'Ame'), transferTo(32, 3, 72, 'Chiara')]

/** A dinner Ame paid: one line, an Expense on her Contact Wallet. */
const oneLine: DraftTransaction = {
  ...ownShare,
  id: 40,
  amount: '33.33',
  wallet_id: 2,
  description: 'Lunch',
  shared_expense_id: 502,
  bundle_key: 'shared-expense:502',
  contact_member_id: 70,
  contact_name: 'Ame',
}

const fromAssistant: DraftTransaction = {
  ...ownShare,
  id: 50,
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

const approved = (id: number): Transaction => ({
  id,
  type: 'expense',
  amount: '20.00',
  date: '2026-12-01',
  wallet_id: 1,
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
  shared_expense_id: 501,
  warning: false,
  created_at: createdAt,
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

/** The cards of the block: its own rows, not the lines inside a bundle. */
const cards = (block: HTMLElement) =>
  Array.from(block.querySelectorAll<HTMLElement>(':scope > ul > li'))

const lines = (card: HTMLElement) =>
  within(within(card).getByRole('list', { name: /^(Lines|Righe)$/ }))
    .getAllByRole('listitem')
    .map((line) => line.textContent)

async function renderBlock(locale?: 'it') {
  renderWithIntl(<Harness />, locale === undefined ? undefined : { locale })
  return screen.findByRole('region', { name: locale === 'it' ? 'Bozze' : 'Drafts' })
}

beforeEach(() => {
  vi.mocked(fetchWallets).mockResolvedValue(wallets)
  vi.mocked(fetchCategories).mockResolvedValue(categories)
  vi.mocked(fetchTransactions).mockResolvedValue({ items: [], next_cursor: null })
  vi.mocked(fetchRecurringCosts).mockResolvedValue([])
  vi.mocked(fetchRecurringIncomes).mockResolvedValue([])
  fetchDraftsMock.mockResolvedValue([...payersBundle, fromAssistant])
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('a bundle from a Shared Expense', () => {
  it('is one card: its lines, who entered it, one Approve and no Discard', async () => {
    const block = await renderBlock()

    expect(within(block).getByRole('heading', { name: 'Drafts (2)' })).toBeInTheDocument()
    const [bundle, own] = cards(block)
    expect(within(bundle).getByText('Dinner')).toBeInTheDocument()
    expect(bundle).toHaveTextContent('2026-12-01')
    expect(lines(bundle)).toEqual([
      'Expense · your share-€20.00',
      'Transfer → Ame€20.00',
      'Transfer → Chiara€20.00',
    ])
    expect(bundle).toHaveTextContent('From the group Sardinia · entered by Ame')
    expect(bundle).toHaveTextContent(
      'No Discard. Wrong? Talk to Ame: only they can correct or delete it.',
    )
    expect(within(bundle).getAllByRole('button').map((button) => button.textContent)).toEqual([
      'Approve',
    ])
    // The Assistant's own Draft is still a row of its own, with its Discard.
    expect(within(own).getByRole('button', { name: 'Discard' })).toBeInTheDocument()
  })

  it('asks for the paying Wallet and the Category once, among my own', async () => {
    const block = await renderBlock()
    const [bundle] = cards(block)

    const options = (label: string) =>
      within(within(bundle).getByLabelText(label))
        .getAllByRole('option')
        .map((option) => option.textContent)
    expect(options('Paid with')).toEqual(['Choose a wallet…', 'Intesa', 'Pocket'])
    expect(options('Category')).toEqual(['Uncategorized', 'Food'])
  })

  it('refuses Approve with a Field Error until the paying Wallet is chosen', async () => {
    const block = await renderBlock()
    const [bundle] = cards(block)
    expect(within(bundle).queryByRole('alert')).not.toBeInTheDocument()

    fireEvent.click(within(bundle).getByRole('button', { name: 'Approve' }))

    expect(within(bundle).getByRole('alert')).toHaveTextContent('Choose a wallet.')
    expect(within(bundle).getByLabelText('Paid with')).toHaveAttribute('aria-invalid', 'true')
    expect(approveBundleMock).not.toHaveBeenCalled()
  })

  it('approves the whole bundle with one call and drops the card', async () => {
    approveBundleMock.mockResolvedValue([approved(2), approved(3), approved(4)])
    const block = await renderBlock()
    const [bundle] = cards(block)
    fetchDraftsMock.mockResolvedValue([fromAssistant])
    fireEvent.change(within(bundle).getByLabelText('Paid with'), { target: { value: '5' } })
    fireEvent.change(within(bundle).getByLabelText('Category'), { target: { value: '1' } })

    fireEvent.click(within(bundle).getByRole('button', { name: 'Approve' }))

    await waitFor(() =>
      expect(approveBundleMock).toHaveBeenCalledWith('', 'shared-expense:501', {
        walletId: 5,
        categoryId: 1,
      }),
    )
    await waitFor(() => expect(cards(block)).toHaveLength(1))
    expect(approveBundleMock).toHaveBeenCalledTimes(1)
    expect(vi.mocked(approveDraftTransaction)).not.toHaveBeenCalled()
  })

  it('keeps the card as it was, with the rule, when a line is refused', async () => {
    approveBundleMock.mockRejectedValue(
      Object.assign(new ApiError('Frozen Wallets are read-only', 422), { code: 'wallet.frozen' }),
    )
    const block = await renderBlock()
    const [bundle] = cards(block)
    fireEvent.change(within(bundle).getByLabelText('Paid with'), { target: { value: '1' } })

    fireEvent.click(within(bundle).getByRole('button', { name: 'Approve' }))

    expect(
      await within(bundle).findByText(
        'One of the wallets involved is frozen: frozen wallets are read-only.',
      ),
    ).toBeInTheDocument()
    expect(cards(block)).toHaveLength(2)
    expect(lines(bundle)).toHaveLength(3)
    expect(within(bundle).getByLabelText('Paid with')).toHaveValue('1')
    expect(within(bundle).getByRole('button', { name: 'Approve' })).toBeEnabled()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('marks a line whose Member I have not given a Contact Wallet yet', async () => {
    fetchDraftsMock.mockResolvedValue([ownShare, transferTo(31, null, 70, 'Ame')])
    const block = await renderBlock()

    expect(lines(cards(block)[0])).toEqual([
      'Expense · your share-€20.00',
      'Transfer → Ame · Wallet missing€20.00',
    ])
  })

  it('of one line needs no Wallet: the Category and one Approve', async () => {
    fetchDraftsMock.mockResolvedValue([oneLine])
    approveBundleMock.mockResolvedValue([approved(2)])
    const block = await renderBlock()
    const [bundle] = cards(block)

    expect(lines(bundle)).toEqual(['Expense · Ame-€33.33'])
    expect(within(bundle).queryByLabelText('Paid with')).not.toBeInTheDocument()
    fireEvent.click(within(bundle).getByRole('button', { name: 'Approve' }))

    await waitFor(() =>
      expect(approveBundleMock).toHaveBeenCalledWith('', 'shared-expense:502', {
        walletId: null,
        categoryId: null,
      }),
    )
  })

  it('offers no Category when it has no Expense line', async () => {
    fetchDraftsMock.mockResolvedValue(payersBundle.slice(1))
    const block = await renderBlock()
    const [bundle] = cards(block)

    expect(within(bundle).getByLabelText('Paid with')).toBeInTheDocument()
    expect(within(bundle).queryByLabelText('Category')).not.toBeInTheDocument()
  })

  it('speaks Italian under Locale it', async () => {
    const block = await renderBlock('it')
    const [bundle] = cards(block)

    expect(lines(bundle)).toEqual([
      'Spesa · la tua quota-€20.00',
      'Trasferimento → Ame€20.00',
      'Trasferimento → Chiara€20.00',
    ])
    expect(bundle).toHaveTextContent('Dal gruppo Sardinia · inserita da Ame')
    expect(within(bundle).getByLabelText('Pagata con')).toBeInTheDocument()
    expect(within(bundle).getByLabelText('Categoria')).toBeInTheDocument()
    fireEvent.click(within(bundle).getByRole('button', { name: 'Approva' }))
    expect(within(bundle).getByRole('alert')).toHaveTextContent('Scegli un portafoglio.')
  })
})

describe('a bundle that follows a correction or a deletion (issue #143)', () => {
  /** Ame's Lunch, which I Approved, was corrected by Chiara. */
  const replacement: DraftTransaction = {
    ...oneLine,
    amount: '40.00',
    category_id: 1,
    purpose: 'replacement',
    changed_by: 'Chiara',
  }
  /** …and then deleted by her: the Draft is my own Transaction to remove. */
  const removal: DraftTransaction = {
    ...oneLine,
    purpose: 'removal',
    changed_by: 'Chiara',
    contact_member_id: null,
    contact_name: null,
  }
  const removedTransfer: DraftTransaction = {
    ...removal,
    id: 41,
    type: 'transfer',
    wallet_id: null,
    source_wallet_id: 1,
    destination_wallet_id: 3,
  }

  it('a replacement says what it replaces and who changed it, and has no Discard', async () => {
    fetchDraftsMock.mockResolvedValue([replacement])
    approveBundleMock.mockResolvedValue([approved(2)])
    const block = await renderBlock()
    const [bundle] = cards(block)

    expect(bundle).toHaveTextContent(
      'Correction: approving replaces the transactions you approved for it.',
    )
    expect(lines(bundle)).toEqual(['Expense · Ame-€40.00'])
    expect(bundle).toHaveTextContent('From the group Sardinia · changed by Chiara')
    expect(bundle).toHaveTextContent('No Discard. Wrong? Talk to Chiara')
    // It starts from the Category I had chosen.
    expect(within(bundle).getByLabelText('Category')).toHaveValue('1')
    expect(within(bundle).getAllByRole('button').map((button) => button.textContent)).toEqual([
      'Approve',
    ])

    fireEvent.click(within(bundle).getByRole('button', { name: 'Approve' }))

    await waitFor(() =>
      expect(approveBundleMock).toHaveBeenCalledWith('', 'shared-expense:502', {
        walletId: null,
        categoryId: 1,
      }),
    )
  })

  it("a payer's replacement keeps the wallet they paid with unless another is picked", async () => {
    fetchDraftsMock.mockResolvedValue(
      payersBundle.map((draft) => ({ ...draft, purpose: 'replacement', changed_by: 'Chiara' })),
    )
    approveBundleMock.mockResolvedValue([approved(2)])
    const block = await renderBlock()
    const [bundle] = cards(block)
    const paidWith = within(bundle).getByLabelText('Paid with')

    // Nothing to choose: the Transactions it changes already have a Wallet.
    expect(paidWith).toHaveValue('')
    expect(within(paidWith).getByRole('option', { name: 'Same wallet as before' })).toBeInTheDocument()
    fireEvent.click(within(bundle).getByRole('button', { name: 'Approve' }))

    await waitFor(() =>
      expect(approveBundleMock).toHaveBeenCalledWith('', 'shared-expense:501', {
        walletId: null,
        categoryId: null,
      }),
    )
    expect(within(bundle).queryByRole('alert')).not.toBeInTheDocument()
  })

  it('says the rule in Italian when the server finds no wallet to keep', async () => {
    fetchDraftsMock.mockResolvedValue(
      payersBundle.map((draft) => ({ ...draft, purpose: 'replacement', changed_by: 'Chiara' })),
    )
    approveBundleMock.mockRejectedValue(
      Object.assign(new ApiError('Choose the Wallet you paid with', 422), {
        code: 'paying_wallet.missing',
      }),
    )
    const block = await renderBlock('it')
    const [bundle] = cards(block)
    expect(
      within(within(bundle).getByLabelText('Pagata con')).getByRole('option', {
        name: 'Stesso portafoglio di prima',
      }),
    ).toBeInTheDocument()

    fireEvent.click(within(bundle).getByRole('button', { name: 'Approva' }))

    expect(
      await within(bundle).findByText('Scegli il portafoglio con cui hai pagato.'),
    ).toBeInTheDocument()
    expect(within(bundle).queryByText('Choose the Wallet you paid with')).not.toBeInTheDocument()
  })

  it('a removal lists the Transactions it removes and asks for nothing', async () => {
    fetchDraftsMock.mockResolvedValue([removal, removedTransfer])
    approveBundleMock.mockResolvedValue([])
    const block = await renderBlock()
    const [bundle] = cards(block)

    expect(bundle).toHaveTextContent('Withdrawn: approving removes these transactions of yours.')
    expect(lines(bundle)).toEqual(['Expense · Ame-€33.33', 'Transfer · Intesa → Chiara€33.33'])
    expect(within(bundle).queryByLabelText('Paid with')).not.toBeInTheDocument()
    expect(within(bundle).queryByLabelText('Category')).not.toBeInTheDocument()
    expect(bundle).toHaveTextContent('changed by Chiara')
    expect(within(bundle).getAllByRole('button').map((button) => button.textContent)).toEqual([
      'Approve',
    ])
    fetchDraftsMock.mockResolvedValue([])

    fireEvent.click(within(bundle).getByRole('button', { name: 'Approve' }))

    await waitFor(() =>
      expect(approveBundleMock).toHaveBeenCalledWith('', 'shared-expense:502', {
        walletId: null,
        categoryId: null,
      }),
    )
    await waitFor(() => expect(screen.queryByText('Lunch')).not.toBeInTheDocument())
  })

  it('says both in Italian under Locale it', async () => {
    fetchDraftsMock.mockResolvedValue([
      replacement,
      { ...removal, id: 60, shared_expense_id: 503, bundle_key: 'shared-expense:503' },
    ])
    const block = await renderBlock('it')
    const [replaces, removes] = cards(block)

    expect(replaces).toHaveTextContent(
      'Correzione: approvando sostituisci le transazioni che avevi approvato per questa spesa.',
    )
    expect(replaces).toHaveTextContent('modificata da Chiara')
    expect(removes).toHaveTextContent('Ritirata: approvando rimuovi queste tue transazioni.')
  })
})
