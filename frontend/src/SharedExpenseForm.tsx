import { useState, type FormEvent } from 'react'
import { useIntl } from 'react-intl'

import {
  ApiError,
  TOKEN_KEY,
  createSharedExpense,
  formatEuros,
  type Category,
  type Group,
  type SharedExpenseInput,
  type Wallet,
} from './api'
import { FieldError } from './FieldError'
import { centsToAmount, splitEqually } from './sharedExpenses'
import { NON_CONTACT_WALLET_TYPES, todayInRome } from './transactions'
import { fieldErrorProps, parseAmount, type FieldErrors } from './validation'

/** What the form may start from: any subset of what it sends, so a Draft
 * Shared Expense can open it pre-filled (the same mechanism as the
 * Transaction form's, ADR-0036). */
export type SharedExpenseInitialValues = Partial<SharedExpenseInput>

type SharedExpenseFormProps = {
  group: Group
  /** The Account's active Wallets: the paying Wallet is one of its own. */
  wallets: Wallet[]
  categories: Category[]
  initialValues?: SharedExpenseInitialValues | null
  /** A caller-supplied save, in place of the create endpoint. */
  save?: (input: SharedExpenseInput) => Promise<Group>
  /** A message the banner shows from the start. */
  initialError?: string | null
  onSaved: (group: Group) => void
  onCancel: () => void
}

/** The form for a Shared Expense its author paid (issue #141, ADR-0039),
 * hosted in SharedExpenseModal: the day, the euro amount, a Description,
 * the Members it was for — split equally, the author in or out — and the
 * author's own side: the Wallet the money left and the Category of their
 * own Share. On Save the author's Transactions exist at once (an Expense
 * for the own Share, a Transfer to each other Member's Contact Wallet);
 * everyone else it was for receives a Draft Transaction.
 *
 * The Shares shown beside the Members are the server's rule computed
 * here: floored to the cent, leftover cents one each in Member order.
 * Field Errors appear on Save only (ADR-0029); a server refusal keeps the
 * form-level banner, with the server's message. */
