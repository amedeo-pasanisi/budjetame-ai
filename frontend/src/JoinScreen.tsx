import { useEffect, useState, type FormEvent } from 'react'
import { useIntl } from 'react-intl'

import { FormError } from './FormError'
import {
  ApiError,
  TOKEN_KEY,
  acceptContactInvitation,
  fetchContactInvitation,
  fetchWallets,
  type ContactInvitation,
  type Wallet,
} from './api'
import { FieldError } from './FieldError'
import { ruleErrorMessage } from './ruleErrors'
import { Card, Screen } from './Screen'
import { fieldErrorProps, type FieldErrors } from './validation'

type LoadState =
  | { kind: 'loading' }
  | { kind: 'ready'; invitation: ContactInvitation; wallets: Wallet[] }
  /** The link was used, revoked, or never existed (403). */
  | { kind: 'invalid' }
  /** A rule refuses this Account the invitation — its own, or from a
   * person it is already linked to: the sentence to say. */
  | { kind: 'refused'; message: string }
  | { kind: 'error' }

/** '' until something is picked; 'new' is "a new Contact wallet";
 * otherwise the id of one of the Account's Contact Wallets. */
type Choice = '' | 'new' | number

/** The join step an invitation link leads to (issue #155, ADR-0040), shown
 * by the shell to a signed-in Account in place of the app. It shows the
 * name the inviter typed — never an email — and asks which Contact Wallet
 * stands for that person: one of the Account's own active, not yet linked
 * Contact Wallets, or a new one, its name prefilled with the inviter's.
 * Nothing is matched by name: a typed name some Wallet already has is
 * refused, and the list is where an existing Wallet is picked
 * (CONTEXT.md). Field Errors appear on the submit only (ADR-0029); a
 * refusal is said from the catalog by its rule code. */
