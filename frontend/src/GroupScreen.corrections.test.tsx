/** Correcting and deleting a Shared Expense from a Group's page (issue
 * #143, ADR-0039): every Shared Expense has an Edit button, whoever
 * entered it; the form starts from it, keeps the Account's own Wallet
 * unless the correction makes it the payer, and offers Delete behind a
 * second tap. The API barrel is mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'
import { GroupScreen } from './GroupScreen'
import type { Category, Group, SharedExpense, Wallet } from './api'
import {
  ApiError,
  createSharedExpense,
  deleteSharedExpense,
  fetchCategories,
  fetchGroup,
  fetchWallets,
  updateSharedExpense,
} from './api'

vi.mock('./api', async () => {
  const { formatEuros, formatLedgerDate, formatSignedEuros } = await import('./api/format')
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
    formatSignedEuros,
    fetchWallets: vi.fn(),
    fetchCategories: vi.fn(),
    fetchGroup: vi.fn(),
    createSharedExpense: vi.fn(),
    updateSharedExpense: vi.fn(),
    deleteSharedExpense: vi.fn(),
    resolveGroupMember: vi.fn(),
    revokeGroupInvitation: vi.fn(),
  }
})

const fetchGroupMock = vi.mocked(fetchGroup)
const updateMock = vi.mocked(updateSharedExpense)
const deleteMock = vi.mocked(deleteSharedExpense)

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

const sides = (mine: 'approved' | 'pending', marcos: 'approved' | 'pending') => [
  { member_id: 70, state: mine },
  { member_id: 71, state: marcos },
  { member_id: 72, state: 'unclaimed' as const },
]

/** A dinner I (Ame) paid and entered: my Transactions exist. */
const mine: SharedExpense = {
  id: 500,
  date: '2026-12-01',
  amount: '100.00',
  description: 'Dinner',
  payer_member_id: 70,
  entered_by_member_id: 70,
  changed_by_member_id: 70,
  shares: [
    { member_id: 70, amount: '33.34' },
    { member_id: 71, amount: '33.33' },
    { member_id: 72, amount: '33.33' },
  ],
  sides: sides('approved', 'pending'),
}

/** A lunch Marco paid and entered, with Shares typed by hand; Chiara
 * corrected it last. */
const marcos: SharedExpense = {
  id: 501,
  date: '2026-12-02',
  amount: '50.00',
  description: 'Lunch',
  payer_member_id: 71,
  entered_by_member_id: 71,
  changed_by_member_id: 72,
  shares: [
    { member_id: 70, amount: '10.00' },
    { member_id: 71, amount: '40.00' },
  ],
  sides: sides('pending', 'approved'),
}

const group: Group = {
  id: 7,
  name: 'Sardinia',
  invitation_token: 'tok-1',
  members: [member(70, 'Ame', 0, null), member(71, 'Marco', 1, 3), member(72, 'Chiara', 2, 4)],
  shared_expenses: [marcos, mine],
}

const sharedExpenses = () => screen.getByRole('region', { name: /Shared expenses|Spese condivise/ })

async function openEdit(description: string) {
  renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
  fireEvent.click(
    await screen.findByRole('button', { name: `Edit shared expense ${description}` }),
  )
  return screen.getByRole('dialog', { name: 'Edit shared expense' })
}

const fill = (dialog: HTMLElement, label: string, value: string) =>
  fireEvent.change(within(dialog).getByLabelText(label), { target: { value } })

const options = (dialog: HTMLElement, label: string) =>
  within(within(dialog).getByLabelText(label))
    .getAllByRole('option')
    .map((option) => option.textContent)

