/** The Transaction form's type-cascade forks (issue #17).

 * The Expense/Income/Transfer cascade forks in exactly four places: which
 * Wallets a Transaction moves money between, how the projected balance reads,
 * whether a Category applies, and the type picker at the root. Each branch
 * lives here as a small presentational component; TransactionForm keeps the
 * state, the handlers and the shared layout (amount/date, description,
 * location, actions). Nothing here changes what is rendered — it is the same
 * JSX, moved.
 */

import { useIntl } from 'react-intl'

import type { Category, RecurringCost, RecurringIncome, Wallet } from './api'
import { formatEuros } from './api'
import type { TransferProjection } from './balanceProjection'
import { FieldError } from './FieldError'
import { fieldErrorProps, type FieldErrors } from './validation'
import { EntitySelect } from './EntitySelect'
import { NON_CONTACT_WALLET_TYPES } from './transactions'

export type TransactionFormType = 'expense' | 'income' | 'transfer'

/** Which Wallet field a Transaction form's inline-create sentinel was
 * picked from (ADR-0013): 'wallet' for an Expense/Income's single Wallet
 * select, 'source' or 'destination' for a Transfer's From/To. The screen
 * reports the newly created Wallet back with this target, so the form
 * auto-selects it into the exact field — the only one that changes. */
export type WalletTarget = 'wallet' | 'source' | 'destination'

const TYPE_LABELS: Record<TransactionFormType, string> = {
  expense: 'txForm.type.expense',
  income: 'txForm.type.income',
  transfer: 'txForm.type.transfer',
}

export function TypeSelector({
  active,
  disabled,
  onSelect,
}: {
  active: TransactionFormType
  disabled: boolean
  onSelect: (type: TransactionFormType) => void
}) {
  const { formatMessage } = useIntl()
  const choices: TransactionFormType[] = ['expense', 'income', 'transfer']
  return (
    <div className="flex gap-2">
      {choices.map((choice) => (
        <button
          key={choice}
          type="button"
          disabled={disabled}
          aria-pressed={active === choice}
          onClick={() => onSelect(choice)}
          className={`flex-1 rounded-lg px-4 py-2 text-sm font-medium ${
            active === choice ? 'bg-indigo-600 text-white' : 'bg-slate-100 text-slate-600'
          } disabled:opacity-60`}
        >
          {formatMessage({ id: TYPE_LABELS[choice] })}
        </button>
      ))}
    </div>
  )
}

/** The "Split with others" switch under an Expense's Type picker (issue
 * #153, ADR-0040): on, the form becomes the Shared Expense form. A Shared
 * Expense is a way of entering an Expense with Contact Wallets, which
 * writes Transactions of the three types — not a fourth type, so not a
 * fourth button. */
export function SplitSwitch({
  checked,
  onChange,
}: {
  checked: boolean
  onChange: (checked: boolean) => void
}) {
  const { formatMessage } = useIntl()
  return (
    <label className="flex items-center justify-between gap-3 text-sm font-medium text-slate-700">
      {formatMessage({ id: 'txForm.split' })}
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={formatMessage({ id: 'txForm.split' })}
        onClick={() => onChange(!checked)}
        className={`relative h-6 w-11 shrink-0 rounded-full transition-colors ${
          checked ? 'bg-indigo-600' : 'bg-slate-300'
        }`}
      >
        <span
          className={`absolute top-0.5 left-0.5 h-5 w-5 rounded-full bg-white shadow transition-transform ${
            checked ? 'translate-x-5' : ''
          }`}
        />
      </button>
    </label>
  )
}

/** The single-Wallet select an Expense or Income moves money through, with
 * the inline "＋ Add wallet…" sentinel (ADR-0013): the shared EntitySelect
 * wrapper renders it always last and reverts the field on a sentinel pick;
 * the screen hosts the inner New wallet modal. An Expense may pick a
 * Contact Wallet — one Transaction records consumption the contact paid
 * for, the Balance moving toward zero or negative (ADR-0017) — while an
 * Income never may: money coming in from a contact is a Transfer, and a
 * gift is an Income on the user's own Wallet, so the Income picker still
 * filters Contact Wallets out. */
export function WalletField({
  wallets,
  type,
  value,
  disabled,
  onChange,
  onAdd,
  errors,
}: {
  wallets: Wallet[]
  /** The Expense or Income the field belongs to: Expense allows Contact
   * Wallets, Income does not. */
  type: 'expense' | 'income'
  value: number | undefined
  disabled: boolean
  onChange: (walletId: number) => void
  /** Opens the Wallet create modal, hosted by the screen. */
  onAdd: () => void
  /** The form's Field Errors (ADR-0029): this field's entry, when
   * present, renders inline beneath the select and wires the error aria
   * onto it. */
  errors: FieldErrors
}) {
  const { formatMessage } = useIntl()
  const spendableWallets =
    type === 'expense'
      ? wallets
      : wallets.filter((wallet) => NON_CONTACT_WALLET_TYPES.includes(wallet.type))
  return (
    <div>
      <EntitySelect
        id="tx-wallet"
        label={formatMessage({ id: 'txForm.wallet' })}
        required
        disabled={disabled}
        value={value ?? ''}
        onChange={(next) => {
          if (next !== '') onChange(next)
        }}
        options={spendableWallets.map((wallet) => ({
          id: wallet.id,
          label: `${wallet.name} (${formatEuros(wallet.balance)})`,
        }))}
        entity="wallet"
        onAdd={onAdd}
        errorProps={fieldErrorProps('wallet', errors)}
      />
      <FieldError field="wallet" errors={errors} />
      <p className="mt-1 text-xs text-slate-500">
        {type === 'expense'
          ? formatMessage({ id: 'txForm.wallet.contactExplanation' })
          : formatMessage({ id: 'txForm.validation.incomeNoContact' })}
      </p>
    </div>
  )
}

