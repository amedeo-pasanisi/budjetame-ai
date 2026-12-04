import { useState, type FormEvent } from 'react'
import { useIntl } from 'react-intl'

import { TOKEN_KEY, createGroup, renameGroup, type Group } from './api'
import { FieldError } from './FieldError'
import { fieldErrorProps, type FieldErrors } from './validation'

/** Submit-and-validate (ADR-0029): the Group's name is required, and so
 * is the creator's own when the Group is being created. Returns message
 * ids keyed by field; the caller formats them. */
function validate(name: string, memberName: string, renaming: boolean): FieldErrors {
  const errors: FieldErrors = {}
  if (name.trim() === '') errors.groupName = 'txForm.validation.nameEmpty'
  if (!renaming && memberName.trim() === '') errors.memberName = 'txForm.validation.nameEmpty'
  return errors
}

/** The create form for a Group (issue #139), hosted in GroupModal: the
 * Group's name and the creator's own name in it. The creator becomes the
 * first Member, claimed by their Account, and an Account has no name of
 * its own — its email is never shown to another Account (ADR-0037) — so
 * the form asks. Field Errors appear on Save only (ADR-0029).
 *
 * With `editing` it renames that Group instead (issue #138): the name is
 * all there is to change, for everyone in it, and any Account in the
 * Group may. */
export function GroupForm({
  editing,
  onSaved,
  onCancel,
}: {
  editing?: Group
  onSaved: (group: Group) => void
  onCancel: () => void
}) {
  const { formatMessage } = useIntl()
  const renaming = editing !== undefined
  const [name, setName] = useState(editing?.name ?? '')
  const [memberName, setMemberName] = useState('')
  const [errors, setErrors] = useState<FieldErrors>({})
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const fieldErrors = Object.fromEntries(
      Object.entries(validate(name, memberName, renaming)).map(([field, id]) => [
        field,
        formatMessage({ id }),
      ]),
    )
    setErrors(fieldErrors)
    if (Object.keys(fieldErrors).length > 0) return
    setSubmitting(true)
    setError(null)
    try {
      const token = localStorage.getItem(TOKEN_KEY) ?? ''
      onSaved(
        renaming
          ? await renameGroup(token, editing.id, name.trim())
          : await createGroup(token, { name: name.trim(), memberName: memberName.trim() }),
      )
    } catch {
      setError(
        formatMessage({ id: renaming ? 'groupForm.error.rename' : 'groupForm.error.create' }),
      )
    } finally {
      setSubmitting(false)
    }
  }

  const inputClass =
    'mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none'

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-4">
      <div>
        <label htmlFor="group-name" className="block text-sm font-medium text-slate-700">
          {formatMessage({ id: 'groupForm.name' })}
        </label>
        <input
          id="group-name"
          type="text"
          maxLength={80}
          value={name}
          onChange={(event) => setName(event.target.value)}
          {...fieldErrorProps('groupName', errors)}
          className={inputClass}
        />
        <FieldError field="groupName" errors={errors} />
      </div>
      {!renaming && (
      <div>
        <label htmlFor="group-member-name" className="block text-sm font-medium text-slate-700">
          {formatMessage({ id: 'groupForm.memberName' })}
        </label>
        <input
          id="group-member-name"
          type="text"
          maxLength={80}
          value={memberName}
          onChange={(event) => setMemberName(event.target.value)}
          {...fieldErrorProps('memberName', errors)}
          className={inputClass}
        />
        <FieldError field="memberName" errors={errors} />
        <p className="mt-1 text-xs text-slate-500">
          {formatMessage({ id: 'groupForm.memberName.hint' })}
        </p>
      </div>
      )}

      {error !== null && <p className="text-sm text-red-600">{error}</p>}

      <div className="flex gap-3">
        <button
          type="submit"
          disabled={submitting}
          className="flex-1 rounded-lg bg-indigo-600 px-4 py-2 font-medium text-white disabled:opacity-60"
        >
          {formatMessage({
            id: renaming
              ? submitting
                ? 'groupForm.saving'
                : 'groupForm.save'
              : submitting
                ? 'groupForm.creating'
                : 'groupForm.create',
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
    </form>
  )
}