export function JoinScreen({
  invitationToken,
  onJoined,
  onCancel,
}: {
  invitationToken: string
  /** Linked: go on to the app, on the Wallets tab. */
  onJoined: (wallet: Wallet) => void
  /** Declined, or the link is dead: go on to the app. */
  onCancel: () => void
}) {
  const intl = useIntl()
  const { formatMessage } = intl
  const token = localStorage.getItem(TOKEN_KEY) ?? ''
  const [state, setState] = useState<LoadState>({ kind: 'loading' })
  const [choice, setChoice] = useState<Choice>('')
  // null until typed in: the field then shows the inviter's name.
  const [typedName, setTypedName] = useState<string | null>(null)
  const [errors, setErrors] = useState<FieldErrors>({})
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    let cancelled = false
    Promise.all([fetchContactInvitation(token, invitationToken), fetchWallets(token)])
      .then(([invitation, wallets]) => {
        if (!cancelled) setState({ kind: 'ready', invitation, wallets })
      })
      .catch((err: unknown) => {
        if (cancelled) return
        if (err instanceof ApiError && err.status === 403) {
          setState({ kind: 'invalid' })
        } else if (err instanceof ApiError && err.status === 422) {
          setState({
            kind: 'refused',
            message: ruleErrorMessage(intl, err, formatMessage({ id: 'join.invalid' })),
          })
        } else {
          setState({ kind: 'error' })
        }
      })
    return () => {
      cancelled = true
    }
    // `intl` changes identity with the Locale only; the load does not
    // depend on it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, invitationToken])

  // What can be picked: the active Contact Wallets that carry no link yet
  // (the default Wallet list leaves the Frozen ones out).
  const pickable =
    state.kind === 'ready'
      ? state.wallets.filter(
          (wallet) => wallet.type === 'contact' && !wallet.frozen && wallet.linked !== true,
        )
      : []
  // With no Contact Wallet to pick there is nothing to choose: only the name.
  const effectiveChoice: Choice = pickable.length === 0 ? 'new' : choice
  const inviterName = state.kind === 'ready' ? state.invitation.inviter_name : ''
  const name = typedName ?? inviterName

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const found: FieldErrors = {}
    if (effectiveChoice === '') {
      found['join-choice'] = formatMessage({ id: 'join.validation.pick' })
    } else if (effectiveChoice === 'new' && name.trim() === '') {
      found['join-name'] = formatMessage({ id: 'txForm.validation.nameEmpty' })
    }
    setErrors(found)
    if (Object.keys(found).length > 0 || effectiveChoice === '') return
    setSubmitting(true)
    setError(null)
    try {
      const wallet = await acceptContactInvitation(
        token,
        invitationToken,
        effectiveChoice === 'new' ? { name: name.trim() } : { walletId: effectiveChoice },
      )
      onJoined(wallet)
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setError(formatMessage({ id: 'join.error.nameTaken' }))
      } else if (err instanceof ApiError && err.status === 403) {
        // Used or revoked while the step was open.
        setState({ kind: 'invalid' })
      } else {
        setError(ruleErrorMessage(intl, err, formatMessage({ id: 'join.error' })))
      }
    } finally {
      setSubmitting(false)
    }
  }

  const controlClass =
    'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none'
  const primaryClass =
    'w-full rounded-lg bg-indigo-600 px-4 py-2 font-medium text-white disabled:opacity-60'
  const secondaryClass =
    'w-full rounded-lg border border-slate-300 px-4 py-2 font-medium text-slate-600'

  const body = (() => {
    if (state.kind === 'loading') {
      return (
        <p className="mt-4 text-sm text-slate-500">{formatMessage({ id: 'join.loading' })}</p>
      )
    }
    if (state.kind !== 'ready') {
      return (
        <div className="mt-4 space-y-4">
          <FormError>
            {state.kind === 'refused'
              ? state.message
              : formatMessage({
                  id: state.kind === 'invalid' ? 'join.invalid' : 'join.loadError',
                })}
          </FormError>
          <button type="button" onClick={onCancel} className={primaryClass}>
            {formatMessage({ id: 'join.continue' })}
          </button>
        </div>
      )
    }
    return (
      <form onSubmit={handleSubmit} noValidate className="mt-4 space-y-4">
        <p className="text-sm text-slate-700">
          {formatMessage({ id: 'join.intro' }, { name: inviterName })}
        </p>
        <p className="text-xs text-slate-500">
          {formatMessage({ id: 'join.intro.hint' }, { name: inviterName })}
        </p>

        {pickable.length > 0 && (
          <fieldset {...fieldErrorProps('join-choice', errors)}>
            <legend className="text-sm font-medium text-slate-700">
              {formatMessage({ id: 'join.which' }, { name: inviterName })}
            </legend>
            <div className="mt-2 space-y-2">
              {pickable.map((wallet) => (
                <label key={wallet.id} className="flex items-center gap-2 text-slate-900">
                  <input
                    type="radio"
                    name="join-choice"
                    checked={choice === wallet.id}
                    onChange={() => setChoice(wallet.id)}
                  />
                  {wallet.name}
                </label>
              ))}
              <label className="flex items-center gap-2 text-slate-900">
                <input
                  type="radio"
                  name="join-choice"
                  checked={choice === 'new'}
                  onChange={() => setChoice('new')}
                />
                {formatMessage({ id: 'join.newWallet' })}
              </label>
            </div>
            <FieldError field="join-choice" errors={errors} />
          </fieldset>
        )}

        {effectiveChoice === 'new' && (
          <div>
            <label htmlFor="join-name" className="block text-sm font-medium text-slate-700">
              {formatMessage({ id: 'join.name' })}
            </label>
            <input
              id="join-name"
              type="text"
              maxLength={80}
              value={name}
              onChange={(event) => setTypedName(event.target.value)}
              {...fieldErrorProps('join-name', errors)}
              className={controlClass}
            />
            <FieldError field="join-name" errors={errors} />
          </div>
        )}

        {error !== null && <FormError>{error}</FormError>}

        <button type="submit" disabled={submitting} className={primaryClass}>
          {formatMessage({ id: submitting ? 'join.joining' : 'join.submit' })}
        </button>
        <button type="button" onClick={onCancel} disabled={submitting} className={secondaryClass}>
          {formatMessage({ id: 'join.cancel' })}
        </button>
      </form>
    )
  })()

  return (
    <Screen>
      <Card>
        <h1 className="text-2xl font-semibold text-slate-900">
          {formatMessage({ id: 'app.brand' })}
        </h1>
        <p className="mt-1 text-sm text-slate-500">{formatMessage({ id: 'join.title' })}</p>
        {body}
      </Card>
    </Screen>
  )
}
