/** Shared Expense in the Transaction form (issue #153, ADR-0040): the
 * "Split with others" switch of an Expense, in both Locales; the people
 * added one by one, from suggestions or a search; the equal split
 * previewed to the cent; Save sending the form's content once; the Field
 * Errors; and a refused Save said from the catalog. The API barrel is
 * mocked; the form is reached the way the user reaches it, through the
 * Transaction form. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'

import { TransactionForm } from './TransactionForm'
import type { Category, SharedExpenseResult, Transaction, Wallet } from './api'

vi.mock('./api', () => ({
  ApiError: class ApiError extends Error {},
  TOKEN_KEY: 'budjetame.token',
  apiErrorMessage: () => 'Could not save the transaction.',
  formatEuros: (value: string) => `€${value}`,
  createTransaction: vi.fn(),
  updateTransaction: vi.fn(),
  deleteTransaction: vi.fn(),
  saveSharedExpense: vi.fn(),
}))

vi.mock('./MapPicker', () => ({ MapPicker: () => <div data-testid="map-picker" /> }))

import { createTransaction, saveSharedExpense } from './api'

const saveSharedExpenseMock = vi.mocked(saveSharedExpense)
const createTransactionMock = vi.mocked(createTransaction)

const aWallet = (id: number, name: string, type: Wallet['type'], extra: Partial<Wallet> = {}) => ({
  id,
  name,
  type,
  balance: '0.00',
  frozen: false,
  created_at: '2026-01-01T00:00:00Z',
  ...extra,
})

const checking = aWallet(5, 'Checking', 'checking', { balance: '200.00' })
const cash = aWallet(1, 'Cash', 'cash', { balance: '50.00' })
const chicca = aWallet(3, 'Chicca', 'contact')
const marco = aWallet(4, 'Marco', 'contact')
const frozenBank = aWallet(6, 'Old bank', 'checking', { frozen: true })
const frozenContact = aWallet(7, 'Old friend', 'contact', { frozen: true })

const food: Category = {
  id: 11,
  name: 'Food',
  type: 'expense',
  color: '#ef4444',
  icon: null,
} as Category
const salary = { ...food, id: 12, name: 'Salary', type: 'income' } as Category

const written: SharedExpenseResult = { transactions: [], warning: false }

const editing: Transaction = {
  id: 7,
  type: 'expense',
  amount: '4.50',
  date: '2026-08-01',
  wallet_id: 5,
  source_wallet_id: null,
  destination_wallet_id: null,
  category_id: null,
  recurring_cost_id: null,
  recurring_income_id: null,
  occurrence_date: null,
  description: null,
  latitude: null,
  longitude: null,
  place_name: null,
  place_id: null,
  warning: false,
  created_at: '2026-08-01T10:00:00Z',
}

beforeEach(() => {
  saveSharedExpenseMock.mockReset()
  saveSharedExpenseMock.mockResolvedValue(written)
  createTransactionMock.mockReset()
})

function renderForm({
  wallets = [checking, cash, chicca, marco],
  locale = 'en',
  onSharedExpenseSaved = vi.fn() as ((result: SharedExpenseResult) => void) | undefined,
  ...props
}: {
  wallets?: Wallet[]
  locale?: string
  onSharedExpenseSaved?: (result: SharedExpenseResult) => void
  editing?: Transaction | null
  initialValues?: { amount: string } | null
  recentContactIds?: number[]
} = {}) {
  renderWithIntl(
    <TransactionForm
      wallets={wallets}
      categories={[food, salary]}
      recurringCosts={[]}
      recurringIncomes={[]}
      editing={null}
      onSaved={() => {}}
      onSharedExpenseSaved={onSharedExpenseSaved}
      onDeleted={() => {}}
      onCancel={() => {}}
      onAddCategory={() => {}}
      categoryToSelect={null}
      onAddWallet={() => {}}
      walletToSelect={null}
      onAddRecurringCost={() => {}}
      recurringCostToSelect={null}
      onAddRecurringIncome={() => {}}
      recurringIncomeToSelect={null}
      {...props}
    />,
    { locale },
  )
  return { onSharedExpenseSaved }
}

const pickSharedExpense = () =>
  fireEvent.click(screen.getByRole('switch', { name: 'Split with others' }))
const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } })
/** My own tick in the "For" list: its name starts with mine and goes on
 * with my Share once there is one. */
