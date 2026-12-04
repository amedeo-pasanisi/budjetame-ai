import { useState, type FormEvent } from 'react'
import { useIntl } from 'react-intl'

import {
  ApiError,
  TOKEN_KEY,
  addGroupMember,
  removeGroupMember,
  renameGroupMember,
  type Group,
  type GroupMember,
  type Wallet,
} from './api'
import { FieldError } from './FieldError'
import { sameName } from './names'
import { ruleErrorMessage } from './ruleErrors'
import { fieldErrorProps, type FieldErrors } from './validation'

type MemberFormProps = {
  group: Group
  wallets: Wallet[]
  member?: GroupMember
  onChanged: (group: Group) => void
  onRemoved: (memberId: number) => void
  onCancel: () => void
}

/** The add / edit form for a Member, hosted in MemberModal (issue #139).
 *
 * Adding (ADR-0038) is one of two ways in, chosen in the Contact selector:
 * picking one of the Account's Contact Wallets — the Member takes its
 * name and the Wallet is linked — or "New contact…" and a typed name,
 * which creates the Contact Wallet at once. A typed name that one of the
 * Account's Contact Wallets already has is refused with a Field Error
 * pointing at the selector: the same person is picked, never linked or
 * renamed silently. The server holds the same rule; the form only says it
 * first, in the Account's Locale.
 *
 * Editing renames the Member in the Group — the Contact Wallet keeps its
 * own name — and offers Remove with a tap-again confirmation, since a
 * removal has no Undo. A Member an Account claimed has no Remove: that
 * Account leaves by itself.
 *
 * Field Errors appear on Save only (ADR-0029); a server refusal keeps the
 * form-level banner. */
