import { useEffect, useState, type FormEvent } from 'react'
import { useIntl } from 'react-intl'

import {
  ApiError,
  TOKEN_KEY,
  fetchGroupInvitation,
  joinGroup,
  type GroupInvitation,
} from './api'
import { FieldError } from './FieldError'
import { Card, Screen } from './Screen'
import { fieldErrorProps, type FieldErrors } from './validation'

type LoadState =
  | { kind: 'loading' }
  | { kind: 'ready'; invitation: GroupInvitation }
  /** The link was revoked or never existed (403). */
  | { kind: 'invalid' }
  | { kind: 'error' }

/** '' until something is picked; 'new' is "I am not in the list";
 * otherwise an unclaimed Member's id. */
type Choice = '' | 'new' | number

/** The join step an invitation link leads to (issue #140, ADR-0037), shown
 * by the shell to a signed-in Account in place of the app. Before joining
 * it shows only the Group's name and the names nobody claimed yet: the
 * Account says which of them it is — the Shares already recorded for that
 * name become its own — or adds itself under a name it types, since an
 * Account has no name and its email is never shown. One Account is one
 * Member: an Account already in the Group is only led to it.
 *
 * Joining gives the Account a Contact Wallet for every other Member; the
 * names it already uses are asked about on the Group's page, where
 * `onJoined` leads (ADR-0038). Field Errors appear on Join only
 * (ADR-0029). */
export function JoinScreen({
  invitationToken,
  onJoined,
  onCancel,
}: {
  invitationToken: string
  /** Joined (or already in): open this Group's page. */
  onJoined: (groupId: number) => void
  /** Declined, or the link is dead: go on to the app. */
  onCancel: () => void
}) {
  const { formatMessage } = useIntl()
  const token = localStorage.getItem(TOKEN_KEY) ?? ''
  const [state, setState] = useState<LoadState>({ kind: 'loading' })
  const [loadVersion, setLoadVersion] = useState(0)
  const [choice, setChoice] = useState<Choice>('')
  const [name, setName] = useState('')
  const [errors, setErrors] = useState<FieldErrors>({})
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    let cancelled = false
    fetchGroupInvitation(token, invitationToken)
      .then((invitation) => {
        if (!cancelled) setState({ kind: 'ready', invitation })
      })
      .catch((err: unknown) => {
        if (cancelled) return
        setState({
          kind: err instanceof ApiError && err.status === 403 ? 'invalid' : 'error',
        })
      })
    return () => {
      cancelled = true
    }
  }, [token, invitationToken, loadVersion])

  const unclaimed = state.kind === 'ready' ? state.invitation.unclaimed_members : []
  // With nobody left to claim there is nothing to pick: only the name.
  const effectiveChoice: Choice = unclaimed.length === 0 ? 'new' : choice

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
      const group = await joinGroup(
        token,
        invitationToken,
        effectiveChoice === 'new' ? { name: name.trim() } : { memberId: effectiveChoice },
      )
      onJoined(group.id)
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setError(formatMessage({ id: 'memberForm.validation.memberExists' }))
      } else if (err instanceof ApiError && err.status === 422) {
        // The Member was claimed (or the Account joined) meanwhile: show
        // what the link offers now.
        setError(formatMessage({ id: 'join.error.claimed' }))
        setChoice('')
        setLoadVersion((version) => version + 1)
      } else if (err instanceof ApiError && err.status === 403) {
        setState({ kind: 'invalid' })
      } else {
        setError(formatMessage({ id: 'join.error' }))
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
          <p className="text-sm text-red-600">
            {formatMessage({ id: state.kind === 'invalid' ? 'join.invalid' : 'join.loadError' })}
          </p>
          <button type="button" onClick={onCancel} className={primaryClass}>
            {formatMessage({ id: 'join.continue' })}
          </button>
        </div>
      )
    }
    const { invitation } = state
    if (invitation.joined_group_id !== null) {
      const groupId = invitation.joined_group_id
      return (
        <div className="mt-4 space-y-4">
          <p className="text-sm text-slate-700">
            {formatMessage({ id: 'join.already' }, { group: invitation.group_name })}
          </p>
          <button type="button" onClick={() => onJoined(groupId)} className={primaryClass}>
            {formatMessage({ id: 'join.open' })}
          </button>
        </div>
      )
    }
    return (
      <form onSubmit={handleSubmit} noValidate className="mt-4 space-y-4">
        <p className="text-sm text-slate-700">
          {formatMessage({ id: 'join.intro' }, { group: invitation.group_name })}
        </p>

        {unclaimed.length > 0 && (
          <fieldset {...fieldErrorProps('join-choice', errors)}>
            <legend className="text-sm font-medium text-slate-700">
              {formatMessage({ id: 'join.who' })}
            </legend>
            <div className="mt-2 space-y-2">
              {unclaimed.map((member) => (
                <label key={member.id} className="flex items-center gap-2 text-slate-900">
                  <input
                    type="radio"
                    name="join-choice"
                    checked={choice === member.id}
                    onChange={() => setChoice(member.id)}
                  />
                  {member.name}
                </label>
              ))}
              <label className="flex items-center gap-2 text-slate-900">
                <input
                  type="radio"
                  name="join-choice"
                  checked={choice === 'new'}
                  onChange={() => setChoice('new')}
                />
                {formatMessage({ id: 'join.newMember' })}
              </label>
            </div>
            <FieldError field="join-choice" errors={errors} />
          </fieldset>
        )}

        {effectiveChoice === 'new' && (
          <div>
            <label htmlFor="join-name" className="block text-sm font-medium text-slate-700">
              {formatMessage({ id: 'groupForm.memberName' })}
            </label>
            <input
              id="join-name"
              type="text"
              maxLength={80}
              value={name}
              onChange={(event) => setName(event.target.value)}
              {...fieldErrorProps('join-name', errors)}
              className={controlClass}
            />
            <FieldError field="join-name" errors={errors} />
            <p className="mt-1 text-xs text-slate-500">
              {formatMessage({ id: 'groupForm.memberName.hint' })}
            </p>
          </div>
        )}

        {error !== null && <p className="text-sm text-red-600">{error}</p>}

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