export function SharedExpenseForm({
  group,
  wallets,
  categories,
  initialValues = null,
  save,
  initialError = null,
  onSaved,
  onCancel,
}: SharedExpenseFormProps) {
  const { formatMessage } = useIntl()
  const me = group.members.find((member) => member.is_me)
  const ownWallets = wallets.filter(
    (wallet) => NON_CONTACT_WALLET_TYPES.includes(wallet.type) && !wallet.frozen,
  )
  const expenseCategories = categories.filter((category) => category.type === 'expense')

  const [date, setDate] = useState(initialValues?.date ?? todayInRome())
  const [amount, setAmount] = useState(initialValues?.amount ?? '')
  const [description, setDescription] = useState(initialValues?.description ?? '')
  const [memberIds, setMemberIds] = useState<Set<number>>(
    () => new Set(initialValues?.memberIds ?? group.members.map((member) => member.id)),
  )
  const [walletId, setWalletId] = useState(
    initialValues?.walletId != null
      ? String(initialValues.walletId)
      : ownWallets.length === 1
        ? String(ownWallets[0].id)
        : '',
  )
  const [categoryId, setCategoryId] = useState(
    initialValues?.categoryId != null ? String(initialValues.categoryId) : '',
  )
  const [errors, setErrors] = useState<FieldErrors>({})
  const [error, setError] = useState<string | null>(initialError)
  const [submitting, setSubmitting] = useState(false)

  // The Members it was for, in the Group's Member order whatever the order
  // they were ticked in: the leftover cents follow it.
  const chosen = group.members.filter((member) => memberIds.has(member.id))
  const parsedAmount = parseAmount(amount)
  const cents = parsedAmount === null ? null : Math.round(parsedAmount * 100)
  const shares =
    cents === null || chosen.length === 0
      ? null
      : splitEqually(
          cents,
          chosen.map((member) => member.id),
        )
  const mine = me !== undefined && memberIds.has(me.id)

  const toggleMember = (memberId: number) => {
    setMemberIds((current) => {
      const next = new Set(current)
      if (next.has(memberId)) next.delete(memberId)
      else next.add(memberId)
      return next
    })
  }

  const validate = (): FieldErrors => {
    const found: FieldErrors = {}
    if (amount.trim() === '') {
      found.amount = formatMessage({ id: 'txForm.validation.amountEmpty' })
    } else if (cents === null) {
      found.amount = formatMessage({
        id: /^-?\d+([.,]\d+)?$/.test(amount.trim())
          ? 'txForm.validation.amountNotPositive'
          : 'txForm.validation.amountInvalid',
      })
    }
    if (date.trim() === '') {
      found.date = formatMessage({ id: 'txForm.validation.dateEmpty' })
    }
    if (description.trim() === '') {
      found.description = formatMessage({ id: 'sharedExpenseForm.validation.description' })
    }
    const unresolved = chosen.find((member) => !member.is_me && member.wallet_id === null)
    if (chosen.length === 0) {
      found.members = formatMessage({ id: 'sharedExpenseForm.validation.members' })
    } else if (unresolved !== undefined) {
      found.members = formatMessage(
        { id: 'sharedExpenseForm.validation.unresolved' },
        { name: unresolved.name },
      )
    } else if (cents !== null && cents < chosen.length) {
      found.members = formatMessage({ id: 'sharedExpenseForm.validation.tooSmall' })
    }
    if (walletId === '') {
      found.wallet = formatMessage({ id: 'txForm.validation.walletRequired' })
    }
    return found
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const fieldErrors = validate()
    setErrors(fieldErrors)
    if (Object.keys(fieldErrors).length > 0 || cents === null || me === undefined) return
    setSubmitting(true)
    setError(null)
    const input: SharedExpenseInput = {
      date,
      amount: centsToAmount(cents),
      description: description.trim(),
      payerMemberId: me.id,
      memberIds: chosen.map((member) => member.id),
      walletId: Number(walletId),
      // The Category is of the author's own Share: with no Share of
      // theirs there is no Expense to carry it.
      categoryId: mine && categoryId !== '' ? Number(categoryId) : null,
    }
    try {
      const token = localStorage.getItem(TOKEN_KEY) ?? ''
      onSaved(
        save !== undefined
          ? await save(input)
          : await createSharedExpense(token, group.id, input),
      )
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 422
          ? err.message
          : formatMessage({ id: 'sharedExpenseForm.error.save' }),
      )
    } finally {
      setSubmitting(false)
    }
  }

  const controlClass =
    'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none'
  const labelClass = 'block text-sm font-medium text-slate-700'

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-4">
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
            onChange={(event) => setAmount(event.target.value)}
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
            onChange={(event) => setDate(event.target.value)}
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
          onChange={(event) => setDescription(event.target.value)}
          {...fieldErrorProps('description', errors)}
          className={controlClass}
        />
        <FieldError field="description" errors={errors} />
      </div>

      <fieldset {...fieldErrorProps('members', errors)}>
        <legend className={labelClass}>
          {formatMessage({ id: 'sharedExpenseForm.members' })}
        </legend>
        <p className="mt-1 text-xs text-slate-500">
          {formatMessage({ id: 'sharedExpenseForm.members.hint' })}
        </p>
        <ul className="mt-2 space-y-1">
          {group.members.map((member) => {
            const share = shares?.get(member.id)
            return (
              <li key={member.id}>
                <label className="flex items-center gap-2 rounded-lg px-1 py-1 text-sm text-slate-900">
                  <input
                    type="checkbox"
                    checked={memberIds.has(member.id)}
                    onChange={() => toggleMember(member.id)}
                  />
                  <span className="min-w-0 flex-1 truncate">
                    {member.is_me
                      ? formatMessage({ id: 'sharedExpenseForm.me' }, { name: member.name })
                      : member.name}
                  </span>
                  {share !== undefined && (
                    <span className="shrink-0 text-slate-500">
                      {formatEuros(centsToAmount(share))}
                    </span>
                  )}
                </label>
              </li>
            )
          })}
        </ul>
        <FieldError field="members" errors={errors} />
      </fieldset>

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
          <option value="">{formatMessage({ id: 'sharedExpenseForm.wallet.choose' })}</option>
          {ownWallets.map((wallet) => (
            <option key={wallet.id} value={wallet.id}>
              {wallet.name}
            </option>
          ))}
        </select>
        <FieldError field="wallet" errors={errors} />
      </div>

      {mine && (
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
                {category.name}
              </option>
            ))}
          </select>
        </div>
      )}

      <p className="text-xs text-slate-500">
        {formatMessage({ id: 'sharedExpenseForm.hint' })}
      </p>

      {error !== null && <p className="text-sm text-red-600">{error}</p>}

      <div className="flex gap-3">
        <button
          type="submit"
          disabled={submitting}
          className="flex-1 rounded-lg bg-indigo-600 px-4 py-2 font-medium text-white disabled:opacity-60"
        >
          {formatMessage({
            id: submitting ? 'sharedExpenseForm.saving' : 'sharedExpenseForm.save',
          })}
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
