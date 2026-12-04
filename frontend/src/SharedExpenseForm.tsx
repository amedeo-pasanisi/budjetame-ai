import { useState, type FormEvent, type ReactNode } from 'react'
import { useIntl } from 'react-intl'

import {
  TOKEN_KEY,
  formatEuros,
  saveSharedExpense,
  type Category,
  type SharedExpenseInput,
  type SharedExpenseResult,
  type Wallet,
} from './api'
import { FieldError } from './FieldError'
import { projectBalance } from './balanceProjection'
import { ruleErrorMessage } from './ruleErrors'
import {
  centsToAmount,
  eurosToCents,
  splitEqually,
  suggestedContacts,
  type SharedExpenseStart,
} from './sharedExpenses'
import { WalletBalancePreview } from './transactionFields'
import { NON_CONTACT_WALLET_TYPES } from './transactions'
import { fieldErrorProps, parseAmount, type FieldErrors } from './validation'

type SharedExpenseFormProps = {
  /** The Transaction form's Type picker, with Expense active and its
   * "Split with others" switch on: this form is an Expense split, not a
   * screen of its own. */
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
  /** The Contact Wallets the user shared with lately, the latest first:
   * suggested before anything is typed in the "For" search. */
  recentContactIds?: number[]
  /** Where the form starts instead of empty (issue #161): a Shared Expense
   * the Assistant wrote, opened after its one-tap Approve was refused. The
   * amount, date and Description come through their own props. */
  start?: SharedExpenseStart
  /** The banner's message from the start: the rule that refused it. */
  initialError?: string | null
  /** In place of the form's own Save (issue #161): Approve of the bundle
   * with the form's payload. */
  save?: (input: SharedExpenseInput) => Promise<SharedExpenseResult>
  onSaved: (result: SharedExpenseResult) => void
  onCancel: () => void
}

/** The user, wherever the form names a person: the "Paid by" value when
 * the user paid, and the key of the user's own typed Share beside the
 * Contact Wallet ids (`SharedExpenseStart.typedShares` uses it too). */
const ME = 'me'

/** Text as integer cents, or null when it is no amount above zero. */
function parseCents(text: string): number | null {
  const parsed = parseAmount(text)
  return parsed === null ? null : eurosToCents(parsed)
}

