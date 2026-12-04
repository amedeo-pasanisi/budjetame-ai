import { useState, type FormEvent, type ReactNode } from 'react'
import { useIntl } from 'react-intl'

import {
  TOKEN_KEY,
  formatEuros,
  saveSharedExpense,
  type Category,
  type SharedExpenseResult,
  type Wallet,
} from './api'
import { FieldError } from './FieldError'
import { projectBalance } from './balanceProjection'
import { ruleErrorMessage } from './ruleErrors'
import { centsToAmount, eurosToCents, splitEqually } from './sharedExpenses'
import { WalletBalancePreview } from './transactionFields'
import { NON_CONTACT_WALLET_TYPES } from './transactions'
import { fieldErrorProps, parseAmount, type FieldErrors } from './validation'

type SharedExpenseFormProps = {
  /** The Transaction form's Type picker, with Shared Expense active: this
   * form is one of its four choices, not a screen of its own. */
  typeSelector: ReactNode
  /** The Account's Wallets, Frozen ones included: the form offers only
   * the active ones (ADR-0002). */
  wallets: Wallet[]
  categories: Category[]
  /** The amount, date and Description are the Transaction form's own
   * draft: what was typed before picking Shared Expense stays, and comes
   * back when another type is picked. */
  amount: string
  onAmountChange: (amount: string) => void
  date: string
  onDateChange: (date: string) => void
  description: string
  onDescriptionChange: (description: string) => void
  /** The Wallet the Transaction form had picked: the paying Wallet starts
   * from it when it is one of the user's own. */
  defaultWalletId?: number
  onSaved: (result: SharedExpenseResult) => void
  onCancel: () => void
}

/** The Shared Expense form when the user paid, split equally (issue #153,
 * ADR-0040): the fourth choice of the Transaction form's Type picker. The
 * day, the euro amount, a Description, the Wallet the user paid with, the
 * Contact Wallets it was also for and whether the user is included, with
 * the Category of the user's own Share.
 *
 * Nothing new is stored: Save writes ordinary Transactions — an Expense
 * for the user's Share, a Transfer to each ticked Contact Wallet — which
 * are then corrected or deleted like any other.
 *
 * The Shares shown beside the people are the server's rule computed here:
 * floored to the cent, leftover cents one each in the order listed, the
 * user first. Field Errors appear on Save only (ADR-0029); a server
 * refusal is said in the banner from the catalog, by the rule's code. The
 * paying Wallet's projected Balance and its Cash warning are the
 * Transaction form's own. */