/** The From/To Wallet selects a Transfer moves money between. Each carries
 * the inline "＋ Add wallet…" sentinel (ADR-0013); picking one opens the
 * New wallet modal with all four types — including Contact — since
 * Transfers are where Contact Wallets belong. The screen reports the new
 * Wallet back with the exact field whose sentinel was picked, so only that
 * field auto-selects it. */
export function TransferWalletFields({
  wallets,
  sourceWalletId,
  destinationWalletId,
  disabled,
  openLeg = null,
  onSourceChange,
  onDestinationChange,
  onAdd,
  errors,
}: {
  wallets: Wallet[]
  sourceWalletId: number | undefined
  destinationWalletId: number | undefined
  disabled: boolean
  /** The one leg that stays open while `disabled` (issue #156): the
   * Wallet of one's own in a mirrored Draft. */
  openLeg?: 'source' | 'destination' | null
  onSourceChange: (walletId: number) => void
  onDestinationChange: (walletId: number) => void
  /** Opens the Wallet create modal, hosted by the screen, with the field
   * whose sentinel was picked. */
  onAdd: (target: 'source' | 'destination') => void
  /** The form's Field Errors (ADR-0029), handed to both legs. */
  errors: FieldErrors
}) {
  const { formatMessage } = useIntl()
  return (
    <div className="grid grid-cols-2 gap-3">
      <WalletSelect
        id="tx-source"
        label={formatMessage({ id: 'txForm.transfer.from' })}
        field="source"
        wallets={wallets}
        value={sourceWalletId}
        disabled={disabled && openLeg !== 'source'}
        onChange={onSourceChange}
        onAdd={() => onAdd('source')}
        errors={errors}
      />
      <WalletSelect
        id="tx-destination"
        label={formatMessage({ id: 'txForm.transfer.to' })}
        field="destination"
        wallets={wallets}
        value={destinationWalletId}
        disabled={disabled && openLeg !== 'destination'}
        onChange={onDestinationChange}
        onAdd={() => onAdd('destination')}
        errors={errors}
      />
    </div>
  )
}

/** The Category select an Expense or Income carries (Transfers never do),
 * with the inline "＋ Add category…" sentinel (ADR-0013): the shared
 * EntitySelect wrapper renders it always last, after None, and reverts the
 * field on a sentinel pick; the screen hosts the inner New category modal,
 * locked to this field's type (Expense for an Expense, Income for an
 * Income). */
export function CategoryField({
  categories,
  type,
  value,
  onChange,
  onAdd,
}: {
  categories: Category[]
  type: 'expense' | 'income'
  value: number | null
  onChange: (categoryId: number | null) => void
  /** Opens the Category create modal, hosted by the screen. */
  onAdd: () => void
}) {
  const { formatMessage } = useIntl()
  const matchingCategories = categories.filter((category) => category.type === type)
  return (
    <EntitySelect
      id="tx-category"
      label={formatMessage({ id: 'txForm.category' })}
      value={value ?? ''}
      onChange={(categoryId) => onChange(categoryId === '' ? null : categoryId)}
      options={matchingCategories.map((category) => ({
        id: category.id,
        label: category.icon !== null ? `${category.icon} ${category.name}` : category.name,
      }))}
      entity="category"
      onAdd={onAdd}
    />
  )
}

/** The Recurring Cost select an Expense carries (issue #57) — and a
 * Transfer whose destination is a Contact Wallet (ADR-0027): money out to
 * a tracked person pays a Recurring Cost like an Expense does. Income
 * never renders it, and a Transfer shows it only while the chosen pair
 * qualifies. Picking a cost signs it as paid, and
 * the helper names the Occurrence the link will pay: `occurrenceDate` is the
 * oldest Unpaid Occurrence's own date for a new link, or the stored pin when
 * the form is editing the very link already on the Transaction (which must
 * never be reassigned by a mere date edit). The None option unlinks. The
 * select carries the inline "＋ Add recurring cost…" sentinel (ADR-0013),
 * like the Category and Wallet fields: picking it opens the Recurring Cost
 * create modal hosted by the screen, which reports the new definition back
 * for auto-selection. */
