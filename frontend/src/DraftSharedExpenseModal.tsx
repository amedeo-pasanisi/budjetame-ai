import { useEffect, useState } from 'react'
import { useIntl } from 'react-intl'

import {
  TOKEN_KEY,
  approveDraftSharedExpense,
  fetchGroup,
  fetchGroups,
  type Category,
  type DraftSharedExpense,
  type Group,
  type GroupSummary,
  type Wallet,
} from './api'
import { ModalShell } from './ModalShell'
import { SharedExpenseForm, type SharedExpenseInitialValues } from './SharedExpenseForm'

/** What the form starts from: everything the Draft caught. A field it did
 * not catch is left out, so the form's own default applies — today, the
 * author as the payer, everyone ticked. */
function initialValuesOf(draft: DraftSharedExpense): SharedExpenseInitialValues {
  const values: SharedExpenseInitialValues = {
    walletId: draft.wallet_id,
    categoryId: draft.category_id,
  }
  if (draft.date !== null) values.date = draft.date
  if (draft.amount !== null) values.amount = draft.amount
  if (draft.description !== null) values.description = draft.description
  if (draft.payer_member_id !== null) values.payerMemberId = draft.payer_member_id
  if (draft.member_ids !== null) values.memberIds = draft.member_ids
  if (draft.shares !== null) {
    values.shares = draft.shares.map((share) => ({
      memberId: share.member_id,
      amount: share.amount,
    }))
  }
  return values
}

/** The Shared Expense form opened on a Draft Shared Expense (issue #149,
 * ADR-0036/0039): pre-filled with what the Assistant caught, the message
 * of a refused one-tap Approve in its banner, and a Save that goes through
 * Approve — so the Draft enters the Group by the form's own rules and is
 * gone in the same step. The form is a Group's, so a Draft that names no
 * Group asks for it first; the Group is read when the modal opens, like
 * the Group page does. Backdrop, Escape and Cancel leave the Draft as it
 * was. */
export function DraftSharedExpenseModal({
  draft,
  wallets,
  categories,
  message,
  onApproved,
  onClose,
}: {
  draft: DraftSharedExpense
  wallets: Wallet[]
  categories: Category[]
  /** The rule a one-tap Approve was refused with; null from Edit. */
  message: string | null
  onApproved: () => void
  onClose: () => void
}) {
  const { formatMessage } = useIntl()
  const token = localStorage.getItem(TOKEN_KEY) ?? ''
  const [groupId, setGroupId] = useState<number | null>(draft.group_id)
  const [groups, setGroups] = useState<GroupSummary[] | null>(null)
  const [group, setGroup] = useState<Group | null>(null)
  const [loadError, setLoadError] = useState(false)

  // The Groups to choose from, only for a Draft that names none.
  const asksGroup = draft.group_id === null
  useEffect(() => {
    if (!asksGroup) return
    let stale = false
    fetchGroups(token)
      .then((data) => {
        if (!stale) setGroups(data)
      })
      .catch(() => {
        if (!stale) setLoadError(true)
      })
    return () => {
      stale = true
    }
  }, [asksGroup, token])

  useEffect(() => {
    if (groupId === null) return
    let stale = false
    setGroup(null)
    setLoadError(false)
    fetchGroup(token, groupId)
      .then((data) => {
        if (!stale) setGroup(data)
      })
      .catch(() => {
        if (!stale) setLoadError(true)
      })
    return () => {
      stale = true
    }
  }, [groupId, token])

  const controlClass =
    'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:border-indigo-500 focus:outline-none'

  return (
    <ModalShell label={formatMessage({ id: 'sharedExpenseForm.title' })} onClose={onClose}>
      {asksGroup && (
        <div className="mb-4">
          <label
            htmlFor="draft-shared-group"
            className="block text-sm font-medium text-slate-700"
          >
            {formatMessage({ id: 'drafts.shared.group' })}
          </label>
          <select
            id="draft-shared-group"
            value={groupId ?? ''}
            onChange={(event) =>
              setGroupId(event.target.value === '' ? null : Number(event.target.value))
            }
            className={controlClass}
          >
            <option value="">{formatMessage({ id: 'drafts.shared.group.choose' })}</option>
            {(groups ?? []).map((option) => (
              <option key={option.id} value={option.id}>
                {option.name}
              </option>
            ))}
          </select>
          {groups !== null && groups.length === 0 && (
            <p className="mt-1 text-xs text-slate-500">
              {formatMessage({ id: 'drafts.shared.group.none' })}
            </p>
          )}
        </div>
      )}
      {loadError && (
        <p className="text-sm text-red-600">
          {formatMessage({ id: 'drafts.shared.error.load' })}
        </p>
      )}
      {groupId !== null && group === null && !loadError && (
        <p className="text-sm text-slate-500">{formatMessage({ id: 'transactions.loading' })}</p>
      )}
      {group !== null ? (
        <SharedExpenseForm
          // A form per Group: its Members are the fields.
          key={group.id}
          group={group}
          wallets={wallets}
          categories={categories}
          initialValues={initialValuesOf(draft)}
          // A Draft with no Group was refused for that: choosing one
          // answers it, and the form starts with no banner.
          initialError={asksGroup ? null : message}
          save={(input) =>
            approveDraftSharedExpense(token, draft.id, { groupId: group.id, input })
          }
          onSaved={onApproved}
          onCancel={onClose}
        />
      ) : (
        <>
          {/* Until there is a Group there is no form: the refusal still
              shows, and Cancel still leaves. */}
          {message !== null && groupId === null && (
            <p className="text-sm text-red-600">{message}</p>
          )}
          <div className="mt-4 flex justify-end">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-300 px-4 py-2 font-medium text-slate-600"
            >
              {formatMessage({ id: 'txForm.cancel' })}
            </button>
          </div>
        </>
      )}
    </ModalShell>
  )
}