const meBox = () => screen.getByRole('checkbox', { name: /^(Me|Io)\b/ })
const tickMe = () => fireEvent.click(meBox())
/** Adds a Contact Wallet to the "For" list the way one among many is
 * found: typing in the search, then picking the match. */
const search = () => screen.getByRole('combobox', { name: /^(Add someone|Aggiungi qualcuno)$/ })
/** The matches of the search: the selects have options of their own. */
const matches = () => within(screen.getByRole('listbox'))
const add = (name: string) => {
  fireEvent.change(search(), { target: { value: name.slice(0, 3) } })
  fireEvent.click(matches().getByRole('option', { name }))
}
const save = () => fireEvent.click(screen.getByRole('button', { name: 'Save' }))
/** The entry of one person in the "For" list, where their Share shows. */
const person = (name: string) =>
  name === 'Me'
    ? (meBox().closest('label') as HTMLElement)
    : (screen.getByRole('button', { name: `Remove ${name}` }).closest('li') as HTMLElement)

describe('Shared Expense as a switch of an Expense', () => {
  it('leaves the Type picker its three types and offers the switch on an Expense', () => {
    renderForm()

    expect(
      screen
        .getAllByRole('button', { pressed: false })
        .concat(screen.getAllByRole('button', { pressed: true }))
        .map((button) => button.textContent)
        .sort(),
    ).toEqual(['Expense', 'Income', 'Transfer'])
    expect(screen.getByRole('switch', { name: 'Split with others' })).not.toBeChecked()

    pickSharedExpense()

    expect(screen.getByRole('switch', { name: 'Split with others' })).toBeChecked()
    expect(screen.getByRole('button', { name: 'Expense' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByLabelText('Paid with')).toBeInTheDocument()
  })

  it('is not offered on an Income or a Transfer, and picking one ends the split', () => {
    renderForm()
    fireEvent.click(screen.getByRole('button', { name: 'Income' }))
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Expense' }))
    pickSharedExpense()
    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))

    expect(screen.queryByLabelText('Paid with')).not.toBeInTheDocument()
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
  })

  it('is offered in Italian as "Dividi con altri", with the form in Italian', () => {
    renderForm({ locale: 'it' })

    fireEvent.click(screen.getByRole('switch', { name: 'Dividi con altri' }))

    expect(screen.getByLabelText('Pagata con')).toBeInTheDocument()
    expect(screen.getByLabelText('Categoria della tua quota')).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'Io' })).toBeChecked()
  })

  it('is not offered while editing a Transaction or completing a Draft', () => {
    renderForm({ editing })
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
  })

  it('is not offered for a Draft Transaction opened pre-filled', () => {
    renderForm({ initialValues: { amount: '10.00' } })
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
  })

  it('keeps the amount, date and description typed before it was picked', () => {
    renderForm()
    type('Amount (€)', '60')
    type('Date', '2026-12-01')
    type('Description', 'Dinner')

    pickSharedExpense()

    expect(screen.getByLabelText('Amount (€)')).toHaveValue('60')
    expect(screen.getByLabelText('Date')).toHaveValue('2026-12-01')
    expect(screen.getByLabelText('Description')).toHaveValue('Dinner')

    // …and switching it off again loses nothing either.
    type('Amount (€)', '61')
    pickSharedExpense()
    expect(screen.getByLabelText('Amount (€)')).toHaveValue('61')
    expect(screen.queryByLabelText('Paid with')).not.toBeInTheDocument()
  })
})

