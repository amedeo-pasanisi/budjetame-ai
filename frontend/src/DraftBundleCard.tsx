import { useState } from 'react'
import { useIntl } from 'react-intl'

import {
  formatLedgerDate,
  type Category,
  type DraftBundleChoices,
  type DraftTransaction,
  type Wallet,
} from './api'
import { FieldError } from './FieldError'
import { draftIsMirrorChange, draftSignedAmount } from './draftTransactions'
import { NON_CONTACT_WALLET_TYPES, descriptionText } from './transactions'
import { ruleErrorMessage } from './ruleErrors'
import { fieldErrorProps, type FieldErrors } from './validation'

/** True when the line leaves a Wallet of the Account's own (issue #142):
 * the payer's own Expense, or a Transfer to another Member's Contact
 * Wallet. That Wallet is chosen once for the whole bundle. */
function needsPayingWallet(draft: DraftTransaction): boolean {
  return draft.type === 'transfer' || (draft.contact_member_id ?? null) === null
}

/** One bundle in the pinned Drafts block (issue #142, ADR-0039): the
 * Drafts one Shared Expense means for the Account, as one card — its
 * lines, the Group and the Member who entered it, one Approve and no
 * Discard. The payer's bundle is their own Expense plus a Transfer per
 * other Member; anyone else's is one Expense on the payer's Contact
 * Wallet. What is the Account's own to say is asked once, on the card:
 * the paying Wallet (when a line leaves one) and the Category of the
 * Expense. Approve sends the bundle whole; the missing paying Wallet is a
 * Field Error on Approve only (ADR-0029), and a line the server refuses
 * leaves the card as it was, with the rule, for completion.
 *
 * A bundle that follows a correction or a deletion of a Shared Expense the
 * Account already Approved (issue #143) says so: a replacement lists the
 * new lines and replaces the Account's Transactions for it on Approve; a
 * removal lists the Transactions it removes and asks for nothing. Both
 * name the Member who made the change — whom to talk to — and, like every
 * bundle, have no Discard.
 *
 * The same card carries a change to a mirrored Transaction (issue #147):
 * the other person edited or deleted their half, and the one line is the
 * Account's own Transaction as it would become, or as it is before going.
 * It names that person instead of a Group and asks for nothing. */
