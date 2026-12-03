import { useState } from 'react'
import { useIntl } from 'react-intl'

import { TOKEN_KEY, leaveGroup, type Group } from './api'

/** Leaving a Group, at the foot of its page (issue #145, ADR-0037): the
 * Account releases its claim. Its Member stays in the Group as a name with
 * its Shares, and the Account keeps its Wallets and Transactions — only
 * the pending Drafts that came from the Group go. A second tap confirms,
 * because the Group disappears from the Account's app at once; when nobody
 * else has joined, that tap also ends the Group, and the hint says so.
 * There is no Delete for a Group anywhere: this is the only way out. */
export function GroupLeaveSection({ group, onLeft }: { group: Group; onLeft: () => void }) {
  const { formatMessage } = useIntl()
  const [confirming, setConfirming] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const [error, setError] = useState(false)
  const lastOne = !group.members.some((member) => member.claimed && !member.is_me)

  const handleLeave = async () => {
    if (!confirming) {
      setConfirming(true)
      setError(false)
      return
    }
    setLeaving(true)
    try {
      const token = localStorage.getItem(TOKEN_KEY) ?? ''
      await leaveGroup(token, group.id)
    } catch {
      setError(true)
      setLeaving(false)
      setConfirming(false)
      return
    }
    // The page has nothing left to show: its Group is now a foreign one.
    onLeft()
  }

  return (
    <section aria-labelledby="group-leave" className="mt-6">
      <h3 id="group-leave" className="text-sm font-medium text-slate-700">
        {formatMessage({ id: 'group.leave.title' })}
      </h3>
      <p className="mt-1 text-xs text-slate-500">{formatMessage({ id: 'group.leave.hint' })}</p>
      <button
        type="button"
        onClick={handleLeave}
        disabled={leaving}
        className={`mt-2 rounded-lg border px-3 py-1.5 text-sm font-medium disabled:opacity-60 ${
          confirming ? 'border-red-600 bg-red-600 text-white' : 'border-red-200 text-red-600'
        }`}
      >
        {formatMessage({
          id: leaving
            ? 'group.leave.leaving'
            : confirming
              ? 'group.leave.confirm'
              : 'group.leave.action',
        })}
      </button>
      {confirming && (
        <p className="mt-2 text-xs text-slate-500">
          {formatMessage({
            id: lastOne ? 'group.leave.confirm.hint.last' : 'group.leave.confirm.hint',
          })}
        </p>
      )}
      {error && (
        <p className="mt-2 text-sm text-red-600">{formatMessage({ id: 'group.leave.error' })}</p>
      )}
    </section>
  )
}