export function SharedExpenseForm({
  typeSelector,
  wallets,
  categories,
  amount,
  onAmountChange,
  date,
  onDateChange,
  description,
  onDescriptionChange,
  defaultWalletId,
  onSaved,
  onCancel,
}: SharedExpenseFormProps) {
  const intl = useIntl()
  const { formatMessage } = intl
  // Frozen Wallets are read-only (ADR-0002): neither side of the split
  // can be one.
  const ownWallets = wallets.filter(
    (wallet) => NON_CONTACT_WALLET_TYPES.includes(wallet.type) && !wallet.frozen,
  )
  const contactWallets = wallets.filter(
    (wallet) => wallet.type === 'contact' && !wallet.frozen,
  )
  const expenseCategories = categories.filter((category) => category.type === 'expense')

  const [walletId, setWalletId] = useState(() => {
    const start = ownWallets.find((wallet) => wallet.id === defaultWalletId) ?? ownWallets[0]
    return start === undefined ? '' : String(start.id)
  })
  const [includeMe, setIncludeMe] = useState(true)
  const [tickedIds, setTickedIds] = useState<Set<number>>(() => new Set())
  const [categoryId, setCategoryId] = useState('')
  const [errors, setErrors] = useState<FieldErrors>({})
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const parsed = parseAmount(amount)
  const cents = parsed === null ? null : eurosToCents(parsed)
  // The Contact Wallets it was for, in the order the form lists them
  // whatever the order they were ticked in: the leftover cents follow it.
  const ticked = contactWallets.filter((wallet) => tickedIds.has(wallet.id))
  const people = ticked.length + (includeMe ? 1 : 0)
  const shares =
    cents === null || people === 0 || cents < people ? null : splitEqually(cents, people)
  const myShare = includeMe ? shares?.[0] : undefined
  const shareOf = (walletId: number): number | undefined => {
    const index = ticked.findIndex((wallet) => wallet.id === walletId)
    return index === -1 ? undefined : shares?.[index + (includeMe ? 1 : 0)]
  }

  // The whole amount leaves the paying Wallet, whoever it was for: the
  // projection and the Cash warning are an Expense's of that amount.
  const payingWallet = ownWallets.find((wallet) => String(wallet.id) === walletId)
  const projection =
    payingWallet === undefined || parsed === null
      ? null
      : projectBalance({
          currentBalance: payingWallet.balance,
          type: 'expense',
          newAmount: parsed,
          editedAmount: null,
        })

  const toggle = (id: number) => {
    setTickedIds((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const validate = (): FieldErrors => {
    const found: FieldErrors = {}
    const trimmed = amount.trim()
    if (trimmed === '') {
      found.amount = formatMessage({ id: 'txForm.validation.amountEmpty' })
    } else if (cents === null) {
      found.amount = formatMessage({
        id: /^-?\d+([.,]\d+)?$/.test(trimmed)
          ? 'txForm.validation.amountNotPositive'
          : 'txForm.validation.amountInvalid',
      })
    } else if (ticked.length > 0 && cents < people) {
      found.amount = formatMessage({ id: 'sharedExpenseForm.validation.tooSmall' })
    }
    if (date.trim() === '') {
      found.date = formatMessage({ id: 'txForm.validation.dateEmpty' })
    }
    if (payingWallet === undefined) {
      found.wallet = formatMessage({ id: 'txForm.validation.walletRequired' })
    }
    if (ticked.length === 0) {
      found.people = formatMessage({ id: 'sharedExpenseForm.validation.contacts' })
    }
    return found
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const fieldErrors = validate()
    setErrors(fieldErrors)
    if (Object.keys(fieldErrors).length > 0 || cents === null || payingWallet === undefined) {
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      const token = localStorage.getItem(TOKEN_KEY) ?? ''
      onSaved(
        await saveSharedExpense(token, {
          date,
          amount: centsToAmount(cents),
          description: description.trim(),
          walletId: payingWallet.id,
          // The Category is of the user's own Share: with no Share of
          // theirs there is no Expense to carry it.
          categoryId: includeMe && categoryId !== '' ? Number(categoryId) : null,
          contactWalletIds: ticked.map((wallet) => wallet.id),
          includeMe,
        }),
      )
    } catch (err) {
      // A broken rule is said from the catalog, never in the server's
      // English (issue #152).
      setError(ruleErrorMessage(intl, err, formatMessage({ id: 'sharedExpenseForm.error.save' })))
    } finally {
      setSubmitting(false)
    }
  }

  const controlClass =
    'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none'
  const labelClass = 'block text-sm font-medium text-slate-700'
  const personClass = 'flex items-center gap-2 rounded-lg px-1 py-1 text-sm text-slate-900'
  const share = (value: number | undefined) =>
    value !== undefined && (
      <span className="shrink-0 text-slate-500">{formatEuros(centsToAmount(value))}</span>
    )

  return (
    <form
      onSubmit={handleSubmit}
      noValidate
      className="mt-3 space-y-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"
    >
      <h3 className="font-medium text-slate-900">
        {formatMessage({ id: 'txForm.title.new' })}
      </h3>

      {typeSelector}

      <div className="grid grid-cols-2 gap-3">
        <div>
          <label htmlFor="shared-amount" className={labelClass}>
            {formatMessage({ id: 'txForm.amount' })}
          </label>
          <input
            id="shared-amount"
            type="text"
            inputMode="decimal"
            value={amount}
            onChange={(event) => onAmountChange(event.target.value)}
            placeholder={formatMessage({ id: 'txForm.amountPlaceholder' })}
            {...fieldErrorProps('amount', errors)}
            className={controlClass}
          />
          <FieldError field="amount" errors={errors} />
        </div>
        <div>
          <label htmlFor="shared-date" className={labelClass}>
            {formatMessage({ id: 'txForm.date' })}
          </label>
          <input
            id="shared-date"
            type="date"
            value={date}
            onChange={(event) => onDateChange(event.target.value)}
            {...fieldErrorProps('date', errors)}
            className={controlClass}
          />
          <FieldError field="date" errors={errors} />
        </div>
      </div>

      <div>
        <label htmlFor="shared-description" className={labelClass}>
          {formatMessage({ id: 'txForm.description' })}
        </label>
        <input
          id="shared-description"
          type="text"
          maxLength={500}
          value={description}
          onChange={(event) => onDescriptionChange(event.target.value)}
          placeholder={formatMessage({ id: 'txForm.descriptionPlaceholder' })}
          className={controlClass}
        />
      </div>

      <div>
        <label htmlFor="shared-wallet" className={labelClass}>
          {formatMessage({ id: 'sharedExpenseForm.wallet' })}
        </label>
        <select
          id="shared-wallet"
          value={walletId}
          onChange={(event) => setWalletId(event.target.value)}
          {...fieldErrorProps('wallet', errors)}
          className={controlClass}
        >
          {payingWallet === undefined && (
            <option value="">{formatMessage({ id: 'sharedExpenseForm.wallet.choose' })}</option>
          )}
          {ownWallets.map((wallet) => (
            <option key={wallet.id} value={wallet.id}>
              {`${wallet.name} (${formatEuros(wallet.balance)})`}
            </option>
          ))}
        </select>
        <FieldError field="wallet" errors={errors} />
      </div>

      {payingWallet !== undefined && projection !== null && (
        <WalletBalancePreview
          wallet={payingWallet}
          before={projection.before}
          after={projection.after}
          willWarn={payingWallet.type === 'cash' && projection.after < 0}
        />
      )}

      <fieldset {...fieldErrorProps('people', errors)}>
        <legend className={labelClass}>{formatMessage({ id: 'sharedExpenseForm.people' })}</legend>
        <p className="mt-1 text-xs text-slate-500">
          {formatMessage({ id: 'sharedExpenseForm.people.hint' })}
        </p>
        <ul className="mt-2 space-y-1">
          <li>
            <label className={personClass}>
              <input
                type="checkbox"
                checked={includeMe}
                onChange={() => setIncludeMe((current) => !current)}
              />
              <span className="min-w-0 flex-1 truncate">
                {formatMessage({ id: 'sharedExpenseForm.me' })}
              </span>
              {share(myShare)}
            </label>
          </li>
          {contactWallets.map((wallet) => (
            <li key={wallet.id}>
              <label className={personClass}>
                <input
                  type="checkbox"
                  checked={tickedIds.has(wallet.id)}
                  onChange={() => toggle(wallet.id)}
                />
                <span className="min-w-0 flex-1 truncate">{wallet.name}</span>
                {share(shareOf(wallet.id))}
              </label>
            </li>
          ))}
        </ul>
        {contactWallets.length === 0 && (
          <p className="mt-1 text-xs text-slate-500">
            {formatMessage({ id: 'sharedExpenseForm.noContacts' })}
          </p>
        )}
        <FieldError field="people" errors={errors} />
      </fieldset>

      {includeMe && (
        <div>
          <label htmlFor="shared-category" className={labelClass}>
            {formatMessage({ id: 'sharedExpenseForm.category' })}
          </label>
          <select
            id="shared-category"
            value={categoryId}
            onChange={(event) => setCategoryId(event.target.value)}
            className={controlClass}
          >
            <option value="">{formatMessage({ id: 'transactions.filter.uncategorized' })}</option>
            {expenseCategories.map((category) => (
              <option key={category.id} value={category.id}>
                {category.icon !== null ? `${category.icon} ${category.name}` : category.name}
              </option>
            ))}
          </select>
        </div>
      )}

      <p className="text-xs text-slate-500">
        {formatMessage({
          id: includeMe ? 'sharedExpenseForm.hint' : 'sharedExpenseForm.hint.withoutMe',
        })}
      </p>

      {error !== null && <p className="text-sm text-red-600">{error}</p>}

      <div className="flex gap-3">
        <button
          type="submit"
          disabled={submitting}
          className="flex-1 rounded-lg bg-indigo-600 px-4 py-2 font-medium text-white disabled:opacity-60"
        >
          {formatMessage({ id: submitting ? 'txForm.saving' : 'txForm.save' })}
        </button>
        <button
          type="button"
          onClick={onCancel}
          disabled={submitting}
          className="rounded-lg border border-slate-300 px-4 py-2 font-medium text-slate-600"
        >
          {formatMessage({ id: 'txForm.cancel' })}
        </button>
      </div>
    </form>
  )
}