export function MemberForm({
  group,
  wallets,
  member,
  onChanged,
  onRemoved,
  onCancel,
}: MemberFormProps) {
  const intl = useIntl()
  const { formatMessage } = intl
  const editing = member !== undefined
  const contacts = wallets.filter((wallet) => wallet.type === 'contact' && !wallet.frozen)
  // A Contact Wallet stands for one Member of a Group: the ones already
  // linked here cannot be picked again.
  const linked = new Set(group.members.map((existing) => existing.wallet_id))
  const pickable = contacts
    .filter((wallet) => !linked.has(wallet.id))
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base' }))

  // '' is "New contact…": the name is typed. Otherwise a Contact Wallet id.
  const [walletId, setWalletId] = useState('')
  const [name, setName] = useState(member?.name ?? '')
  const [errors, setErrors] = useState<FieldErrors>({})
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [confirmingRemove, setConfirmingRemove] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [removeError, setRemoveError] = useState<string | null>(null)

  const picked = pickable.find((wallet) => String(wallet.id) === walletId)
  const typing = editing || picked === undefined

  const memberNameTaken = (candidate: string) =>
    group.members.some(
      (existing) => existing.id !== member?.id && sameName(existing.name, candidate),
    )

  const validate = (): FieldErrors => {
    const found: FieldErrors = {}
    if (!typing && picked !== undefined) {
      if (memberNameTaken(picked.name)) {
        found.contact = formatMessage({ id: 'memberForm.validation.memberExists' })
      }
      return found
    }
    if (name.trim() === '') {
      found.name = formatMessage({ id: 'txForm.validation.nameEmpty' })
    } else if (memberNameTaken(name)) {
      found.name = formatMessage({ id: 'memberForm.validation.memberExists' })
    } else if (!editing) {
      const existing = contacts.find((wallet) => sameName(wallet.name, name))
      if (existing !== undefined) {
        found.name = formatMessage(
          { id: 'memberForm.validation.contactExists' },
          { name: existing.name },
        )
      }
    }
    return found
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const fieldErrors = validate()
    setErrors(fieldErrors)
    if (Object.keys(fieldErrors).length > 0) return
    setSubmitting(true)
    setError(null)
    const fallback = formatMessage({
      id: editing ? 'memberForm.error.rename' : 'memberForm.error.add',
    })
    try {
      const token = localStorage.getItem(TOKEN_KEY) ?? ''
      const changed = editing
        ? await renameGroupMember(token, group.id, member.id, name.trim())
        : await addGroupMember(
            token,
            group.id,
            picked !== undefined ? { walletId: picked.id } : { name: name.trim() },
          )
      onChanged(changed)
    } catch (err) {
      // A taken name is the 409; a broken rule (422) is said from the
      // catalog, never in the server's English (issue #138).
      setError(
        err instanceof ApiError && err.status === 409
          ? formatMessage({ id: 'memberForm.error.conflict' })
          : ruleErrorMessage(intl, err, fallback),
      )
    } finally {
      setSubmitting(false)
    }
  }

  const handleRemove = async () => {
    if (member === undefined) return
    if (!confirmingRemove) {
      setConfirmingRemove(true)
      setRemoveError(null)
      return
    }
    setRemoving(true)
    setRemoveError(null)
    try {
      const token = localStorage.getItem(TOKEN_KEY) ?? ''
      await removeGroupMember(token, group.id, member.id)
      onRemoved(member.id)
    } catch {
      setRemoveError(formatMessage({ id: 'memberForm.remove.error' }))
      setConfirmingRemove(false)
    } finally {
      setRemoving(false)
    }
  }

  const controlClass =
    'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none'

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-4">
      {!editing && (
        <div>
          <label htmlFor="member-contact" className="block text-sm font-medium text-slate-700">
            {formatMessage({ id: 'memberForm.contact' })}
          </label>
          <select
            id="member-contact"
            value={walletId}
            onChange={(event) => setWalletId(event.target.value)}
            {...fieldErrorProps('contact', errors)}
            className={controlClass}
          >
            <option value="">{formatMessage({ id: 'memberForm.contact.new' })}</option>
            {pickable.map((wallet) => (
              <option key={wallet.id} value={wallet.id}>
                {wallet.name}
              </option>
            ))}
          </select>
          <FieldError field="contact" errors={errors} />
        </div>
      )}

      {typing && (
        <div>
          <label htmlFor="member-name" className="block text-sm font-medium text-slate-700">
            {formatMessage({ id: 'memberForm.name' })}
          </label>
          <input
            id="member-name"
            type="text"
            maxLength={80}
            value={name}
            onChange={(event) => setName(event.target.value)}
            {...fieldErrorProps('name', errors)}
            className={controlClass}
          />
          <FieldError field="name" errors={errors} />
          <p className="mt-1 text-xs text-slate-500">
            {formatMessage({ id: editing ? 'memberForm.rename.hint' : 'memberForm.name.hint' })}
          </p>
        </div>
      )}

      {error !== null && <p className="text-sm text-red-600">{error}</p>}

      <div className="flex gap-3">
        <button
          type="submit"
          disabled={submitting || removing}
          className="flex-1 rounded-lg bg-indigo-600 px-4 py-2 font-medium text-white disabled:opacity-60"
        >
          {formatMessage({
            id: submitting
              ? 'memberForm.saving'
              : editing
                ? 'memberForm.save'
                : 'memberForm.add',
          })}
        </button>
        <button
          type="button"
          onClick={onCancel}
          disabled={submitting}
          className="rounded-lg border border-slate-300 px-4 py-2 font-medium text-slate-600"
        >
          {formatMessage({ id: 'txForm.cancel' })}
        </button>
      </div>

      {editing && !member.claimed && (
        <div className="border-t border-slate-100 pt-4">
          <h3 className="text-sm font-medium text-slate-900">
            {formatMessage({ id: 'memberForm.remove.title' })}
          </h3>
          <p className="mt-1 text-xs text-slate-500">
            {formatMessage({ id: 'memberForm.remove.hint' })}
          </p>
          {removeError !== null && <p className="mt-2 text-sm text-red-600">{removeError}</p>}
          <button
            type="button"
            onClick={handleRemove}
            disabled={removing || submitting}
            className={`mt-3 w-full rounded-lg border px-4 py-2 text-sm font-medium disabled:opacity-60 ${
              confirmingRemove
                ? 'border-red-600 bg-red-600 text-white'
                : 'border-red-200 text-red-600'
            }`}
          >
            {formatMessage({
              id: removing
                ? 'memberForm.remove.removing'
                : confirmingRemove
                  ? 'memberForm.remove.confirm'
                  : 'memberForm.remove.button',
            })}
          </button>
        </div>
      )}
    </form>
  )
}
