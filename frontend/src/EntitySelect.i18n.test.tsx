/** i18n entity select and modal-name tests (WCAG 3.1.2): the None option,
 * the "＋ Add …" sentinel and the dialogs' accessible names are said in the
 * Locale, never left in English inside the Italian app. */
import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import { EntitySelect } from './EntitySelect'
import { ImportEntitySelect } from './ImportEntitySelect'
import { TransactionModal } from './TransactionModal'
import { WalletModal } from './WalletModal'
import { renderWithIntl } from './test/renderWithIntl'

vi.mock('./api', () => ({
  TOKEN_KEY: 'budjetame.token',
  ApiError: class ApiError extends Error {},
  apiErrorMessage: (_error: unknown, conflict: string, fallback: string) =>
    conflict || fallback,
  formatEuros: (value: string) => `€${value}`,
  createWallet: vi.fn(),
  renameWallet: vi.fn(),
  freezeWallet: vi.fn(),
  unfreezeWallet: vi.fn(),
  createTransaction: vi.fn(),
  updateTransaction: vi.fn(),
  deleteTransaction: vi.fn(),
}))

vi.mock('./MapPicker', () => ({
  MapPicker: () => null,
}))

function renderSelect(
  locale: string,
  entity: 'wallet' | 'category' | 'recurringCost' | 'recurringIncome',
) {
  return renderWithIntl(
    <EntitySelect
      id="field"
      label="Field"
      value=""
      onChange={vi.fn()}
      options={[{ id: 1, label: 'Intesa' }]}
      entity={entity}
      onAdd={vi.fn()}
    />,
    { locale },
  )
}

describe('EntitySelect i18n', () => {
  it('keeps the English None option and sentinel under locale en', () => {
    renderSelect('en', 'recurringCost')

    expect(screen.getByRole('option', { name: 'None' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: '＋ Add recurring cost…' })).toBeInTheDocument()
  })

  it.each([
    ['wallet', '＋ Aggiungi portafoglio…'],
    ['category', '＋ Aggiungi categoria…'],
    ['recurringCost', '＋ Aggiungi uscita ricorrente…'],
    ['recurringIncome', '＋ Aggiungi entrata ricorrente…'],
  ] as const)('says the %s sentinel in Italian under locale it', (entity, sentinel) => {
    renderSelect('it', entity)

    expect(screen.getByRole('option', { name: 'Nessuno' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: sentinel })).toBeInTheDocument()
  })

  it('says the row editor select sentinel in Italian under locale it', () => {
    renderWithIntl(
      <ImportEntitySelect
        id="field"
        label="Field"
        value=""
        onChange={vi.fn()}
        options={[]}
        entity="wallet"
        onAdd={vi.fn()}
      />,
      { locale: 'it' },
    )

    expect(screen.getByRole('option', { name: '＋ Aggiungi portafoglio…' })).toBeInTheDocument()
  })
})

describe('modal accessible names i18n', () => {
  it('names the Wallet dialog in Italian under locale it', () => {
    renderWithIntl(<WalletModal onSaved={vi.fn()} onClose={vi.fn()} />, { locale: 'it' })

    expect(screen.getByRole('dialog', { name: 'Nuovo portafoglio' })).toBeInTheDocument()
  })

  it('names the Transaction dialog in Italian under locale it', () => {
    renderWithIntl(
      <TransactionModal
        wallets={[]}
        categories={[]}
        recurringCosts={[]}
        recurringIncomes={[]}
        editing={null}
        onSaved={vi.fn()}
        onDeleted={vi.fn()}
        onClose={vi.fn()}
        onAddCategory={vi.fn()}
        categoryToSelect={null}
        onAddWallet={vi.fn()}
        walletToSelect={null}
        onAddRecurringCost={vi.fn()}
        recurringCostToSelect={null}
        onAddRecurringIncome={vi.fn()}
        recurringIncomeToSelect={null}
      />,
      { locale: 'it' },
    )

    expect(screen.getByRole('dialog', { name: 'Nuova transazione' })).toBeInTheDocument()
  })
})
