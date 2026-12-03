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

/** The form for a Shared Expense (issues #141, #142, ADR-0039), hosted in
 * SharedExpenseModal: the day, the euro amount, a Description, the Member
 * who paid — any Member, the author by default — and the Members it was
 * for, the payer in or out: split equally among the ones ticked, or each
 * Share typed by hand.
 *
 * When the author paid, the form also asks for their own side — the
 * Wallet the money left and the Category of their own Share — and on Save
 * their Transactions exist at once (an Expense for the own Share, a
 * Transfer to each other Member's Contact Wallet); everyone else it was
 * for receives a Draft Transaction. Entered on behalf of another Member,
 * there is no own side to ask for: no Transaction is created on Save and
 * everyone it concerns, the author included, receives Drafts.
 *
 * The equal Shares shown beside the Members are the server's rule
 * computed here: floored to the cent, leftover cents one each in Member
 * order. Typed Shares must add up to the amount exactly. Field Errors
 * appear on Save only (ADR-0029); a server refusal keeps the form-level
 * banner, with the server's message. */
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
  const [payerId, setPayerId] = useState(
    String(initialValues?.payerMemberId ?? me?.id ?? group.members[0]?.id ?? ''),
  )
  // Typed Shares, as text by Member id: an empty one is a Member it was
  // not for.
  const [typed, setTyped] = useState(initialValues?.shares !== undefined)
  const [typedShares, setTypedShares] = useState<Record<number, string>>(() =>
    Object.fromEntries(
      (initialValues?.shares ?? []).map((share) => [share.memberId, share.amount]),
    ),
  )
  const [errors, setErrors] = useState<FieldErrors>({})
  const [error, setError] = useState<string | null>(initialError)
  const [submitting, setSubmitting] = useState(false)

  const payer = group.members.find((member) => String(member.id) === payerId)
  const iPaid = me !== undefined && payer?.id === me.id
  const toCents = (text: string): number | null => {
    const parsed = parseAmount(text)
    return parsed === null ? null : Math.round(parsed * 100)
  }
  const cents = toCents(amount)
  // The Members it was for, in the Group's Member order whatever the order
  // they were ticked or typed in: the leftover cents follow it.
  const chosen = group.members.filter((member) =>
    typed ? (typedShares[member.id] ?? '').trim() !== '' : memberIds.has(member.id),
  )
  const typedCents = chosen.map((member) => toCents(typedShares[member.id] ?? ''))
  const typedInvalid = typed && typedCents.some((share) => share === null)
  const typedSum = typedCents.reduce<number>((sum, share) => sum + (share ?? 0), 0)
  const shares =
    typed || cents === null || chosen.length === 0
      ? null
      : splitEqually(
          cents,
          chosen.map((member) => member.id),
        )
  const mine = me !== undefined && chosen.some((member) => member.id === me.id)

  const memberLabel = (member: Group['members'][number]) =>
    member.is_me
      ? formatMessage({ id: 'sharedExpenseForm.me' }, { name: member.name })
      : member.name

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
    // My own Transfers need the Contact Wallet of everyone I paid for; on
    // someone's behalf nothing of mine is written, so nothing is needed.
    const unresolved = iPaid
      ? chosen.find((member) => !member.is_me && member.wallet_id === null)
      : undefined
    if (chosen.length === 0) {
      found.members = formatMessage({
        id: typed
          ? 'sharedExpenseForm.validation.sharesEmpty'
          : 'sharedExpenseForm.validation.members',
      })
    } else if (typedInvalid) {
      found.members = formatMessage({ id: 'sharedExpenseForm.validation.shareInvalid' })
    } else if (typed && cents !== null && typedSum !== cents) {
      found.members = formatMessage(
        { id: 'sharedExpenseForm.validation.sharesSum' },
        {
          sum: formatEuros(centsToAmount(typedSum)),
          amount: formatEuros(centsToAmount(cents)),
        },
      )
    } else if (unresolved !== undefined) {
      found.members = formatMessage(
        { id: 'sharedExpenseForm.validation.unresolved' },
        { name: unresolved.name },
      )
    } else if (!typed && cents !== null && cents < chosen.length) {
      found.members = formatMessage({ id: 'sharedExpenseForm.validation.tooSmall' })
    }
    if (iPaid && walletId === '') {
      found.wallet = formatMessage({ id: 'txForm.validation.walletRequired' })
    }
    return found
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const fieldErrors = validate()
    setErrors(fieldErrors)
    if (Object.keys(fieldErrors).length > 0 || cents === null || payer === undefined) return
    setSubmitting(true)
    setError(null)
    const input: SharedExpenseInput = {
      date,
      amount: centsToAmount(cents),
      description: description.trim(),
      payerMemberId: payer.id,
      memberIds: chosen.map((member) => member.id),
      ...(typed
        ? {
            shares: chosen.map((member, index) => ({
              memberId: member.id,
              amount: centsToAmount(typedCents[index] ?? 0),
            })),
          }
        : {}),
      // The author's own side exists only when the author paid.
      walletId: iPaid ? Number(walletId) : null,
      // The Category is of the author's own Share: with no Share of
      // theirs there is no Expense to carry it.
      categoryId: iPaid && mine && categoryId !== '' ? Number(categoryId) : null,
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

      <div>
        <label htmlFor="shared-payer" className={labelClass}>
          {formatMessage({ id: 'sharedExpenseForm.payer' })}
        </label>
        <select
          id="shared-payer"
          value={payerId}
          onChange={(event) => setPayerId(event.target.value)}
          className={controlClass}
        >
          {group.members.map((member) => (
            <option key={member.id} value={member.id}>
              {memberLabel(member)}
            </option>
          ))}
        </select>
      </div>

      <fieldset>
        <legend className={labelClass}>{formatMessage({ id: 'sharedExpenseForm.split' })}</legend>
        <div className="mt-1 flex gap-4 text-sm text-slate-900">
          {([false, true] as const).map((byAmount) => (
            <label key={String(byAmount)} className="flex items-center gap-2">
              <input
                type="radio"
                name="shared-split"
                checked={typed === byAmount}
                onChange={() => setTyped(byAmount)}
              />
              {formatMessage({
                id: byAmount ? 'sharedExpenseForm.split.typed' : 'sharedExpenseForm.split.equal',
              })}
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset {...fieldErrorProps('members', errors)}>
        <legend className={labelClass}>
          {formatMessage({ id: 'sharedExpenseForm.members' })}
        </legend>
        <p className="mt-1 text-xs text-slate-500">
          {formatMessage({
            id: typed ? 'sharedExpenseForm.members.hint.typed' : 'sharedExpenseForm.members.hint',
          })}
        </p>
        <ul className="mt-2 space-y-1">
          {group.members.map((member) => {
            if (typed) {
              return (
                <li key={member.id} className="flex items-center gap-2 px-1 py-1 text-sm">
                  <span className="min-w-0 flex-1 truncate text-slate-900">
                    {memberLabel(member)}
                  </span>
                  <input
                    type="text"
                    inputMode="decimal"
                    aria-label={formatMessage(
                      { id: 'sharedExpenseForm.share' },
                      { name: member.name },
                    )}
                    value={typedShares[member.id] ?? ''}
                    onChange={(event) =>
                      setTypedShares((current) => ({
                        ...current,
                        [member.id]: event.target.value,
                      }))
                    }
                    placeholder={formatMessage({ id: 'txForm.amountPlaceholder' })}
                    className="w-28 rounded-lg border border-slate-300 bg-white px-2 py-1 text-right text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none"
                  />
                </li>
              )
            }
            const share = shares?.get(member.id)
            return (
              <li key={member.id}>
                <label className="flex items-center gap-2 rounded-lg px-1 py-1 text-sm text-slate-900">
                  <input
                    type="checkbox"
                    checked={memberIds.has(member.id)}
                    onChange={() => toggleMember(member.id)}
                  />
                  <span className="min-w-0 flex-1 truncate">{memberLabel(member)}</span>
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
        {typed && cents !== null && !typedInvalid && (
          <p className="mt-1 text-xs text-slate-500">
            {formatMessage(
              { id: 'sharedExpenseForm.shares.left' },
              { amount: formatEuros(centsToAmount(cents - typedSum)) },
            )}
          </p>
        )}
        <FieldError field="members" errors={errors} />
      </fieldset>

      {iPaid && (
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
      )}

      {iPaid && mine && (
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
        {iPaid
          ? formatMessage({ id: 'sharedExpenseForm.hint' })
          : formatMessage({ id: 'sharedExpenseForm.hint.onBehalf' }, { name: payer?.name ?? '' })}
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