/** The Shared Expense form (issues #153, #154, ADR-0040): an Expense of
 * the Transaction form with "Split with others" on. The day, a Description
 * and who paid.
 *
 * When the user paid: the euro amount, the  * Wallet the user paid with, the
 * people it was for — the user, ticked or not, and the Contact Wallets
 * added one by one from the suggestions or the search, so that among many
 * the ones in are always in sight — split equally, or each Share typed by hand ("By amount", where an empty
 * Share is someone it was not for) — and the Category of the user's own
 * Share. Save writes an Expense for the user's Share and a Transfer to
 * each Contact Wallet for theirs.
 *
 * When a Contact Wallet paid: only the user's own Share and its Category,
 * because what other people owe the one who paid is not the user's to
 * record (CONTEXT.md). Save writes one Expense of it on that Contact
 * Wallet. Everything typed for the other case stays, hidden, and comes
 * back when "Paid by" is the user again.
 *
 * Nothing new is stored: what Save writes is then corrected or deleted
 * like any other Transaction.
 *
 * The equal Shares shown beside the people are the server's rule computed
 * here: floored to the cent, leftover cents one each in the order listed,
 * the user first. Typed Shares must sum exactly to the amount. Field
 * Errors appear on Save only (ADR-0029); a server refusal is said in the
 * banner from the catalog, by the rule's code. The paying Wallet's
 * projected Balance and its Cash warning are the Transaction form's own. */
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
  recentContactIds = [],
  start,
  initialError = null,
  save,
  onSaved,
  onCancel,
}: SharedExpenseFormProps) {
  const intl = useIntl()
  const { formatMessage } = intl
  // Frozen Wallets are read-only (ADR-0002): no side of it can be one.
  const ownWallets = wallets.filter(
    (wallet) => NON_CONTACT_WALLET_TYPES.includes(wallet.type) && !wallet.frozen,
  )
  const contactWallets = wallets.filter(
    (wallet) => wallet.type === 'contact' && !wallet.frozen,
  )
  const expenseCategories = categories.filter((category) => category.type === 'expense')

  const [payerId, setPayerId] = useState(
    start?.paidByWalletId != null ? String(start.paidByWalletId) : ME,
  )
  const [walletId, setWalletId] = useState(() => {
    const first =
      ownWallets.find((wallet) => wallet.id === (start?.walletId ?? defaultWalletId)) ??
      ownWallets[0]
    return first === undefined ? '' : String(first.id)
  })
  const [includeMe, setIncludeMe] = useState(start?.includeMe ?? true)
  const [tickedIds, setTickedIds] = useState<Set<number>>(
    () => new Set(start?.contactWalletIds ?? []),
  )
  // "By amount": the Shares as typed, by person (ME or a Wallet id).
  const [typed, setTyped] = useState((start?.typedShares ?? null) !== null)
  const [typedShares, setTypedShares] = useState<Record<string, string>>(
    start?.typedShares ?? {},
  )
  // When a Contact Wallet paid: the user's own Share, apart from the
  // amount so that switching back finds the amount as it was typed.
  const [myShareText, setMyShareText] = useState(start?.myShare ?? '')
  const [categoryId, setCategoryId] = useState(
    start?.categoryId != null ? String(start.categoryId) : '',
  )
  const [errors, setErrors] = useState<FieldErrors>({})
  const [error, setError] = useState<string | null>(initialError)
  const [submitting, setSubmitting] = useState(false)

  const payer = contactWallets.find((wallet) => String(wallet.id) === payerId)
  const iPaid = payer === undefined

  const cents = parseCents(amount)
  const typedOf = (key: string) => (typedShares[key] ?? '').trim()
  // The Contact Wallets added, and those it was for: the ones added,
  // less — by amount — whoever has no Share typed. Both in the order of
  // the Wallets whatever the order they were added in: the leftover cents
  // and the typed Shares follow it.
  const chosen = contactWallets.filter((wallet) => tickedIds.has(wallet.id))
  const forContacts = typed
    ? chosen.filter((wallet) => typedOf(String(wallet.id)) !== '')
    : chosen
  const forMe = typed ? typedOf(ME) !== '' : includeMe
  const people = forContacts.length + (forMe ? 1 : 0)

  // Equal split.
  const shares =
    typed || cents === null || people === 0 || cents < people
      ? null
      : splitEqually(cents, people)
  const myShare = forMe ? shares?.[0] : undefined
  const shareOf = (id: number): number | undefined => {
    const index = forContacts.findIndex((wallet) => wallet.id === id)
    return index === -1 ? undefined : shares?.[index + (forMe ? 1 : 0)]
  }

  // Typed Shares, the user's first when there is one.
  const typedKeys = [
    ...(forMe ? [ME] : []),
    ...forContacts.map((wallet) => String(wallet.id)),
  ]
  const typedCents = typedKeys.map((key) => parseCents(typedOf(key)))
  const typedInvalid = typedCents.some((share) => share === null)
  const typedSum = typedCents.reduce<number>((sum, share) => sum + (share ?? 0), 0)

  // The whole amount leaves the paying Wallet, whoever it was for: the
  // projection and the Cash warning are an Expense's of that amount.
  const payingWallet = ownWallets.find((wallet) => String(wallet.id) === walletId)
  const projection =
    !iPaid || payingWallet === undefined || cents === null
      ? null
      : projectBalance({
          currentBalance: payingWallet.balance,
          type: 'expense',
          newAmount: cents / 100,
          editedAmount: null,
        })

  const addPerson = (id: number) => setTickedIds((current) => new Set(current).add(id))
  const removePerson = (id: number) =>
    setTickedIds((current) => {
      const next = new Set(current)
      next.delete(id)
      return next
    })

  const amountError = (text: string): string | undefined => {
    const trimmed = text.trim()
    if (trimmed === '') return formatMessage({ id: 'txForm.validation.amountEmpty' })
    if (parseCents(trimmed) === null) {
      return formatMessage({
        id: /^-?\d+([.,]\d+)?$/.test(trimmed)
          ? 'txForm.validation.amountNotPositive'
          : 'txForm.validation.amountInvalid',
      })
    }
    return undefined
  }

  const peopleError = (): string | undefined => {
    if (forContacts.length === 0) {
      return formatMessage({
        id: typed
          ? 'sharedExpenseForm.validation.sharesEmpty'
          : 'sharedExpenseForm.validation.contacts',
      })
    }
    if (typed && typedInvalid) {
      return formatMessage({ id: 'sharedExpenseForm.validation.shareInvalid' })
    }
    if (typed && cents !== null && typedSum !== cents) {
      return formatMessage(
        { id: 'sharedExpenseForm.validation.sharesSum' },
        {
          sum: formatEuros(centsToAmount(typedSum)),
          amount: formatEuros(centsToAmount(cents)),
        },
      )
    }
    return undefined
  }

  const validate = (): FieldErrors => {
    const found: FieldErrors = {}
    if (date.trim() === '') {
      found.date = formatMessage({ id: 'txForm.validation.dateEmpty' })
    }
    if (!iPaid) {
      const mine = amountError(myShareText)
      if (mine !== undefined) found.amount = mine
      return found
    }
    const total = amountError(amount)
    if (total !== undefined) {
      found.amount = total
    } else if (!typed && forContacts.length > 0 && cents !== null && cents < people) {
      found.amount = formatMessage({ id: 'sharedExpenseForm.validation.tooSmall' })
    }
    if (payingWallet === undefined) {
      found.wallet = formatMessage({ id: 'txForm.validation.walletRequired' })
    }
    const who = peopleError()
    if (who !== undefined) found.people = who
    return found
  }

  /** What Save sends, once the form is valid. */
  const input = (): SharedExpenseInput | null => {
    const common = { date, description: description.trim() }
    // The Category is of the user's own Share: with no Share of theirs
    // there is no Expense to carry it.
    const category = categoryId !== '' ? Number(categoryId) : null
    if (payer !== undefined) {
      const mine = parseCents(myShareText)
      if (mine === null) return null
      return {
        ...common,
        amount: centsToAmount(mine),
        walletId: null,
        categoryId: category,
        contactWalletIds: [],
        includeMe: true,
        paidByWalletId: payer.id,
      }
    }
    if (cents === null || payingWallet === undefined) return null
    return {
      ...common,
      amount: centsToAmount(cents),
      walletId: payingWallet.id,
      categoryId: forMe ? category : null,
      contactWalletIds: forContacts.map((wallet) => wallet.id),
      includeMe: forMe,
      ...(typed
        ? {
            myShare: forMe ? centsToAmount(typedCents[0] ?? 0) : null,
            contactShares: typedCents
              .slice(forMe ? 1 : 0)
              .map((share) => centsToAmount(share ?? 0)),
          }
        : {}),
    }
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const fieldErrors = validate()
    setErrors(fieldErrors)
    const payload = input()
    if (Object.keys(fieldErrors).length > 0 || payload === null) return
    setSubmitting(true)
    setError(null)
    try {
      const token = localStorage.getItem(TOKEN_KEY) ?? ''
      onSaved(await (save ?? ((input) => saveSharedExpense(token, input)))(payload))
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
  const shareClass =
    'w-28 rounded-lg border border-slate-300 bg-white px-2 py-1 text-right text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none'
  const share = (value: number | undefined) =>
    value !== undefined && (
      <span className="shrink-0 text-slate-500">{formatEuros(centsToAmount(value))}</span>
    )
  const typedShare = (key: string, label: string) => (
    <input
      type="text"
      inputMode="decimal"
      aria-label={label}
      value={typedShares[key] ?? ''}
      onChange={(event) =>
        setTypedShares((current) => ({ ...current, [key]: event.target.value }))
      }
      placeholder={formatMessage({ id: 'txForm.amountPlaceholder' })}
      className={shareClass}
    />
  )
  const meLabel = formatMessage({ id: 'sharedExpenseForm.me' })
  const removeButton = (wallet: Wallet) => (
    <button
      type="button"
      onClick={() => removePerson(wallet.id)}
      aria-label={formatMessage({ id: 'sharedExpenseForm.remove' }, { name: wallet.name })}
      className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-base text-slate-500 hover:bg-slate-200"
    >
      ×
    </button>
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
        {iPaid ? (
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
        ) : (
          <div>
            <label htmlFor="shared-my-share" className={labelClass}>
              {formatMessage({ id: 'sharedExpenseForm.myShare' })}
            </label>
            <input
              id="shared-my-share"
              type="text"
              inputMode="decimal"
              value={myShareText}
              onChange={(event) => setMyShareText(event.target.value)}
              placeholder={formatMessage({ id: 'txForm.amountPlaceholder' })}
              {...fieldErrorProps('amount', errors)}
              className={controlClass}
            />
            <FieldError field="amount" errors={errors} />
          </div>
        )}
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
        <label htmlFor="shared-payer" className={labelClass}>
          {formatMessage({ id: 'sharedExpenseForm.payer' })}
        </label>
        <select
          id="shared-payer"
          value={payerId}
          onChange={(event) => setPayerId(event.target.value)}
          className={controlClass}
        >
          <option value={ME}>{meLabel}</option>
          {contactWallets.map((wallet) => (
            <option key={wallet.id} value={wallet.id}>
              {wallet.name}
            </option>
          ))}
        </select>
      </div>

      {iPaid && (
        <>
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
                <option value="">
                  {formatMessage({ id: 'sharedExpenseForm.wallet.choose' })}
                </option>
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

          <fieldset>
            <legend className={labelClass}>
              {formatMessage({ id: 'sharedExpenseForm.split' })}
            </legend>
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
                    id: byAmount
                      ? 'sharedExpenseForm.split.typed'
                      : 'sharedExpenseForm.split.equal',
                  })}
                </label>
              ))}
            </div>
          </fieldset>

          <fieldset {...fieldErrorProps('people', errors)}>
            <legend className={labelClass}>
              {formatMessage({ id: 'sharedExpenseForm.people' })}
            </legend>
            <p className="mt-1 text-xs text-slate-500">
              {formatMessage({
                id: typed ? 'sharedExpenseForm.people.hint.typed' : 'sharedExpenseForm.people.hint',
              })}
            </p>
            {typed ? (
              <ul className="mt-2 space-y-1">
                <li className={personClass}>
                  <span className="min-w-0 flex-1 truncate">{meLabel}</span>
                  {typedShare(ME, formatMessage({ id: 'sharedExpenseForm.share.me' }))}
                  <span className="w-7 shrink-0" />
                </li>
                {chosen.map((wallet) => (
                  <li key={wallet.id} className={personClass}>
                    <span className="min-w-0 flex-1 truncate">{wallet.name}</span>
                    {typedShare(
                      String(wallet.id),
                      formatMessage({ id: 'sharedExpenseForm.share' }, { name: wallet.name }),
                    )}
                    {removeButton(wallet)}
                  </li>
                ))}
              </ul>
            ) : (
              <>
                <label className={`mt-2 ${personClass}`}>
                  <input
                    type="checkbox"
                    checked={includeMe}
                    onChange={() => setIncludeMe((current) => !current)}
                  />
                  <span className="min-w-0 flex-1 truncate">{meLabel}</span>
                  {share(myShare)}
                </label>
                {chosen.length > 0 && (
                  <ul className="mt-2 flex flex-wrap gap-2">
                    {chosen.map((wallet) => (
                      <li
                        key={wallet.id}
                        className="flex max-w-full items-center gap-1.5 rounded-full bg-indigo-50 py-1 pr-1 pl-3 text-sm text-indigo-900"
                      >
                        <span className="min-w-0 truncate">{wallet.name}</span>
                        {share(shareOf(wallet.id))}
                        {removeButton(wallet)}
                      </li>
                    ))}
                  </ul>
                )}
              </>
            )}
            {contactWallets.length > 0 && (
              <PeoplePicker
                candidates={contactWallets.filter((wallet) => !tickedIds.has(wallet.id))}
                suggested={suggestedContacts(contactWallets, recentContactIds, tickedIds)}
                onAdd={addPerson}
              />
            )}
            {typed && cents !== null && !typedInvalid && (
              <p className="mt-1 text-xs text-slate-500">
                {formatMessage(
                  { id: 'sharedExpenseForm.shares.left' },
                  { amount: formatEuros(centsToAmount(cents - typedSum)) },
                )}
              </p>
            )}
            {contactWallets.length === 0 && (
              <p className="mt-1 text-xs text-slate-500">
                {formatMessage({ id: 'sharedExpenseForm.noContacts' })}
              </p>
            )}
            <FieldError field="people" errors={errors} />
          </fieldset>
        </>
      )}

      {(!iPaid || forMe) && (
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
        {payer !== undefined
          ? formatMessage({ id: 'sharedExpenseForm.hint.contactPaid' }, { name: payer.name })
          : formatMessage({
              id: forMe ? 'sharedExpenseForm.hint' : 'sharedExpenseForm.hint.withoutMe',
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

/** The "For" search (issue #153): the Contact Wallets not yet in, found by
 * name, and before anything is typed a few one-tap suggestions — the
 * people shared with lately first. Enter adds the first match instead of
 * saving the form. */
function PeoplePicker({
  candidates,
  suggested,
  onAdd,
}: {
  candidates: Wallet[]
  suggested: Wallet[]
  onAdd: (walletId: number) => void
}) {
  const { formatMessage } = useIntl()
  const [query, setQuery] = useState('')
  const needle = query.trim().toLocaleLowerCase()
  const matches =
    needle === ''
      ? []
      : candidates.filter((wallet) => wallet.name.toLocaleLowerCase().includes(needle))
  const pick = (walletId: number) => {
    onAdd(walletId)
    setQuery('')
  }
  return (
    <div className="mt-3">
      <input
        type="text"
        role="combobox"
        aria-label={formatMessage({ id: 'sharedExpenseForm.add.label' })}
        aria-expanded={matches.length > 0}
        aria-controls="shared-people-matches"
        aria-autocomplete="list"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== 'Enter') return
          event.preventDefault()
          if (matches[0] !== undefined) pick(matches[0].id)
        }}
        placeholder={formatMessage({ id: 'sharedExpenseForm.add' })}
        className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none"
      />
      {needle !== '' &&
        (matches.length > 0 ? (
          <ul
            id="shared-people-matches"
            role="listbox"
            className="mt-1 max-h-48 overflow-y-auto rounded-lg border border-slate-200 bg-white py-1 shadow-sm"
          >
            {matches.map((wallet) => (
              <li
                key={wallet.id}
                role="option"
                aria-selected={false}
                onClick={() => pick(wallet.id)}
                className="cursor-pointer truncate px-3 py-2 text-sm text-slate-900 hover:bg-slate-100"
              >
                {wallet.name}
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-xs text-slate-500">
            {formatMessage({ id: 'sharedExpenseForm.add.none' })}
          </p>
        ))}
      {needle === '' && suggested.length > 0 && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="text-xs text-slate-500">
            {formatMessage({ id: 'sharedExpenseForm.suggested' })}
          </span>
          {suggested.map((wallet) => (
            <button
              key={wallet.id}
              type="button"
              onClick={() => pick(wallet.id)}
              aria-label={formatMessage({ id: 'sharedExpenseForm.add.person' }, { name: wallet.name })}
              className="max-w-full truncate rounded-full border border-dashed border-slate-300 px-3 py-1 text-sm text-slate-700 hover:bg-slate-50"
            >
              {wallet.name}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
