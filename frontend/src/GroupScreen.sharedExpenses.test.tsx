/** The Shared Expenses of a Group's page (issue #141, ADR-0039): the list —
 * day, amount, Description, who paid, each Share, who entered it — and the
 * form for one the Account paid, split equally, with Field Errors on Save
 * only (ADR-0029). The API barrel is mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'
import { GroupScreen } from './GroupScreen'
import type { Category, Group, Wallet } from './api'
import { ApiError, createSharedExpense, fetchCategories, fetchGroup, fetchWallets } from './api'

vi.mock('./api', async () => {
  const { formatEuros, formatLedgerDate } = await import('./api/format')
  class ApiError extends Error {
    status: number

    constructor(message: string, status: number) {
      super(message)
      this.status = status
    }
  }
  return {
    TOKEN_KEY: 'budjetame.token',
    ApiError,
    apiErrorMessage: (_error: unknown, _conflict: string, fallback: string) => fallback,
    formatEuros,
    formatLedgerDate,
    fetchWallets: vi.fn(),
    fetchCategories: vi.fn(),
    fetchGroup: vi.fn(),
    createSharedExpense: vi.fn(),
    resolveGroupMember: vi.fn(),
    revokeGroupInvitation: vi.fn(),
  }
})

const fetchWalletsMock = vi.mocked(fetchWallets)
const fetchCategoriesMock = vi.mocked(fetchCategories)
const fetchGroupMock = vi.mocked(fetchGroup)
const createSharedExpenseMock = vi.mocked(createSharedExpense)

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
  wallet(2, 'Pocket', 'cash'),
  wallet(3, 'Marco', 'contact'),
  wallet(4, 'Chiara', 'contact'),
]

const categories: Category[] = [
  { id: 10, name: 'Food', type: 'expense', icon: null, color: '#ef4444', created_at: createdAt },
  { id: 11, name: 'Salary', type: 'income', icon: null, color: '#22c55e', created_at: createdAt },
]

const member = (id: number, name: string, position: number, walletId: number | null) => ({
  id,
  name,
  position,
  claimed: id !== 72,
  is_me: id === 70,
  wallet_id: walletId,
  match_wallet_id: null,
})

const group: Group = {
  id: 7,
  name: 'Sardinia',
  invitation_token: 'tok-1',
  members: [member(70, 'Ame', 0, null), member(71, 'Marco', 1, 3), member(72, 'Chiara', 2, 4)],
  shared_expenses: [],
}

const dinner = {
  id: 500,
  date: '2026-12-01',
  amount: '100.00',
  description: 'Dinner',
  payer_member_id: 70,
  entered_by_member_id: 71,
  changed_by_member_id: 71,
  shares: [
    { member_id: 70, amount: '33.34' },
    { member_id: 71, amount: '33.33' },
    { member_id: 72, amount: '33.33' },
  ],
}

const sharedExpenses = () => screen.getByRole('region', { name: /Shared expenses|Spese condivise/ })

async function openForm() {
  renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'New shared expense' }))
  return screen.getByRole('dialog', { name: 'New shared expense' })
}

const fill = (dialog: HTMLElement, label: string, value: string) =>
  fireEvent.change(within(dialog).getByLabelText(label), { target: { value } })

beforeEach(() => {
  fetchWalletsMock.mockResolvedValue(wallets)
  fetchCategoriesMock.mockResolvedValue(categories)
  fetchGroupMock.mockResolvedValue(group)
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('the Shared Expenses of a Group', () => {
  it('says so when the Group has none', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)

    expect(await screen.findByText('No shared expenses yet.')).toBeInTheDocument()
  })

  it('lists each with its day, amount, Description, payer, Shares and author', async () => {
    fetchGroupMock.mockResolvedValue({ ...group, shared_expenses: [dinner] })
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    const row = within(sharedExpenses()).getAllByRole('listitem')[0]
    expect(within(row).getByText('Dinner')).toBeInTheDocument()
    expect(within(row).getByText('€100.00')).toBeInTheDocument()
    expect(row).toHaveTextContent('paid by Ame')
    expect(row).toHaveTextContent('entered by Marco')
    expect(row).toHaveTextContent('2026-12-01')
    const shares = within(within(row).getByRole('list', { name: 'Shares' }))
      .getAllByRole('listitem')
      .map((share) => share.textContent)
    expect(shares).toEqual(['Ame €33.34', 'Marco €33.33', 'Chiara €33.33'])
  })

  it('lists them in Italian under Locale it', async () => {
    fetchGroupMock.mockResolvedValue({ ...group, shared_expenses: [dinner] })
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />, { locale: 'it' })
    await screen.findByRole('heading', { name: 'Sardinia' })

    expect(sharedExpenses()).toHaveTextContent('pagata da Ame')
    expect(sharedExpenses()).toHaveTextContent('inserita da Marco')
    expect(screen.getByRole('button', { name: 'Nuova spesa condivisa' })).toBeInTheDocument()
    expect(screen.getByRole('list', { name: 'Quote' })).toBeInTheDocument()
  })
})

describe('the Shared Expense form', () => {
  it('shows no Field Error until Save, then one per missing field', async () => {
    const dialog = await openForm()
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    expect(within(dialog).getByText('Enter an amount')).toBeInTheDocument()
    expect(within(dialog).getByText('Enter a description')).toBeInTheDocument()
    expect(within(dialog).getByText('Choose a wallet.')).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveAttribute('aria-invalid', 'true')
    expect(createSharedExpenseMock).not.toHaveBeenCalled()
  })

  it('refuses text that is not an amount and a split with no Member', async () => {
    const dialog = await openForm()
    fill(dialog, 'Amount (€)', 'twenty')
    for (const name of ['Ame', 'Marco', 'Chiara']) {
      fireEvent.click(within(dialog).getByRole('checkbox', { name: new RegExp(`^${name}`) }))
    }

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    expect(within(dialog).getByText(/doesn't look like an amount/)).toBeInTheDocument()
    expect(within(dialog).getByText('Tick at least one member.')).toBeInTheDocument()
    expect(createSharedExpenseMock).not.toHaveBeenCalled()
  })

  it('shows the equal split as I type, leftover cents in Member order', async () => {
    const dialog = await openForm()

    fill(dialog, 'Amount (€)', '100')

    const rows = within(within(dialog).getByRole('group', { name: 'For' }))
      .getAllByRole('listitem')
      .map((row) => row.textContent)
    expect(rows).toEqual(['Ame (you)€33.34', 'Marco€33.33', 'Chiara€33.33'])
  })

  it('offers only my own Wallets to pay with and only Expense Categories', async () => {
    const dialog = await openForm()

    const options = (label: string) =>
      within(within(dialog).getByLabelText(label))
        .getAllByRole('option')
        .map((option) => option.textContent)
    expect(options('Paid with')).toEqual(['Choose a wallet…', 'Intesa', 'Pocket'])
    expect(options('Category of your share')).toEqual(['Uncategorized', 'Food'])
  })

  it('saves what I entered and shows the Group the server answers', async () => {
    createSharedExpenseMock.mockResolvedValue({ ...group, shared_expenses: [dinner] })
    const dialog = await openForm()
    fill(dialog, 'Amount (€)', '100,00')
    fill(dialog, 'Date', '2026-12-01')
    fill(dialog, 'Description', ' Dinner ')
    fill(dialog, 'Paid with', '1')
    fill(dialog, 'Category of your share', '10')

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(createSharedExpenseMock).toHaveBeenCalledWith('', 7, {
        date: '2026-12-01',
        amount: '100.00',
        description: 'Dinner',
        payerMemberId: 70,
        memberIds: [70, 71, 72],
        walletId: 1,
        categoryId: 10,
      }),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(within(sharedExpenses()).getByText('Dinner')).toBeInTheDocument()
  })

  it('leaves me out: no Category to choose and none sent', async () => {
    createSharedExpenseMock.mockResolvedValue(group)
    const dialog = await openForm()
    fill(dialog, 'Amount (€)', '50')
    fill(dialog, 'Description', 'Their tickets')
    fill(dialog, 'Paid with', '2')
    fill(dialog, 'Category of your share', '10')

    fireEvent.click(within(dialog).getByRole('checkbox', { name: /^Ame \(you\)/ }))

    expect(within(dialog).queryByLabelText('Category of your share')).not.toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(createSharedExpenseMock).toHaveBeenCalled())
    expect(createSharedExpenseMock.mock.calls[0][2]).toMatchObject({
      memberIds: [71, 72],
      walletId: 2,
      categoryId: null,
    })
  })

  it('asks me to say who a Member is before splitting with them', async () => {
    fetchGroupMock.mockResolvedValue({
      ...group,
      members: [...group.members, member(73, 'Luca', 3, null)],
    })
    const dialog = await openForm()
    fill(dialog, 'Amount (€)', '40')
    fill(dialog, 'Description', 'Taxi')
    fill(dialog, 'Paid with', '1')

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    expect(
      within(dialog).getByText(
        'First say which of your Contact wallets Luca is, on the group page.',
      ),
    ).toBeInTheDocument()
    expect(createSharedExpenseMock).not.toHaveBeenCalled()
  })

  it('shows the rule the server refused with in the banner, not on a field', async () => {
    createSharedExpenseMock.mockRejectedValue(new ApiError('Frozen Wallets are read-only', 422))
    const dialog = await openForm()
    fill(dialog, 'Amount (€)', '40')
    fill(dialog, 'Description', 'Taxi')
    fill(dialog, 'Paid with', '1')

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    expect(await within(dialog).findByText('Frozen Wallets are read-only')).toBeInTheDocument()
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('speaks Italian under Locale it', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />, { locale: 'it' })
    fireEvent.click(await screen.findByRole('button', { name: 'Nuova spesa condivisa' }))
    const dialog = screen.getByRole('dialog', { name: 'Nuova spesa condivisa' })

    fireEvent.click(within(dialog).getByRole('button', { name: 'Salva' }))

    expect(within(dialog).getByText('Inserisci una descrizione')).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Pagata con')).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Categoria della tua quota')).toBeInTheDocument()
    expect(within(dialog).getByRole('checkbox', { name: /^Ame \(tu\)/ })).toBeInTheDocument()
    expect(within(dialog).getByRole('group', { name: 'Per' })).toBeInTheDocument()
  })
})
