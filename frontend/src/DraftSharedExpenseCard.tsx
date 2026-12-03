import { useIntl } from 'react-intl'

import { formatEuros, formatLedgerDate, type DraftSharedExpense } from './api'
import { descriptionText } from './transactions'

/** One Draft Shared Expense in the pinned Drafts block (issue #149,
 * ADR-0036/0039): what the Assistant wrote for a Group — what was paid,
 * the Group, who paid, how much and who it was for — with each thing it
 * did not catch visibly marked, and a line saying that nobody else sees it
 * yet. Three taps, the same as a Draft Transaction's: Approve enters it
 * into the Group (or opens the Shared Expense form pre-filled when
 * something is missing), Edit opens that form directly, Discard drops it.
 * The card only reports the taps — the screen owns the calls. */
export function DraftSharedExpenseCard({
  draft,
  onApprove,
  onEdit,
  onDiscard,
}: {
  draft: DraftSharedExpense
  onApprove: (draft: DraftSharedExpense) => void
  onEdit: (draft: DraftSharedExpense) => void
  onDiscard: (draft: DraftSharedExpense) => void
}) {
  const { formatMessage } = useIntl()

  const missing = (id: string) => (
    <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium text-amber-800">
      {formatMessage({ id })}
    </span>
  )

  // Who it was for: everyone unless told otherwise, the Members named, or
  // each Member's typed Share.
  const names = draft.member_names ?? []
  const split =
    draft.member_ids === null
      ? formatMessage({ id: 'drafts.shared.split.all' })
      : draft.shares !== null
        ? formatMessage(
            { id: 'drafts.shared.split.typed' },
            {
              shares: draft.shares
                .map((share, index) => `${names[index] ?? ''} ${formatEuros(share.amount)}`)
                .join(', '),
            },
          )
        : formatMessage({ id: 'drafts.shared.split.members' }, { names: names.join(', ') })

  const buttonClass =
    'rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-600'

  return (
    <li className="rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <div className="flex items-center justify-between gap-2">
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium text-slate-900">
            {descriptionText(draft.description) ??
              formatMessage({ id: 'drafts.shared.untitled' })}
          </span>
          <span className="mt-0.5 flex flex-wrap items-center gap-x-1 gap-y-1 text-xs text-slate-500">
            {draft.date === null ? missing('drafts.missing.date') : formatLedgerDate(draft.date)}
            {' · '}
            {draft.group_name ?? missing('drafts.shared.missing.group')}
            {' · '}
            {draft.payer_name === null
              ? missing('drafts.shared.missing.payer')
              : formatMessage({ id: 'group.sharedExpense.paidBy' }, { name: draft.payer_name })}
          </span>
        </span>
        <span className="shrink-0 text-sm font-semibold text-slate-900">
          {draft.amount === null ? missing('drafts.missing.amount') : formatEuros(draft.amount)}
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
            className={`${buttonClass} hover:text-slate-900`}
          >
            {formatMessage({ id: 'drafts.edit' })}
          </button>
          <button
            type="button"
            onClick={() => onDiscard(draft)}
            className={`${buttonClass} hover:text-red-700`}
          >
            {formatMessage({ id: 'drafts.discard' })}
          </button>
        </span>
      </div>
      <p className="mt-2 border-t border-slate-100 pt-2 text-xs text-slate-500">
        <span className="font-medium text-slate-700">{split}</span>
        <span className="mt-0.5 block">{formatMessage({ id: 'drafts.shared.onlyYou' })}</span>
      </p>
    </li>
  )
}