export function DraftBundleCard({
  bundleKey,
  drafts,
  wallets,
  categories,
  onApprove,
}: {
  bundleKey: string
  /** The bundle's lines, in the order the server lists them. */
  drafts: DraftTransaction[]
  wallets: Wallet[]
  categories: Category[]
  /** Approve the bundle whole; rejects with the ApiError on a refusal. */
  onApprove: (bundleKey: string, choices: DraftBundleChoices) => Promise<void>
}) {
  const intl = useIntl()
  const { formatMessage } = intl
  const first = drafts[0]
  const ownWallets = wallets.filter(
    (wallet) => NON_CONTACT_WALLET_TYPES.includes(wallet.type) && !wallet.frozen,
  )
  const expenseCategories = categories.filter((category) => category.type === 'expense')
  const purpose = first.purpose ?? 'new'
  const isRemoval = purpose === 'removal'
  const isMirror = draftIsMirrorChange(first)
  // A line that is a Transaction of the Account's own, shown by its
  // Wallets: what a removal removes, what a mirrored change changes.
  const ownLines = isRemoval || isMirror
  // A removal creates nothing, and a mirrored change keeps the Wallets
  // and Category of the Transaction it changes: nothing to choose.
  const asksWallet = !ownLines && drafts.some(needsPayingWallet)
  const expense = ownLines ? undefined : drafts.find((draft) => draft.type === 'expense')

  // A replacement keeps the Wallet the Account paid with unless it picks
  // another: the Transactions it replaces are changed in place (issue
  // #143). Only a new bundle has to say which Wallet paid.
  const keepsWallet = purpose === 'replacement'
  const [walletId, setWalletId] = useState(
    ownWallets.length === 1 && !keepsWallet ? String(ownWallets[0].id) : '',
  )
  const [categoryId, setCategoryId] = useState(
    expense !== undefined && expense.category_id !== null ? String(expense.category_id) : '',
  )
  const [errors, setErrors] = useState<FieldErrors>({})
  const [error, setError] = useState<string | null>(null)
  const [approving, setApproving] = useState(false)

  const walletField = `bundle-wallet-${bundleKey}`
  const categoryField = `bundle-category-${bundleKey}`
  const enteredBy = first.entered_by ?? null
  // Whom to talk to: who entered it, or — behind a correction or a
  // deletion — who made that change.
  const changed = purpose !== 'new'
  const who = changed ? (first.changed_by ?? enteredBy) : enteredBy
  const walletName = (id: number | null) =>
    wallets.find((wallet) => wallet.id === id)?.name ?? ''
  const description = descriptionText(first.description)

  const missing = (
    <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium text-amber-800">
      {formatMessage({ id: 'drafts.missing.wallet' })}
    </span>
  )

  // Where a line lands: the Contact Wallet of the Member it touches — by
  // the Wallet's own name, or the Member's with a mark while the Account
  // has not said which of its Contact Wallets that Member is.
  const contact = (draft: DraftTransaction, walletIdOfLine: number | null) => {
    const name = wallets.find((wallet) => wallet.id === walletIdOfLine)?.name
    if (name !== undefined) return name
    return (
      <>
        {draft.contact_name ?? ''}
        {' · '}
        {missing}
      </>
    )
  }

  const handleApprove = async () => {
    const found: FieldErrors = {}
    if (asksWallet && !keepsWallet && walletId === '') {
      found[walletField] = formatMessage({ id: 'txForm.validation.walletRequired' })
    }
    setErrors(found)
    if (Object.keys(found).length > 0) return
    setApproving(true)
    setError(null)
    try {
      await onApprove(bundleKey, {
        walletId: asksWallet && walletId !== '' ? Number(walletId) : null,
        categoryId: expense !== undefined && categoryId !== '' ? Number(categoryId) : null,
      })
    } catch (err) {
      // The rule that refused it, from the catalog (issue #138).
      setError(ruleErrorMessage(intl, err, formatMessage({ id: 'drafts.error.approve' })))
      setApproving(false)
    }
  }

  const controlClass =
    'mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none'
  const labelClass = 'block text-xs font-medium text-slate-700'

  return (
    <li className="rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <div className="flex items-baseline justify-between gap-2">
        <span className="min-w-0 truncate text-sm font-medium text-slate-900">
          {description ?? formatMessage({ id: 'drafts.untitled' })}
        </span>
        <span className="shrink-0 text-xs text-slate-500">
          {first.date === null ? '' : formatLedgerDate(first.date)}
        </span>
      </div>

      {changed && (
        <p className="mt-1 text-xs font-medium text-amber-800">
          {isMirror
            ? who !== null
              ? formatMessage({ id: `drafts.mirror.${purpose}` }, { name: who })
              : formatMessage({ id: `drafts.mirror.${purpose}.unknown` })
            : formatMessage({ id: `drafts.bundle.${purpose}` })}
        </p>
      )}

      <ul
        aria-label={formatMessage({ id: 'drafts.bundle.lines' })}
        className="mt-2 space-y-1 text-sm"
      >
        {drafts.map((draft) => (
          <li key={draft.id} className="flex items-center justify-between gap-2">
            <span className="min-w-0 flex-1 truncate text-slate-600">
              {formatMessage({ id: `drafts.type.${draft.type ?? 'expense'}` })}
              {ownLines ? (
                // A Transaction of the Account's own, by its Wallets.
                draft.type === 'transfer' ? (
                  ` · ${walletName(draft.source_wallet_id)} → ${walletName(draft.destination_wallet_id)}`
                ) : (
                  ` · ${walletName(draft.wallet_id)}`
                )
              ) : draft.type === 'transfer' ? (
                <>
                  {' → '}
                  {contact(draft, draft.destination_wallet_id)}
                </>
              ) : (
                <>
                  {' · '}
                  {(draft.contact_member_id ?? null) === null
                    ? formatMessage({ id: 'drafts.bundle.ownShare' })
                    : contact(draft, draft.wallet_id)}
                </>
              )}
            </span>
            <span className="shrink-0 font-semibold text-slate-900">
              {draftSignedAmount(draft)}
            </span>
          </li>
        ))}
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
                <option value="">
                  {formatMessage({
                    id: keepsWallet ? 'drafts.bundle.wallet.same' : 'sharedExpenseForm.wallet.choose',
                  })}
                </option>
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
                {formatMessage({ id: 'txForm.category' })}
              </label>
              <select
                id={categoryField}
                value={categoryId}
                onChange={(event) => setCategoryId(event.target.value)}
                className={controlClass}
              >
                <option value="">
                  {formatMessage({ id: 'transactions.filter.uncategorized' })}
                </option>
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
          {!isMirror && (
            <span className="font-medium text-slate-700">
              {formatMessage({ id: 'drafts.fromGroup' }, { group: first.group_name ?? '' })}
              {who !== null && (
                <>
                  {' · '}
                  {formatMessage(
                    { id: changed ? 'drafts.changedBy' : 'drafts.enteredBy' },
                    { name: who },
                  )}
                </>
              )}
            </span>
          )}
          <span className="mt-0.5 block">
            {who !== null
              ? formatMessage({ id: 'drafts.noDiscard' }, { name: who })
              : isMirror
                ? formatMessage({ id: 'drafts.mirror.noDiscard.unknown' })
                : formatMessage({ id: 'drafts.noDiscard.unknown' })}
          </span>
        </p>
        <button
          type="button"
          onClick={handleApprove}
          disabled={approving}
          className="shrink-0 rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-60"
        >
          {formatMessage({ id: 'drafts.approve' })}
        </button>
      </div>
    </li>
  )
}