export function RecurringCostField({
  costs,
  value,
  occurrenceDate,
  onChange,
  onAdd,
}: {
  costs: RecurringCost[]
  value: number | null
  occurrenceDate: string | null
  onChange: (costId: number | null) => void
  /** Opens the Recurring Cost create modal, hosted by the screen. */
  onAdd: () => void
}) {
  const { formatMessage } = useIntl()
  return (
    <div>
      <EntitySelect
        id="tx-recurring-cost"
        label={formatMessage({ id: 'txForm.recurringCost' })}
        value={value ?? ''}
        onChange={(costId) => onChange(costId === '' ? null : costId)}
        options={costs.map((cost) => ({ id: cost.id, label: cost.name }))}
        entity="recurring cost"
        onAdd={onAdd}
      />
      {value !== null && occurrenceDate !== null && (
        <p className="mt-1 text-xs text-slate-500">
          Pays the occurrence of {occurrenceDate}.
        </p>
      )}
    </div>
  )
}

/** The Recurring Income select an Income carries (issue #61), mirroring the
 * Recurring Cost select: Incomes only — Expense never renders it, and a
 * Transfer renders it only while the pair qualifies (ADR-0027: money in
 * from a Contact Wallet receives a Recurring Income like an Income does).
 * Picking an income signs it as received, and the helper names the
 * Occurrence the link will pay: `occurrenceDate` is the oldest Unpaid
 * Occurrence's own date for a new link, or the stored pin when the form is
 * editing the very link already on the Transaction (which must never be
 * reassigned by a mere date edit). The None option unlinks. The select
 * carries the inline "＋ Add recurring income…" sentinel (ADR-0013), the
 * mirror of the cost field's. */
export function RecurringIncomeField({
  incomes,
  value,
  occurrenceDate,
  onChange,
  onAdd,
}: {
  incomes: RecurringIncome[]
  value: number | null
  occurrenceDate: string | null
  onChange: (incomeId: number | null) => void
  /** Opens the Recurring Income create modal, hosted by the screen. */
  onAdd: () => void
}) {
  const { formatMessage } = useIntl()
  return (
    <div>
      <EntitySelect
        id="tx-recurring-income"
        label={formatMessage({ id: 'txForm.recurringIncome' })}
        value={value ?? ''}
        onChange={(incomeId) => onChange(incomeId === '' ? null : incomeId)}
        options={incomes.map((income) => ({ id: income.id, label: income.name }))}
        entity="recurring income"
        onAdd={onAdd}
      />
      {value !== null && occurrenceDate !== null && (
        <p className="mt-1 text-xs text-slate-500">
          {formatMessage({ id: 'txForm.paysOccurrence' }, { date: occurrenceDate })}
        </p>
      )}
    </div>
  )
}

/** The projected balance of the one Wallet an Expense/Income moves. */
export function WalletBalancePreview({
  wallet,
  before,
  after,
  willWarn,
}: {
  wallet: Wallet
  before: number
  after: number
  willWarn: boolean
}) {
  const { formatMessage } = useIntl()
  return (
    <p className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700">
      {wallet.name}: {formatEuros(before.toFixed(2))} →{' '}
      <span className="font-semibold">{formatEuros(after.toFixed(2))}</span>
      {willWarn && (
        <span className="mt-1 block text-amber-700">
          ⚠ {formatMessage({ id: 'txForm.negativeCashWarning' })}
        </span>
      )}
    </p>
  )
}

/** The projected balances of both Wallets a Transfer moves between. */
export function TransferBalancePreview({
  source,
  destination,
  projection,
  willWarn,
}: {
  source: Wallet
  destination: Wallet
  projection: TransferProjection
  willWarn: boolean
}) {
  const { formatMessage } = useIntl()
  return (
    <p className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700">
      {source.name}: {formatEuros(projection.source.before.toFixed(2))} →{' '}
      <span className="font-semibold">
        {formatEuros(projection.source.after.toFixed(2))}
      </span>
      <span className="mx-1">·</span>
      {destination.name}: {formatEuros(projection.destination.before.toFixed(2))} →{' '}
      <span className="font-semibold">
        {formatEuros(projection.destination.after.toFixed(2))}
      </span>
      {willWarn && (
        <span className="mt-1 block text-amber-700">
          ⚠ {formatMessage({ id: 'txForm.negativeCashWarning' })}
        </span>
      )}
    </p>
  )
}

function WalletSelect({
  id,
  label,
  field,
  wallets,
  value,
  disabled,
  onChange,
  onAdd,
  errors,
}: {
  id: string
  label: string
  /** The Field Error key for this leg — 'source' or 'destination'. */
  field: 'source' | 'destination'
  wallets: Wallet[]
  value: number | undefined
  disabled: boolean
  onChange: (walletId: number) => void
  onAdd: () => void
  errors: FieldErrors
}) {
  return (
    <div>
      <EntitySelect
        id={id}
        label={label}
        required
        disabled={disabled}
        value={value ?? ''}
        onChange={(next) => {
          if (next !== '') onChange(next)
        }}
        options={wallets.map((wallet) => ({
          id: wallet.id,
          label: `${wallet.name} (${formatEuros(wallet.balance)})`,
        }))}
        entity="wallet"
        onAdd={onAdd}
        errorProps={fieldErrorProps(field, errors)}
      />
      <FieldError field={field} errors={errors} />
    </div>
  )
}