describe('the Shared Expense form', () => {
  it('offers only active Wallets: my own to pay with, Contact Wallets to split with', () => {
    renderForm({ wallets: [checking, cash, chicca, marco, frozenBank, frozenContact] })
    pickSharedExpense()

    const paying = screen.getByLabelText('Paid with')
    expect(within(paying).getAllByRole('option').map((option) => option.textContent)).toEqual([
      'Checking (€200.00)',
      'Cash (€50.00)',
    ])
    expect(screen.getByRole('checkbox', { name: 'Me' })).toBeChecked()
    expect(screen.getByRole('button', { name: 'Add Chicca' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add Marco' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add Old friend' })).not.toBeInTheDocument()

    fireEvent.change(search(), { target: { value: 'old' } })
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
    expect(screen.getByText('No contact matches.')).toBeInTheDocument()
  })

  it('suggests the recent people first, five at most, and finds the others by name', () => {
    const many = ['Anna', 'Bea', 'Carlo', 'Dario', 'Elsa', 'Fabio', 'Gino', 'Ugo'].map(
      (name, index) => aWallet(20 + index, name, 'contact'),
    )
    renderForm({ wallets: [checking, ...many], recentContactIds: [27, 22] })
    pickSharedExpense()

    expect(
      screen.getAllByRole('button', { name: /^Add / }).map((button) => button.textContent),
    ).toEqual(['Ugo', 'Carlo', 'Anna', 'Bea', 'Dario'])

    fireEvent.change(search(), { target: { value: 'FAB' } })
    expect(matches().getAllByRole('option').map((option) => option.textContent)).toEqual(['Fabio'])
    fireEvent.click(matches().getByRole('option', { name: 'Fabio' }))

    // In, out of the suggestions, and the search ready for the next one.
    expect(person('Fabio')).toBeInTheDocument()
    expect(search()).toHaveValue('')
    expect(screen.getAllByRole('button', { name: /^Add / })).toHaveLength(5)
    expect(screen.queryByRole('button', { name: 'Add Fabio' })).not.toBeInTheDocument()
  })

  it('takes someone out again with their Remove button', () => {
    renderForm()
    pickSharedExpense()
    fireEvent.click(screen.getByRole('button', { name: 'Add Chicca' }))

    fireEvent.click(screen.getByRole('button', { name: 'Remove Chicca' }))

    expect(screen.queryByRole('button', { name: 'Remove Chicca' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add Chicca' })).toBeInTheDocument()
  })

  it('adds the first match on Enter, without saving', () => {
    renderForm()
    pickSharedExpense()
    fireEvent.change(search(), { target: { value: 'mar' } })

    fireEvent.keyDown(search(), { key: 'Enter' })

    expect(person('Marco')).toBeInTheDocument()
    expect(saveSharedExpenseMock).not.toHaveBeenCalled()
  })

  it('shows the equal split to the cent, the leftover cents in the listed order', () => {
    renderForm()
    pickSharedExpense()
    type('Amount (€)', '100')
    // Added in the other order: the list's order decides, not the taps'.
    add('Marco')
    add('Chicca')

    expect(person('Me')).toHaveTextContent('€33.34')
    expect(person('Chicca')).toHaveTextContent('€33.33')
    expect(person('Marco')).toHaveTextContent('€33.33')

    tickMe()

    expect(person('Me')).not.toHaveTextContent('€')
    expect(person('Chicca')).toHaveTextContent('€50.00')
    expect(person('Marco')).toHaveTextContent('€50.00')
  })

  it('saves the form once and hands back what was written', async () => {
    const { onSharedExpenseSaved } = renderForm()
    pickSharedExpense()
    type('Amount (€)', '60,5')
    type('Date', '2026-12-01')
    type('Description', ' Dinner ')
    type('Paid with', '1')
    type('Category of your share', '11')
    add('Chicca')
    add('Marco')

    save()

    await waitFor(() => expect(onSharedExpenseSaved).toHaveBeenCalledWith(written))
    expect(saveSharedExpenseMock).toHaveBeenCalledTimes(1)
    expect(saveSharedExpenseMock).toHaveBeenCalledWith('', {
      date: '2026-12-01',
      amount: '60.50',
      description: 'Dinner',
      walletId: 1,
      categoryId: 11,
      contactWalletIds: [3, 4],
      includeMe: true,
    })
    expect(createTransactionMock).not.toHaveBeenCalled()
  })

  it('asks for no Category and sends none when I am not included', async () => {
    renderForm()
    pickSharedExpense()
    type('Amount (€)', '60')
    type('Category of your share', '11')
    add('Chicca')

    tickMe()

    expect(screen.queryByLabelText('Category of your share')).not.toBeInTheDocument()
    save()
    await waitFor(() => expect(saveSharedExpenseMock).toHaveBeenCalled())
    expect(saveSharedExpenseMock.mock.calls[0][1]).toMatchObject({
      categoryId: null,
      contactWalletIds: [3],
      includeMe: false,
    })
  })

  it('offers only Expense Categories for my Share', () => {
    renderForm()
    pickSharedExpense()

    expect(
      within(screen.getByLabelText('Category of your share'))
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).toEqual(['Uncategorized', 'Food'])
  })

  it('gives the warning the Transaction form gives when the Cash Wallet would go negative', () => {
    renderForm()
    pickSharedExpense()
    type('Paid with', '1')
    add('Chicca')

    type('Amount (€)', '50')
    expect(screen.getByText(/Cash: €50.00 →/)).toHaveTextContent('€0.00')
    expect(screen.queryByText(/This will make your Cash wallet negative/)).not.toBeInTheDocument()

    // The whole amount leaves the paying Wallet, not only my Share.
    type('Amount (€)', '60')
    expect(screen.getByText(/This will make your Cash wallet negative/)).toBeInTheDocument()

    type('Paid with', '5')
    expect(screen.queryByText(/This will make your Cash wallet negative/)).not.toBeInTheDocument()
  })
})

describe('the Shared Expense form refuses a Save with Field Errors', () => {
  it('when no Contact Wallet is ticked and the amount is empty', () => {
    renderForm()
    pickSharedExpense()

    save()

    expect(screen.getByText('Add at least one contact.')).toBeInTheDocument()
    expect(screen.getByText('Enter an amount')).toBeInTheDocument()
    expect(saveSharedExpenseMock).not.toHaveBeenCalled()
  })

  it('when the amount is too small to give everyone a cent', () => {
    renderForm()
    pickSharedExpense()
    type('Amount (€)', '0.02')
    add('Chicca')
    add('Marco')

    save()

    expect(
      screen.getByText('The amount is too small to give everyone a cent.'),
    ).toBeInTheDocument()
    expect(saveSharedExpenseMock).not.toHaveBeenCalled()
  })

  it('when there is no Wallet of my own to pay with', () => {
    renderForm({ wallets: [chicca, frozenBank] })
    pickSharedExpense()
    type('Amount (€)', '10')
    add('Chicca')

    save()

    expect(screen.getByText('Choose a wallet.')).toBeInTheDocument()
    expect(saveSharedExpenseMock).not.toHaveBeenCalled()
  })

  it('says there is nobody to split with when I have no Contact Wallet', () => {
    renderForm({ wallets: [checking] })
    pickSharedExpense()

    expect(
      screen.getByText('You have no active Contact wallet yet: create one in the Wallets tab.'),
    ).toBeInTheDocument()
  })
})

/** A person's typed Share, in "By amount"; mine is "Your share". */
const shareOf = (name: string) =>
  screen.getByLabelText(name === 'Me' ? 'Your share' : `Share of ${name}`)
const typeShare = (name: string, value: string) =>
  fireEvent.change(shareOf(name), { target: { value } })
const byAmount = () => fireEvent.click(screen.getByRole('radio', { name: 'By amount' }))

describe('Shares typed one by one (issue #154)', () => {
  it('saves each typed Share, mine first, the people in the listed order', async () => {
    renderForm()
    pickSharedExpense()
    type('Amount (€)', '60')
    type('Date', '2026-12-01')
    type('Category of your share', '11')
    byAmount()
    add('Marco')
    add('Chicca')
    typeShare('Marco', '14,50')
    typeShare('Me', '10')
    typeShare('Chicca', '35.5')

    expect(screen.getByText('Left to assign: €0.00')).toBeInTheDocument()
    save()

    await waitFor(() => expect(saveSharedExpenseMock).toHaveBeenCalledTimes(1))
    expect(saveSharedExpenseMock).toHaveBeenCalledWith('', {
      date: '2026-12-01',
      amount: '60.00',
      description: '',
      walletId: 5,
      categoryId: 11,
      contactWalletIds: [3, 4],
      includeMe: true,
      myShare: '10.00',
      contactShares: ['35.50', '14.50'],
    })
  })

  it('leaves me out when my Share is empty', async () => {
    renderForm()
    pickSharedExpense()
    type('Amount (€)', '60')
    byAmount()
    add('Marco')
    typeShare('Marco', '60')

    expect(screen.queryByLabelText('Category of your share')).not.toBeInTheDocument()
    save()

    await waitFor(() => expect(saveSharedExpenseMock).toHaveBeenCalled())
    expect(saveSharedExpenseMock.mock.calls[0][1]).toMatchObject({
      categoryId: null,
      contactWalletIds: [4],
      includeMe: false,
      myShare: null,
      contactShares: ['60.00'],
    })
  })

  it('refuses a Save with a Field Error unless they sum exactly to the amount', () => {
    renderForm()
    pickSharedExpense()
    type('Amount (€)', '60')
    byAmount()
    add('Chicca')
    typeShare('Me', '10')
    typeShare('Chicca', '49.99')

    expect(screen.getByText('Left to assign: €0.01')).toBeInTheDocument()
    save()

    expect(
      screen.getByText('The shares add up to €59.99, not €60.00.'),
    ).toBeInTheDocument()
    expect(saveSharedExpenseMock).not.toHaveBeenCalled()
  })

  it('refuses a Share that is not an amount, and Shares typed for nobody else', () => {
    renderForm()
    pickSharedExpense()
    type('Amount (€)', '60')
    byAmount()
    typeShare('Me', '60')

    save()
    expect(screen.getByText('Add at least one contact.')).toBeInTheDocument()

    add('Chicca')
    typeShare('Chicca', 'abc')
    save()
    expect(screen.getByText('Each share must be an amount above zero.')).toBeInTheDocument()
    expect(saveSharedExpenseMock).not.toHaveBeenCalled()
  })

  it('never quietly leaves out someone added with no Share typed', () => {
    renderForm()
    pickSharedExpense()
    type('Amount (€)', '60')
    byAmount()
    add('Chicca')
    add('Marco')
    typeShare('Marco', '60')

    save()

    expect(screen.getByText('Each share must be an amount above zero.')).toBeInTheDocument()
    expect(saveSharedExpenseMock).not.toHaveBeenCalled()
  })

  it('keeps the people and the typed Shares when switching between the two', () => {
    renderForm()
    pickSharedExpense()
    type('Amount (€)', '60')
    add('Chicca')
    byAmount()
    add('Marco')
    typeShare('Marco', '20')

    fireEvent.click(screen.getByRole('radio', { name: 'Equally' }))
    expect(person('Chicca')).toHaveTextContent('€20.00')
    expect(person('Marco')).toHaveTextContent('€20.00')

    byAmount()
    expect(shareOf('Marco')).toHaveValue('20')
  })

  it('is offered in Italian', () => {
    renderForm({ locale: 'it' })
    fireEvent.click(screen.getByRole('switch', { name: 'Dividi con altri' }))
    fireEvent.click(screen.getByRole('radio', { name: 'Per importo' }))
    fireEvent.click(screen.getByRole('button', { name: 'Aggiungi Chicca' }))

    expect(screen.getByLabelText('Quota di Chicca')).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'In parti uguali' })).toBeInTheDocument()
  })
})

