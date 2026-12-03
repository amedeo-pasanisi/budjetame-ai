import { useState } from 'react'
import { useIntl } from 'react-intl'

import { TOKEN_KEY, revokeGroupInvitation, type Group } from './api'
import { invitationLink } from './invitationLink'

/** A Group's one invitation link on its page (issue #140, ADR-0037): shown
 * in full so it can be read and selected, copied with one tap, and revoked
 * by any Member — a second tap confirms, because the link people already
 * hold stops working. The revoke answers the whole Group, carrying the
 * token that replaces the old one. */
export function GroupInvitationSection({
  group,
  onChanged,
}: {
  group: Group
  onChanged: (group: Group) => void
}) {
  const { formatMessage } = useIntl()
  const link = invitationLink(group.invitation_token)
  // Which link was copied, not a flag: a revoked link's "Copied" must not
  // carry over to the one that replaces it.
  const [copiedLink, setCopiedLink] = useState<string | null>(null)
  const [copyError, setCopyError] = useState(false)
  const [confirmingRevoke, setConfirmingRevoke] = useState(false)
  const [revoking, setRevoking] = useState(false)
  const [revokeError, setRevokeError] = useState(false)

  const handleCopy = async () => {
    setCopyError(false)
    try {
      await navigator.clipboard.writeText(link)
      setCopiedLink(link)
    } catch {
      setCopyError(true)
    }
  }

  const handleRevoke = async () => {
    if (!confirmingRevoke) {
      setConfirmingRevoke(true)
      setRevokeError(false)
      return
    }
    setRevoking(true)
    try {
      const token = localStorage.getItem(TOKEN_KEY) ?? ''
      onChanged(await revokeGroupInvitation(token, group.id))
    } catch {
      setRevokeError(true)
    } finally {
      setRevoking(false)
      setConfirmingRevoke(false)
    }
  }

  return (
    <section aria-labelledby="group-invitation" className="mt-6">
      <h3 id="group-invitation" className="text-sm font-medium text-slate-700">
        {formatMessage({ id: 'group.invitation.title' })}
      </h3>
      <p className="mt-1 text-xs text-slate-500">
        {formatMessage({ id: 'group.invitation.hint' })}
      </p>
      <input
        type="text"
        readOnly
        value={link}
        aria-label={formatMessage({ id: 'group.invitation.title' })}
        onFocus={(event) => event.target.select()}
        className="mt-2 w-full rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-sm text-slate-700"
      />
      <div className="mt-2 flex items-center gap-3">
        <button
          type="button"
          onClick={handleCopy}
          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white"
        >
          {formatMessage({ id: 'group.invitation.copy' })}
        </button>
        <button
          type="button"
          onClick={handleRevoke}
          disabled={revoking}
          className={`rounded-lg border px-3 py-1.5 text-sm font-medium disabled:opacity-60 ${
            confirmingRevoke ? 'border-red-600 bg-red-600 text-white' : 'border-red-200 text-red-600'
          }`}
        >
          {formatMessage({
            id: revoking
              ? 'group.invitation.revoking'
              : confirmingRevoke
                ? 'group.invitation.revoke.confirm'
                : 'group.invitation.revoke',
          })}
        </button>
        {copiedLink === link && (
          <span role="status" className="text-sm text-slate-500">
            {formatMessage({ id: 'group.invitation.copied' })}
          </span>
        )}
      </div>
      {confirmingRevoke && (
        <p className="mt-2 text-xs text-slate-500">
          {formatMessage({ id: 'group.invitation.revoke.hint' })}
        </p>
      )}
      {copyError && (
        <p className="mt-2 text-sm text-red-600">
          {formatMessage({ id: 'group.invitation.copyError' })}
        </p>
      )}
      {revokeError && (
        <p className="mt-2 text-sm text-red-600">
          {formatMessage({ id: 'group.invitation.revokeError' })}
        </p>
      )}
    </section>
  )
}
