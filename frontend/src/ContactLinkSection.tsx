import { useState, type KeyboardEvent } from 'react'
import { useIntl } from 'react-intl'

import { FormError } from './FormError'
import {
  TOKEN_KEY,
  createContactInvitation,
  cutContactLink,
  revokeContactInvitation,
  type Wallet,
} from './api'
import { FieldError } from './FieldError'
import { invitationLink } from './invitationLink'
import { ruleErrorMessage } from './ruleErrors'
import { fieldErrorProps, type FieldErrors } from './validation'

/** The Contact link part of a Contact Wallet's modal (issue #155,
 * ADR-0040), in one of three states the Wallet itself says:
 *
 * - not linked, no invitation: "invite" — the user types the name they go
 *   by (the other person sees it, never the email) and gets a link;
 * - an invitation pending: the link in full, to read, select and copy, and
 *   Revoke — a second tap confirms, since the link already sent stops
 *   working;
 * - linked: the other person's name, and Cut link — again a second tap.
 *
 * Every action answers the Wallet with its new state, handed to
 * `onChanged`; the modal stays open. A Frozen Wallet is read-only: it can
 * only cut a link it still carries. The section sits inside the Wallet
 * form, so its buttons are plain buttons and Enter in the name field
 * creates the invitation instead of saving the form. */
