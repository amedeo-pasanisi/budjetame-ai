import { useIntl } from 'react-intl'

import {
  formatLedgerDate,
  type Category,
  type DraftBundleChoices,
  type DraftSharedExpense,
  type DraftTransaction,
  type Wallet,
} from './api'
import { DraftBundleCard } from './DraftBundleCard'
import { DraftSharedExpenseCard } from './DraftSharedExpenseCard'
import {
  draftIsForeign,
  draftIsMirror,
  draftIsTransfer,
  draftItems,
  draftSignedAmount,
} from './draftTransactions'
import { descriptionText } from './transactions'

/** The pinned Drafts block (ADR-0036, issues #122/#123/#125): the Account's
 * Draft Transactions above the ledger, one row per Draft with the same
 * columns as a Transaction row — title, date · wallet, amount — and each
 * missing field visibly marked, so the user sees at a glance what the
 * Assistant did not catch. Three actions per row: Approve, the one tap
 * that turns the Draft into a Transaction (or opens the form pre-filled
 * when the rules reject it); Edit, which opens that form directly; and
 * Discard, which removes the row at once. The block only reports the
 * taps — the screen owns the calls and the form. Rendered only when there
 * is at least one Draft; no tab badge (ADR-0036).
 *
 * A Draft that came from another person (ADR-0039) says so: the Group,
 * the Member who entered it, and that it has no Discard — it is Approved
 * or it stays, and whoever disagrees talks to that Member. The Drafts one
 * Shared Expense means for the Account are one bundle and one card
 * (issue #142, `DraftBundleCard`), Approved whole; any other foreign Draft
 * is a row whose Edit opens the form to set what is the Account's own.
 *
 * A Draft that mirrors a Transaction another person recorded with the
 * Account (issue #146) names that person instead of a Group and says that
 * only the date and amount travelled; no Discard either.
 *
 * A Draft Shared Expense (issue #149) is pinned here too, after the Draft
 * Transactions: what the Assistant wrote for a Group, seen by its author
 * only until Approved (`DraftSharedExpenseCard`). */
