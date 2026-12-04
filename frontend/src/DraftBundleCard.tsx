import { useState } from 'react'
import { useIntl } from 'react-intl'

import { formatLedgerDate, type Category, type DraftTransaction, type Wallet } from './api'
import { FieldError } from './FieldError'
import { draftSignedAmount } from './draftTransactions'
import { ruleErrorMessage } from './ruleErrors'
import { NON_CONTACT_WALLET_TYPES, descriptionText } from './transactions'
import { fieldErrorProps, type FieldErrors } from './validation'

/** What the card asks for on Approve: the paying Wallet (null when the
 * bundle leaves none of the user's own) and the Category of the user's
 * Share (null for Uncategorized). */
export type DraftBundleChoices = { walletId: number | null; categoryId: number | null }

/** A Shared Expense the Assistant wrote, as one card in the pinned Drafts
 * block (issue #161, ADR-0040; ported from the Groups bundle card of
 * #142): its lines — the user's Share as an Expense and a Transfer to
 * each Contact Wallet, or one Expense on the Contact Wallet that paid —
 * with the paying Wallet and the Category asked once on the card, one
 * Approve and one Discard, both for the whole bundle (CONTEXT.md). A
 * missing paying Wallet is a Field Error on Approve only (ADR-0029); a
 * refusal the screen does not turn into the Shared Expense form is said
 * in the card, from the catalog by its code. */
