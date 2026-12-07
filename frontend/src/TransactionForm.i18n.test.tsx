/** i18n Transaction form tests (issue #117): field labels, buttons, and
 * validation errors render in Italian under Locale `it`, English under
 * `en`, with English as the fallback for any untranslated key. */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, screen } from '@testing-library/react'

import { TransactionForm } from './TransactionForm'
import { renderWithIntl } from './test/renderWithIntl'
import type { Category, RecurringCost, Transaction, Wallet } from './api'

vi.mock('./api', () => ({
  TOKEN_KEY: 'budjetame.token',
  ApiError: class ApiError extends Error {},
  apiErrorMessage: (_error: unknown, conflict: string, fallback: string) =>
    conflict || fallback,
  formatEuros: (value: string) => `€${value}`,
  createTransaction: vi.fn(),
  updateTransaction: vi.fn(),
  deleteTransaction: vi.fn(),
}))

vi.mock('./MapPicker', () => ({
  MapPicker: () => null,
}))

import { createTransaction } from './api'

const createTransactionMock = vi.mocked(createTransaction)

const createdAt = '2026-08-01T10:00:00Z'

const wallets: Wallet[] = [
  { id: 1, name: 'Intesa', type: 'checking', balance: '1200.00', frozen: false, created_at: createdAt },
  { id: 2, name: 'Contanti', type: 'cash', balance: '300.00', frozen: false, created_at: createdAt },
]

const categories: Category[] = [
  { id: 1, name: 'Food', icon: '🍕', type: 'expense', color: '#ef4444', created_at: createdAt },
]

const base: Transaction = {
  id: 1,
  type: 'expense',
  amount: '10.00',
  date: '2026-08-23',
  wallet_id: 1,
  source_wallet_id: null,
  destination_wallet_id: null,
  category_id: 1,
  links: [],
  description: null,
  latitude: null,
  longitude: null,
  place_name: null,
  place_id: null,
  warning: false,
  created_at: createdAt,
}

function renderForm(
  locale: string,
  editing: Transaction | null = null,
  recurringCosts: RecurringCost[] = [],
) {
  return renderWithIntl(
    <TransactionForm
      wallets={wallets}
      categories={categories}
      recurringCosts={recurringCosts}
      recurringIncomes={[]}
      editing={editing}
      onSaved={vi.fn()}
      onDeleted={vi.fn()}
      onCancel={vi.fn()}
      onAddCategory={() => {}}
      categoryToSelect={null}
      onAddWallet={() => {}}
      walletToSelect={null}
      onAddRecurringCost={() => {}}
      recurringCostToSelect={null}
      onAddRecurringIncome={() => {}}
      recurringIncomeToSelect={null}
    />,
    { locale },
  )
}