export function DraftTransactionsBlock({
  drafts,
  wallets,
  categories,
  error,
  onApprove,
  onApproveBundle,
  onEdit,
  onDiscard,
  sharedExpenses = [],
  onApproveSharedExpense = () => {},
  onEditSharedExpense = () => {},
  onDiscardSharedExpense = () => {},
}: {
  drafts: DraftTransaction[]
  wallets: Wallet[]
  categories: Category[]
  /** The last Approve or Discard failure, shown under the heading; null
   * when none. */
  error: string | null
  onApprove: (draft: DraftTransaction) => void
  /** Approve a bundle whole, with the paying Wallet and the Category
   * chosen once on its card; rejects when the server refuses it. */
  onApproveBundle: (bundleKey: string, choices: DraftBundleChoices) => Promise<void>
  onEdit: (draft: DraftTransaction) => void
  onDiscard: (draft: DraftTransaction) => void
  /** The Account's Draft Shared Expenses and their three taps. */
  sharedExpenses?: DraftSharedExpense[]
  onApproveSharedExpense?: (draft: DraftSharedExpense) => void
  onEditSharedExpense?: (draft: DraftSharedExpense) => void
  onDiscardSharedExpense?: (draft: DraftSharedExpense) => void
}) {
  const { formatMessage } = useIntl()
  if (drafts.length === 0 && sharedExpenses.length === 0) return null
  const items = draftItems(drafts)

  const missing = (id: string) => (
    <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium text-amber-800">
      {formatMessage({ id })}
    </span>
  )

  const walletLabel = (walletId: number | null, missingId: string) => {
    if (walletId === null) return missing(missingId)
    // A referenced Wallet the list does not know was frozen or deleted in
    // between (the FK nulls a deleted one; a frozen one is in the list):
    // shown as missing, which is what Approve will say too.
    const name = wallets.find((w) => w.id === walletId)?.name
    return name === undefined ? missing(missingId) : name
  }

  const title = (draft: DraftTransaction): string => {
    const category =
      draft.category_id === null
        ? null
        : (categories.find((c) => c.id === draft.category_id)?.name ?? null)
    const description = descriptionText(draft.description)
    const parts: string[] = []
    if (category !== null) parts.push(category)
    if (description !== null) parts.push(description)
    if (parts.length > 0) return parts.join(' · ')
    if (draft.type === null) return formatMessage({ id: 'drafts.untitled' })
    return formatMessage({ id: `drafts.type.${draft.type}` })
  }

  return (
    <section
      aria-label={formatMessage({ id: 'drafts.title' })}
      className="mt-3 rounded-2xl border border-indigo-200 bg-indigo-50/60 p-3"
    >
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold text-indigo-900">
          {formatMessage({ id: 'drafts.title' })} ({items.length + sharedExpenses.length})
        </h3>
        <p className="truncate text-xs text-indigo-700">{formatMessage({ id: 'drafts.hint' })}</p>
      </div>
      {error !== null && <p className="mt-2 text-sm text-red-600">{error}</p>}
      <ul className="mt-2 space-y-2">
        {items.map((item) => {
          if (item.bundleKey !== null) {
            return (
              <DraftBundleCard
                key={item.bundleKey}
                bundleKey={item.bundleKey}
                drafts={item.drafts}
                wallets={wallets}
                categories={categories}
                onApprove={onApproveBundle}
              />
            )
          }
          const draft = item.drafts[0]
          const amount = draftSignedAmount(draft)
          const foreign = draftIsForeign(draft)
          const enteredBy = draft.entered_by ?? null
          return (
            <li
              key={draft.id}
              className="rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm"
            >
              <div className="flex items-center justify-between gap-2">
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium text-slate-900">
                  {title(draft)}
                </span>
                <span className="mt-0.5 flex flex-wrap items-center gap-x-1 gap-y-1 text-xs text-slate-500">
                  {draft.type === null && missing('drafts.missing.type')}
                  {draft.date === null ? missing('drafts.missing.date') : formatLedgerDate(draft.date)}
                  {' · '}
                  {draftIsTransfer(draft) ? (
                    <>
                      {walletLabel(draft.source_wallet_id, 'drafts.missing.source')}
                      {' → '}
                      {walletLabel(draft.destination_wallet_id, 'drafts.missing.destination')}
                    </>
                  ) : (
                    walletLabel(draft.wallet_id, 'drafts.missing.wallet')
                  )}
                </span>
              </span>
              <span className="shrink-0 text-sm font-semibold text-slate-900">
                {amount === null ? missing('drafts.missing.amount') : amount}
              </span>
              <span className="flex shrink-0 items-center gap-2">
                <button
                  type="button"
                  onClick={() => onApprove(draft)}
                  className="rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-700"
                >
                  {formatMessage({ id: 'drafts.approve' })}
                </button>
                <button
                  type="button"
                  onClick={() => onEdit(draft)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-600 hover:text-slate-900"
                >
                  {formatMessage({ id: 'drafts.edit' })}
                </button>
                {!foreign && (
                  <button
                    type="button"
                    onClick={() => onDiscard(draft)}
                    className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-600 hover:text-red-700"
                  >
                    {formatMessage({ id: 'drafts.discard' })}
                  </button>
                )}
              </span>
              </div>
              {foreign && (
                <p className="mt-2 border-t border-slate-100 pt-2 text-xs text-slate-500">
                  <span className="font-medium text-slate-700">
                    {draftIsMirror(draft) ? (
                      enteredBy !== null ? (
                        formatMessage({ id: 'drafts.mirror' }, { name: enteredBy })
                      ) : (
                        formatMessage({ id: 'drafts.mirror.unknown' })
                      )
                    ) : (
                      <>
                        {formatMessage(
                          { id: 'drafts.fromGroup' },
                          { group: draft.group_name ?? '' },
                        )}
                        {enteredBy !== null && (
                          <>
                            {' · '}
                            {formatMessage({ id: 'drafts.enteredBy' }, { name: enteredBy })}
                          </>
                        )}
                      </>
                    )}
                  </span>
                  <span className="mt-0.5 block">
                    {enteredBy !== null
                      ? formatMessage({ id: 'drafts.noDiscard' }, { name: enteredBy })
                      : draftIsMirror(draft)
                        ? formatMessage({ id: 'drafts.mirror.noDiscard.unknown' })
                        : formatMessage({ id: 'drafts.noDiscard.unknown' })}
                  </span>
                </p>
              )}
            </li>
          )
        })}
        {sharedExpenses.map((draft) => (
          <DraftSharedExpenseCard
            key={`shared-expense-${draft.id}`}
            draft={draft}
            onApprove={onApproveSharedExpense}
            onEdit={onEditSharedExpense}
            onDiscard={onDiscardSharedExpense}
          />
        ))}
      </ul>
    </section>
  )
}
