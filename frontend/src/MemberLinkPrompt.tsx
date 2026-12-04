import { useState, type FormEvent } from 'react'
import { useIntl } from 'react-intl'

import {
  ApiError,
  TOKEN_KEY,
  resolveGroupMember,
  type Group,
  type GroupMember,
  type MemberLinkInput,
  type Wallet,
} from './api'
import { FieldError } from './FieldError'
import { sameName } from './names'
import { ruleErrorMessage } from './ruleErrors'
import { fieldErrorProps, type FieldErrors } from './validation'

/** The question of an unresolved Member, on the Group page under its row
 * (issue #140, ADR-0038). Joining a Group, or someone adding a Member,
 * gives the Account a Contact Wallet named after that person — unless one
 * of its Wallets already has the name. Then nothing is reused or renamed
 * silently: the Account says whether its Contact Wallet of that name is
 * the same person (the Wallet is linked as it is) or someone else (it
 * types the name of a new Contact Wallet). When the name is held by a
 * Wallet that cannot be a person at all — another type, or a frozen one —
 * there is no "same person" to offer, only the new name.
 *
 * A Restore asks a third way (issue #150): it replaced every Wallet, and a
 * Member whose name none of the restored Contact Wallets has is not given
 * a new one silently. The name is free, so the Account picks which of its
 * Contact Wallets that person is, or creates a new one — named after the
 * Member unless it says otherwise.
 *
 * The Member keeps its name in the Group either way; only the Account's
 * own Wallet is called otherwise. Field Errors appear on Save only
 * (ADR-0029); a server refusal shows beneath the form. */
export function MemberLinkPrompt({
  group,
  member,
  wallets,
  onChanged,
}: {
  group: Group
  member: GroupMember
  /** The Account's active Wallets: the matching one is named in the
   * question, and a typed name is checked against all of them. */
  wallets: Wallet[]
  onChanged: (group: Group) => void
}) {
  const intl = useIntl()
  const { formatMessage } = intl
  const match =
    member.match_wallet_id === null
      ? undefined
      : wallets.find((wallet) => wallet.id === member.match_wallet_id)
  const hasMatch = member.match_wallet_id !== null
  // No match and no Wallet of mine with the name: the Wallet this Member
  // had is gone (a Restore), and any Contact Wallet not yet standing for a
  // Member of this Group may be that person.
  const nameFree = !hasMatch && !wallets.some((wallet) => sameName(wallet.name, member.name))
  const inGroup = new Set(group.members.map((other) => other.wallet_id))
  const candidates = nameFree
    ? wallets.filter((wallet) => wallet.type === 'contact' && !inGroup.has(wallet.id))
    : []
  const picking = candidates.length > 0
  // With a match, or Wallets to pick from, the question comes first and
  // the name field only after "Someone else" / "New wallet". Otherwise the
  // name is all there is to ask. Both are derived on each render: the
  // Account's Wallets may arrive after the Group does.
  const [choseNaming, setNaming] = useState(false)
  const naming = choseNaming || (!hasMatch && !picking)
  const [typedName, setName] = useState<string | null>(null)
  const name = typedName ?? (nameFree ? member.name : '')
  const [pickedId, setPickedId] = useState<number | null>(null)
  const [errors, setErrors] = useState<FieldErrors>({})
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const field = `member-link-${member.id}`
  const pickField = `member-link-pick-${member.id}`
  const picked = candidates.find((wallet) => wallet.id === pickedId) ?? candidates[0]

  const answer = async (input: MemberLinkInput) => {
    setSubmitting(true)
    setError(null)
    const fallback = formatMessage({ id: 'group.link.error' })
    try {
      const token = localStorage.getItem(TOKEN_KEY) ?? ''
      onChanged(await resolveGroupMember(token, group.id, member.id, input))
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 409
          ? formatMessage({ id: 'group.link.validation.taken' })
          : ruleErrorMessage(intl, err, fallback),
      )
    } finally {
      setSubmitting(false)
    }
  }

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const found: FieldErrors = {}
    if (name.trim() === '') {
      found[field] = formatMessage({ id: 'txForm.validation.nameEmpty' })
    } else if (wallets.some((wallet) => sameName(wallet.name, name))) {
      found[field] = formatMessage({ id: 'group.link.validation.taken' })
    }
    setErrors(found)
    if (Object.keys(found).length > 0) return
    void answer({ name: name.trim() })
  }

  return (
    <div
      role="group"
      aria-label={formatMessage({ id: 'group.link.label' }, { member: member.name })}
      className="mt-2 rounded-2xl border border-amber-200 bg-amber-50 p-3"
    >
      <p className="text-sm text-slate-700">
        {hasMatch
          ? formatMessage(
              { id: 'group.link.question' },
              { wallet: match?.name ?? member.name, member: member.name },
            )
          : formatMessage(
              {
                id: picking
                  ? 'group.link.which'
                  : nameFree
                    ? 'group.link.none'
                    : 'group.link.nameTaken',
              },
              { member: member.name },
            )}
      </p>

      {picking && !naming && (
        <div className="mt-2">
          <label htmlFor={pickField} className="block text-sm font-medium text-slate-700">
            {formatMessage({ id: 'group.link.pick' })}
          </label>
          <select
            id={pickField}
            value={picked.id}
            onChange={(event) => setPickedId(Number(event.target.value))}
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:border-indigo-500 focus:outline-none"
          >
            {candidates.map((wallet) => (
              <option key={wallet.id} value={wallet.id}>
                {wallet.name}
              </option>
            ))}
          </select>
          <div className="mt-2 flex gap-3">
            <button
              type="button"
              disabled={submitting}
              onClick={() => answer({ walletId: picked.id })}
              className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-60"
            >
              {formatMessage({ id: 'group.link.link' })}
            </button>
            <button
              type="button"
              disabled={submitting}
              onClick={() => {
                setNaming(true)
                setError(null)
              }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-600"
            >
              {formatMessage({ id: 'group.link.new' })}
            </button>
          </div>
        </div>
      )}

      {hasMatch && !naming && (
        <div className="mt-2 flex gap-3">
          <button
            type="button"
            disabled={submitting}
            onClick={() => answer({ walletId: member.match_wallet_id as number })}
            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-60"
          >
            {formatMessage({ id: 'group.link.same' })}
          </button>
          <button
            type="button"
            disabled={submitting}
            onClick={() => {
              setNaming(true)
              setError(null)
            }}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-600"
          >
            {formatMessage({ id: 'group.link.other' })}
          </button>
        </div>
      )}

      {naming && (
        <form onSubmit={handleSubmit} noValidate className="mt-2">
          <label htmlFor={field} className="block text-sm font-medium text-slate-700">
            {formatMessage({ id: 'group.link.walletName' }, { member: member.name })}
          </label>
          <input
            id={field}
            type="text"
            maxLength={80}
            value={name}
            onChange={(event) => setName(event.target.value)}
            {...fieldErrorProps(field, errors)}
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:border-indigo-500 focus:outline-none"
          />
          <FieldError field={field} errors={errors} />
          <button
            type="submit"
            disabled={submitting}
            className="mt-2 rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-60"
          >
            {formatMessage({ id: submitting ? 'memberForm.saving' : 'group.link.create' })}
          </button>
        </form>
      )}

      {error !== null && <p className="mt-2 text-sm text-red-600">{error}</p>}
    </div>
  )
}