describe('TransactionForm i18n (issue #117)', () => {
  it('renders English labels under locale en', () => {
    renderForm('en')

    expect(screen.getByText('New transaction')).toBeInTheDocument()
    expect(screen.getByText('Amount (€)')).toBeInTheDocument()
    expect(screen.getByText('Date')).toBeInTheDocument()
    expect(screen.getByText('Description')).toBeInTheDocument()
    expect(screen.getByText('Location')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save transaction' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument()
  })

  it('renders Italian labels under locale it', () => {
    renderForm('it')

    expect(screen.getByText('Nuova transazione')).toBeInTheDocument()
    expect(screen.getByText('Importo (€)')).toBeInTheDocument()
    expect(screen.getByText('Data')).toBeInTheDocument()
    expect(screen.getByText('Descrizione')).toBeInTheDocument()
    expect(screen.getByText('Posizione')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Salva transazione' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Annulla' })).toBeInTheDocument()
  })

  it('renders Italian validation errors under locale it', () => {
    renderForm('it')

    // Clear the amount and submit: an empty amount is its own Field Error.
    const amount = screen.getByLabelText('Importo (€)') as HTMLInputElement
    fireEvent.change(amount, { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salva transazione' }))

    expect(screen.getByText('Inserisci un importo')).toBeInTheDocument()
    expect(createTransactionMock).not.toHaveBeenCalled()
  })

  it('renders Italian edit-title and delete button under locale it', () => {
    renderForm('it', { ...base, id: 9 })

    expect(screen.getByText('Modifica transazione')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Elimina transazione' })).toBeInTheDocument()
  })

  it('falls back to English for untranslated keys', () => {
    renderForm('de')

    expect(screen.getByText('New transaction')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save transaction' })).toBeInTheDocument()
  })
})

// --- Several Recurring links (ADR-0041, issue #165) -------------------

describe('TransactionForm link rows in Italian (issue #165)', () => {
  const rent: RecurringCost = {
    id: 1,
    name: 'Affitto',
    amount: '850.00',
    interval_value: 1,
    interval_unit: 'months',
    start_date: '2030-03-01',
    next_due_date: '2030-03-01',
    next_unpaid_occurrence_date: '2030-03-01',
    backlog_count: 0,
    freeze_date: null,
    frozen: false,
    created_at: '2026-08-01T10:00:00Z',
  }

  it('says the row actions and a refused link in Italian', async () => {
    createTransactionMock.mockRejectedValue(
      Object.assign(new Error('The recurring cost "Affitto" is frozen'), {
        status: 422,
        code: 'transaction.frozen_recurring_cost',
        params: { name: 'Affitto' },
      }),
    )
    renderForm('it', null, [rent])

    fireEvent.change(screen.getByLabelText('Importo (€)'), { target: { value: '200' } })
    fireEvent.change(screen.getByLabelText('Uscita ricorrente'), { target: { value: '1' } })
    expect(screen.getByText("Paga l'occorrenza del 2030-03-01.")).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Rimuovi Uscita ricorrente' }),
    ).toBeInTheDocument()
    fireEvent.click(
      screen.getByRole('button', { name: "＋ Aggiungi un'altra uscita ricorrente" }),
    )
    expect(screen.getByLabelText('Uscita ricorrente 2')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Salva transazione' }))

    expect(
      await screen.findByText(
        "«Affitto» è congelata: un'uscita ricorrente congelata non può essere pagata da una nuova transazione.",
      ),
    ).toBeInTheDocument()
  })
})

// --- The kind-flip notice (issue #166) ----------------------------------

describe('TransactionForm kind-flip notice in both Locales (issue #166)', () => {
  const cost = (id: number, name: string): RecurringCost => ({
    id,
    name,
    amount: '30.00',
    interval_value: 1,
    interval_unit: 'months',
    start_date: '2030-03-01',
    next_due_date: '2030-03-01',
    next_unpaid_occurrence_date: '2030-03-01',
    backlog_count: 0,
    freeze_date: null,
    frozen: false,
    created_at: '2026-08-01T10:00:00Z',
  })
  const costs = [cost(1, 'Internet'), cost(2, 'Gas')]

  it('counts the removed links in English', () => {
    renderForm('en', null, costs)

    fireEvent.change(screen.getByLabelText('Recurring Cost'), { target: { value: '1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Income' }))
    expect(screen.getByRole('status')).toHaveTextContent(
      '1 recurring link was removed: the type or the wallets changed what this transaction can pay.',
    )

    fireEvent.click(screen.getByRole('button', { name: 'Expense' }))
    fireEvent.change(screen.getByLabelText('Recurring Cost'), { target: { value: '1' } })
    fireEvent.click(screen.getByRole('button', { name: '＋ Add another recurring cost' }))
    fireEvent.change(screen.getByLabelText('Recurring Cost 2'), { target: { value: '2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Income' }))
    expect(screen.getByRole('status')).toHaveTextContent(
      '2 recurring links were removed: the type or the wallets changed what this transaction can pay.',
    )
  })

  it('counts the removed links in Italian', () => {
    renderForm('it', null, costs)

    fireEvent.change(screen.getByLabelText('Uscita ricorrente'), { target: { value: '1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Entrata' }))
    expect(screen.getByRole('status')).toHaveTextContent(
      '1 collegamento ricorrente è stato rimosso: il tipo o i portafogli hanno cambiato ciò che questa transazione può pagare.',
    )

    fireEvent.click(screen.getByRole('button', { name: 'Spesa' }))
    fireEvent.change(screen.getByLabelText('Uscita ricorrente'), { target: { value: '1' } })
    fireEvent.click(
      screen.getByRole('button', { name: "＋ Aggiungi un'altra uscita ricorrente" }),
    )
    fireEvent.change(screen.getByLabelText('Uscita ricorrente 2'), { target: { value: '2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Entrata' }))
    expect(screen.getByRole('status')).toHaveTextContent(
      '2 collegamenti ricorrenti sono stati rimossi: il tipo o i portafogli hanno cambiato ciò che questa transazione può pagare.',
    )
  })
})