beforeEach(() => {
  vi.mocked(fetchWallets).mockResolvedValue(wallets)
  vi.mocked(fetchCategories).mockResolvedValue(categories)
  fetchGroupMock.mockResolvedValue(group)
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('correcting a Shared Expense', () => {
  it('offers Edit on every Shared Expense and says who last changed it', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    // Mine and the one Marco entered alike.
    expect(screen.getByRole('button', { name: 'Edit shared expense Dinner' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Edit shared expense Lunch' })).toBeInTheDocument()
    const [lunch, dinner] = Array.from(
      sharedExpenses().querySelectorAll<HTMLElement>(':scope > ul > li'),
    )
    expect(lunch).toHaveTextContent('entered by Marco · last changed by Chiara')
    expect(dinner).not.toHaveTextContent('last changed by')
  })

  it('starts the form from the Shared Expense, an equal split still equal', async () => {
    const dialog = await openEdit('Dinner')

    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('100.00')
    expect(within(dialog).getByLabelText('Date')).toHaveValue('2026-12-01')
    expect(within(dialog).getByLabelText('Description')).toHaveValue('Dinner')
    expect(within(dialog).getByLabelText('Paid by')).toHaveValue('70')
    expect(within(dialog).getByRole('radio', { name: 'Equally' })).toBeChecked()
    for (const name of ['Ame', 'Marco', 'Chiara']) {
      expect(within(dialog).getByRole('checkbox', { name: new RegExp(`^${name}`) })).toBeChecked()
    }
  })

  it('starts from typed Shares when they are not the equal split', async () => {
    const dialog = await openEdit('Lunch')

    expect(within(dialog).getByRole('radio', { name: 'By amount' })).toBeChecked()
    expect(within(dialog).getByLabelText('Share of Ame')).toHaveValue('10.00')
    expect(within(dialog).getByLabelText('Share of Marco')).toHaveValue('40.00')
    expect(within(dialog).getByLabelText('Share of Chiara')).toHaveValue('')
  })

  it('keeps my Wallet and Category unless I pick others, and shows the corrected Group', async () => {
    const corrected = { ...mine, amount: '90.00' }
    updateMock.mockResolvedValue({ ...group, shared_expenses: [marcos, corrected] })
    const dialog = await openEdit('Dinner')
    expect(options(dialog, 'Paid with')).toEqual(['Same wallet as before', 'Intesa', 'Pocket'])
    expect(options(dialog, 'Category of your share')).toEqual(['Same category as before', 'Food'])
    expect(dialog).toHaveTextContent('Your own transactions for it change on Save.')
    fill(dialog, 'Amount (€)', '90')

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith('', 7, 500, {
        date: '2026-12-01',
        amount: '90.00',
        description: 'Dinner',
        payerMemberId: 70,
        memberIds: [70, 71, 72],
        walletId: null,
        categoryId: null,
      }),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(within(sharedExpenses()).getByText('€90.00')).toBeInTheDocument()
    expect(vi.mocked(createSharedExpense)).not.toHaveBeenCalled()
  })

  it('asks for the paying Wallet when my correction makes me the payer', async () => {
    updateMock.mockResolvedValue(group)
    const dialog = await openEdit('Lunch')
    expect(within(dialog).queryByLabelText('Paid with')).not.toBeInTheDocument()
    fill(dialog, 'Paid by', '70')
    expect(options(dialog, 'Paid with')).toEqual(['Choose a wallet…', 'Intesa', 'Pocket'])

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    expect(within(dialog).getByText('Choose a wallet.')).toBeInTheDocument()
    expect(updateMock).not.toHaveBeenCalled()

    fill(dialog, 'Paid with', '2')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateMock).toHaveBeenCalled())
    expect(updateMock.mock.calls[0].slice(1, 3)).toEqual([7, 501])
    expect(updateMock.mock.calls[0][3]).toMatchObject({
      payerMemberId: 70,
      walletId: 2,
      shares: [
        { memberId: 70, amount: '10.00' },
        { memberId: 71, amount: '40.00' },
      ],
    })
  })

  it('keeps the form open with the rule the server refused the correction for', async () => {
    updateMock.mockRejectedValue(
      Object.assign(new ApiError('Frozen Wallets are read-only', 422), { code: 'wallet.frozen' }),
    )
    const dialog = await openEdit('Dinner')

    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    expect(
      await within(dialog).findByText(
        'One of the wallets involved is frozen: frozen wallets are read-only.',
      ),
    ).toBeInTheDocument()
    expect(within(dialog).queryByText('Frozen Wallets are read-only')).not.toBeInTheDocument()
    expect(within(dialog).getByLabelText('Amount (€)')).toHaveValue('100.00')
  })

  it('is in Italian under Locale it', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />, { locale: 'it' })
    fireEvent.click(
      await screen.findByRole('button', { name: 'Modifica la spesa condivisa Dinner' }),
    )

    const dialog = screen.getByRole('dialog', { name: 'Modifica spesa condivisa' })
    expect(options(dialog, 'Pagata con')[0]).toBe('Stesso portafoglio di prima')
    expect(
      within(dialog).getByRole('button', { name: 'Elimina spesa condivisa' }),
    ).toBeInTheDocument()
    expect(sharedExpenses()).toHaveTextContent('ultima modifica di Chiara')
  })
})

describe('deleting a Shared Expense', () => {
  it('is not offered while entering a new one', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    fireEvent.click(await screen.findByRole('button', { name: 'New shared expense' }))

    const dialog = screen.getByRole('dialog', { name: 'New shared expense' })
    expect(
      within(dialog).queryByRole('button', { name: 'Delete shared expense' }),
    ).not.toBeInTheDocument()
  })

  it('needs a second tap, then removes it from the page — also one someone else entered', async () => {
    deleteMock.mockResolvedValue(undefined)
    const dialog = await openEdit('Lunch')

    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete shared expense' }))

    expect(deleteMock).not.toHaveBeenCalled()
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Tap again to delete it for everyone' }),
    )

    await waitFor(() => expect(deleteMock).toHaveBeenCalledWith('', 7, 501))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(within(sharedExpenses()).queryByText('Lunch')).not.toBeInTheDocument()
    expect(within(sharedExpenses()).getByText('Dinner')).toBeInTheDocument()
  })

  it('keeps it, with the rule, when the server refuses', async () => {
    deleteMock.mockRejectedValue(
      Object.assign(new ApiError('Frozen Wallets are read-only', 422), { code: 'wallet.frozen' }),
    )
    const dialog = await openEdit('Dinner')

    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete shared expense' }))
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Tap again to delete it for everyone' }),
    )

    expect(
      await within(dialog).findByText(
        'One of the wallets involved is frozen: frozen wallets are read-only.',
      ),
    ).toBeInTheDocument()
    expect(within(dialog).queryByText('Frozen Wallets are read-only')).not.toBeInTheDocument()
    expect(within(sharedExpenses()).getByText('Dinner')).toBeInTheDocument()
  })
})