export function DraftBundleCard({
  bundleKey,
  drafts,
  wallets,
  categories,
  onApprove,
  onDiscard,
}: {
  bundleKey: string
  /** The bundle's lines, in the order they were written. */
  drafts: DraftTransaction[]
  wallets: Wallet[]
  categories: Category[]
  /** Approve the bundle whole; rejects with the ApiError on a refusal. */
  onApprove: (bundleKey: string, choices: DraftBundleChoices) => Promise<void>
  onDiscard: (bundleKey: string) => void
}) {
  const intl = useIntl()
  const { formatMessage } = intl
  const first = drafts[0]
  const ownWallets = wallets.filter(
    (wallet) => NON_CONTACT_WALLET_TYPES.includes(wallet.type) && !wallet.frozen,
  )
  const expenseCategories = categories.filter((category) => category.type === 'expense')
  const transfers = drafts.filter((draft) => draft.type === 'transfer')
  const expense = drafts.find((draft) => draft.type === 'expense')
  // The user paid when money leaves a Wallet of the user's own: a Transfer
  // to someone, or the user's own Share alone.
  const payer =
    transfers.length === 0 && expense !== undefined
      ? wallets.find((wallet) => wallet.id === expense.wallet_id && wallet.type === 'contact')
      : undefined
  const asksWallet = payer === undefined
  const startWallet = expense?.wallet_id ?? transfers[0]?.source_wallet_id ?? null
  const [walletId, setWalletId] = useState(() => {
    const start = ownWallets.find((wallet) => wallet.id === startWallet)
    if (start !== undefined) return String(start.id)
    return ownWallets.length === 1 ? String(ownWallets[0].id) : ''
  })
  const [categoryId, setCategoryId] = useState(
    expense?.category_id != null ? String(expense.category_id) : '',
  )
  const [errors, setErrors] = useState<FieldErrors>({})
  const [error, setError] = useState<string | null>(null)
  const [approving, setApproving] = useState(false)

  const walletField = `bundle-wallet-${bundleKey}`
  const categoryField = `bundle-category-${bundleKey}`
  const description = descriptionText(first.description)
  const title = formatMessage({ id: 'drafts.bundle.title' })

  const mark = (id: string) => (
    <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium text-amber-800">
      {formatMessage({ id })}
    </span>
  )
  const person = (id: number | null) => {
    const name = wallets.find((wallet) => wallet.id === id)?.name
    return name ?? mark('drafts.bundle.personMissing')
  }

  const handleApprove = async () => {
    const found: FieldErrors = {}
    if (asksWallet && walletId === '') {
      found[walletField] = formatMessage({ id: 'txForm.validation.walletRequired' })
    }
    setErrors(found)
    if (Object.keys(found).length > 0) return
    setApproving(true)
    setError(null)
    try {
      await onApprove(bundleKey, {
        walletId: asksWallet ? Number(walletId) : null,
        categoryId: categoryId !== '' ? Number(categoryId) : null,
      })
    } catch (err) {
      setError(ruleErrorMessage(intl, err, formatMessage({ id: 'drafts.error.approve' })))
      setApproving(false)
    }
  }

  const controlClass =
    'mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none'
  const labelClass = 'block text-xs font-medium text-slate-700'

  return (
    <li className="rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <article aria-label={title}>
        <div className="flex items-baseline justify-between gap-2">
          <span className="min-w-0 truncate text-sm font-medium text-slate-900">
            {description === null ? title : `${title} · ${description}`}
          </span>
          <span className="shrink-0 text-xs text-slate-500">
            {first.date === null ? mark('drafts.missing.date') : formatLedgerDate(first.date)}
          </span>
        </div>
        {payer !== undefined && (
          <p className="mt-1 text-xs text-slate-600">
            {formatMessage({ id: 'drafts.bundle.paidBy' }, { name: payer.name })}
          </p>
        )}

        <ul
          aria-label={formatMessage({ id: 'drafts.bundle.lines' })}
          className="mt-2 space-y-1 text-sm"
        >
          {drafts.map((draft) => {
            const amount = draftSignedAmount(draft)
            return (
              <li key={draft.id} className="flex items-center justify-between gap-2">
                <span className="min-w-0 flex-1 truncate text-slate-600">
                  {formatMessage({ id: `drafts.type.${draft.type ?? 'expense'}` })}
                  {draft.type === 'transfer' ? (
                    <>
                      {' → '}
                      {person(draft.destination_wallet_id)}
                    </>
                  ) : (
                    <>
                      {' · '}
                      {payer !== undefined
                        ? payer.name
                        : formatMessage({ id: 'drafts.bundle.ownShare' })}
                    </>
                  )}
                </span>
                <span className="shrink-0 font-semibold text-slate-900">
                  {amount === null ? mark('drafts.missing.amount') : amount}
                </span>
              </li>
            )
          })}
        </ul>

        {(asksWallet || expense !== undefined) && (
          <div className="mt-3 grid grid-cols-2 gap-3">
            {asksWallet && (
              <div>
                <label htmlFor={walletField} className={labelClass}>
                  {formatMessage({ id: 'sharedExpenseForm.wallet' })}
                </label>
                <select
                  id={walletField}
                  value={walletId}
                  onChange={(event) => setWalletId(event.target.value)}
                  {...fieldErrorProps(walletField, errors)}
                  className={controlClass}
                >
                  <option value="">{formatMessage({ id: 'sharedExpenseForm.wallet.choose' })}</option>
                  {ownWallets.map((wallet) => (
                    <option key={wallet.id} value={wallet.id}>
                      {wallet.name}
                    </option>
                  ))}
                </select>
                <FieldError field={walletField} errors={errors} />
              </div>
            )}
            {expense !== undefined && (
              <div>
                <label htmlFor={categoryField} className={labelClass}>
                  {formatMessage({ id: 'sharedExpenseForm.category' })}
                </label>
                <select
                  id={categoryField}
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
          </div>
        )}

        {error !== null && <p className="mt-2 text-sm text-red-600">{error}</p>}

        <div className="mt-3 flex items-start justify-between gap-3 border-t border-slate-100 pt-2">
          <p className="min-w-0 text-xs text-slate-500">
            {formatMessage({ id: 'drafts.bundle.hint' })}
          </p>
          <span className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={handleApprove}
              disabled={approving}
              className="rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-60"
            >
              {formatMessage({ id: 'drafts.approve' })}
            </button>
            <button
              type="button"
              onClick={() => onDiscard(bundleKey)}
              disabled={approving}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-600 hover:text-red-700"
            >
              {formatMessage({ id: 'drafts.discard' })}
            </button>
          </span>
        </div>
      </article>
    </li>
  )
}