export function ContactLinkSection({
  wallet,
  onChanged,
}: {
  wallet: Wallet
  onChanged: (wallet: Wallet) => void
}) {
  const intl = useIntl()
  const { formatMessage } = intl
  const [name, setName] = useState('')
  const [errors, setErrors] = useState<FieldErrors>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Which link was copied, not a flag: a revoked link's "Copied" must not
  // carry over to the one that replaces it.
  const [copiedLink, setCopiedLink] = useState<string | null>(null)
  const [confirming, setConfirming] = useState(false)

  const token = () => localStorage.getItem(TOKEN_KEY) ?? ''

  /** Run one of the section's writes: the Wallet it answers goes up, a
   * refusal is said from the catalog by its rule code. */
  const run = async (write: () => Promise<Wallet>, fallbackId: string) => {
    setBusy(true)
    setError(null)
    try {
      onChanged(await write())
    } catch (err) {
      setError(ruleErrorMessage(intl, err, formatMessage({ id: fallbackId })))
    } finally {
      setBusy(false)
      setConfirming(false)
    }
  }

  const handleInvite = () => {
    const typed = name.trim()
    if (typed === '') {
      setErrors({ 'invite-name': formatMessage({ id: 'txForm.validation.nameEmpty' }) })
      return
    }
    setErrors({})
    void run(
      () => createContactInvitation(token(), wallet.id, typed),
      'contactLink.invite.error',
    )
  }

  const handleNameKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== 'Enter') return
    event.preventDefault()
    handleInvite()
  }

  /** Revoke and Cut share the tap-again confirmation. */
  const confirmThen = (write: () => Promise<Wallet>, fallbackId: string) => {
    if (!confirming) {
      setConfirming(true)
      setError(null)
      return
    }
    void run(write, fallbackId)
  }

  const dangerClass = (armed: boolean) =>
    `rounded-lg border px-3 py-1.5 text-sm font-medium disabled:opacity-60 ${
      armed ? 'border-red-600 bg-red-600 text-white' : 'border-red-200 text-red-600'
    }`

  const body = (() => {
    if (wallet.linked === true) {
      const other = wallet.linked_name ?? wallet.name
      return (
        <>
          <p className="mt-1 text-sm text-slate-900">
            {formatMessage({ id: 'contactLink.linked' }, { name: other })}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {formatMessage({ id: 'contactLink.linked.hint' }, { name: other })}
          </p>
          <button
            type="button"
            onClick={() =>
              confirmThen(() => cutContactLink(token(), wallet.id), 'contactLink.cutError')
            }
            disabled={busy}
            className={`mt-3 ${dangerClass(confirming)}`}
          >
            {formatMessage({
              id: busy
                ? 'contactLink.cutting'
                : confirming
                  ? 'contactLink.cut.confirm'
                  : 'contactLink.cut',
            })}
          </button>
          {confirming && (
            <p className="mt-2 text-xs text-slate-500">
              {formatMessage({ id: 'contactLink.cut.hint' })}
            </p>
          )}
        </>
      )
    }
    if (wallet.invitation != null) {
      const link = invitationLink(wallet.invitation.token)
      const handleCopy = async () => {
        setError(null)
        try {
          await navigator.clipboard.writeText(link)
          setCopiedLink(link)
        } catch {
          setError(formatMessage({ id: 'contactLink.invitation.copyError' }))
        }
      }
      return (
        <>
          <p className="mt-1 text-xs text-slate-500">
            {formatMessage(
              { id: 'contactLink.invitation.hint' },
              { wallet: wallet.name, name: wallet.invitation.inviter_name },
            )}
          </p>
          <input
            type="text"
            readOnly
            value={link}
            aria-label={formatMessage({ id: 'contactLink.invitation.label' })}
            onFocus={(event) => event.target.select()}
            className="mt-2 w-full rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-sm text-slate-700"
          />
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={handleCopy}
              className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white"
            >
              {formatMessage({ id: 'contactLink.invitation.copy' })}
            </button>
            <button
              type="button"
              onClick={() =>
                confirmThen(
                  () => revokeContactInvitation(token(), wallet.id),
                  'contactLink.invitation.revokeError',
                )
              }
              disabled={busy}
              className={dangerClass(confirming)}
            >
              {formatMessage({
                id: busy
                  ? 'contactLink.invitation.revoking'
                  : confirming
                    ? 'contactLink.invitation.revoke.confirm'
                    : 'contactLink.invitation.revoke',
              })}
            </button>
            {copiedLink === link && (
              <span role="status" className="text-sm text-slate-500">
                {formatMessage({ id: 'contactLink.invitation.copied' })}
              </span>
            )}
          </div>
          {confirming && (
            <p className="mt-2 text-xs text-slate-500">
              {formatMessage({ id: 'contactLink.invitation.revoke.hint' })}
            </p>
          )}
        </>
      )
    }
    return (
      <>
        <p className="mt-1 text-xs text-slate-500">
          {formatMessage({ id: 'contactLink.invite.hint' }, { wallet: wallet.name })}
        </p>
        <label
          htmlFor="contact-link-name"
          className="mt-3 block text-sm font-medium text-slate-700"
        >
          {formatMessage({ id: 'contactLink.invite.name' })}
        </label>
        <input
          id="contact-link-name"
          type="text"
          maxLength={80}
          value={name}
          onChange={(event) => setName(event.target.value)}
          onKeyDown={handleNameKey}
          {...fieldErrorProps('invite-name', errors)}
          className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none"
        />
        <FieldError field="invite-name" errors={errors} />
        <p className="mt-1 text-xs text-slate-500">
          {formatMessage({ id: 'contactLink.invite.name.hint' })}
        </p>
        <button
          type="button"
          onClick={handleInvite}
          disabled={busy}
          className="mt-3 w-full rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2 text-sm font-medium text-indigo-600 disabled:opacity-60"
        >
          {formatMessage({
            id: busy ? 'contactLink.invite.creating' : 'contactLink.invite.create',
          })}
        </button>
      </>
    )
  })()

  return (
    <section aria-labelledby="contact-link-title" className="border-t border-slate-100 pt-4">
      <h3 id="contact-link-title" className="text-sm font-medium text-slate-900">
        {formatMessage({ id: 'contactLink.title' })}
      </h3>
      {body}
      {error !== null && <FormError className="mt-2 text-sm text-red-600">{error}</FormError>}
    </section>
  )
}