describe('Paid by a Contact Wallet (issue #154)', () => {
  const paidBy = (value: string) => type('Paid by', value)

  it('lists me and my active Contact Wallets', () => {
    renderForm({ wallets: [checking, cash, chicca, marco, frozenBank, frozenContact] })
    pickSharedExpense()

    expect(
      within(screen.getByLabelText('Paid by'))
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).toEqual(['Me', 'Chicca', 'Marco'])
    expect(screen.getByLabelText('Paid by')).toHaveValue('me')
  })

  it('asks only for my Share and its Category, and saves one Expense on that Contact Wallet', async () => {
    const { onSharedExpenseSaved } = renderForm()
    pickSharedExpense()
    type('Date', '2026-12-01')
    type('Description', 'Dinner')

    paidBy('4')

    expect(screen.queryByLabelText('Paid with')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Amount (€)')).not.toBeInTheDocument()
    expect(screen.queryAllByRole('checkbox')).toEqual([])
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
    expect(screen.getByText("Save writes one expense of your share on Marco's wallet.")).toBeInTheDocument()

    type('Your share (€)', '20')
    type('Category of your share', '11')
    save()

    await waitFor(() => expect(onSharedExpenseSaved).toHaveBeenCalledWith(written))
    expect(saveSharedExpenseMock).toHaveBeenCalledWith('', {
      date: '2026-12-01',
      amount: '20.00',
      description: 'Dinner',
      walletId: null,
      categoryId: 11,
      contactWalletIds: [],
      includeMe: true,
      paidByWalletId: 4,
    })
  })

  it('refuses a Save with no Share of mine', () => {
    renderForm()
    pickSharedExpense()
    paidBy('3')

    save()

    expect(screen.getByText('Enter an amount')).toBeInTheDocument()
    expect(saveSharedExpenseMock).not.toHaveBeenCalled()
  })

  it('restores the full form, as typed, when switched back to me', () => {
    renderForm()
    pickSharedExpense()
    type('Amount (€)', '60')
    type('Paid with', '1')
    byAmount()
    add('Chicca')
    typeShare('Chicca', '25')

    paidBy('3')
    type('Your share (€)', '30')
    paidBy('me')

    expect(screen.getByLabelText('Amount (€)')).toHaveValue('60')
    expect(screen.getByLabelText('Paid with')).toHaveValue('1')
    expect(screen.getByRole('radio', { name: 'By amount' })).toBeChecked()
    expect(shareOf('Chicca')).toHaveValue('25')
  })

  it('is offered in Italian', () => {
    renderForm({ locale: 'it' })
    fireEvent.click(screen.getByRole('switch', { name: 'Dividi con altri' }))
    fireEvent.change(screen.getByLabelText('Pagata da'), { target: { value: '3' } })

    expect(screen.getByLabelText('La tua quota (€)')).toBeInTheDocument()
    expect(within(screen.getByLabelText('Pagata da')).getByRole('option', { name: 'Io' })).toBeInTheDocument()
  })
})

describe('a Save the server refuses', () => {
  const refusal = (code?: string) =>
    Object.assign(new Error('The English detail'), { status: 422, code, params: {} })

  const fillAndSave = () => {
    type('Amount (€)', '60')
    add('Chicca')
    fireEvent.click(screen.getByRole('button', { name: /^(Save|Salva)$/ }))
  }

  it('is said from the catalog by the rule code, in the Account Locale', async () => {
    saveSharedExpenseMock.mockRejectedValue(refusal('wallet.frozen'))
    const { onSharedExpenseSaved } = renderForm({ locale: 'it' })
    fireEvent.click(screen.getByRole('switch', { name: 'Dividi con altri' }))
    fireEvent.change(screen.getByLabelText('Importo (€)'), { target: { value: '60' } })
    add('Chicca')
    fireEvent.click(screen.getByRole('button', { name: 'Salva' }))

    expect(
      await screen.findByText(
        'Uno dei portafogli coinvolti è congelato: i portafogli congelati sono in sola lettura.',
      ),
    ).toBeInTheDocument()
    expect(screen.queryByText('The English detail')).not.toBeInTheDocument()
    expect(onSharedExpenseSaved).not.toHaveBeenCalled()
  })

  it('says Shares that do not sum with the amounts the server names', async () => {
    saveSharedExpenseMock.mockRejectedValue(
      Object.assign(new Error('The English detail'), {
        status: 422,
        code: 'shared_expense.shares_sum',
        params: { sum: '59.99', amount: '60.00' },
      }),
    )
    renderForm()
    pickSharedExpense()
    fillAndSave()

    expect(
      await screen.findByText('The shares add up to €59.99, not €60.00.'),
    ).toBeInTheDocument()
  })

  it("says a ledger rule a line breaks from the catalog too, in both Locales", async () => {
    saveSharedExpenseMock.mockRejectedValue(refusal('transaction.category_type'))
    renderForm()
    pickSharedExpense()
    fillAndSave()

    expect(
      await screen.findByText('The category is not of this kind of transaction.'),
    ).toBeInTheDocument()
    expect(screen.queryByText('The English detail')).not.toBeInTheDocument()
  })

  it('says a ledger rule in Italian', async () => {
    saveSharedExpenseMock.mockRejectedValue(refusal('transaction.category_type'))
    renderForm({ locale: 'it' })
    fireEvent.click(screen.getByRole('switch', { name: 'Dividi con altri' }))
    fireEvent.change(screen.getByLabelText('Importo (€)'), { target: { value: '60' } })
    add('Chicca')
    fireEvent.click(screen.getByRole('button', { name: 'Salva' }))

    expect(
      await screen.findByText('La categoria non è di questo tipo di transazione.'),
    ).toBeInTheDocument()
  })

  it('without a known code is a generic message, never the server English', async () => {
    saveSharedExpenseMock.mockRejectedValue(refusal())
    renderForm()
    pickSharedExpense()
    fillAndSave()

    expect(await screen.findByText('Could not save the shared expense.')).toBeInTheDocument()
    expect(screen.queryByText('The English detail')).not.toBeInTheDocument()
    // The form stays, ready for another attempt.
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled()
  })
})
