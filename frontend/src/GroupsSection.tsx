import { useEffect, useState } from 'react'
import { useIntl } from 'react-intl'

import { TOKEN_KEY, fetchGroups, type GroupSummary } from './api'
import { useDataVersion } from './api/dataVersion'
import { GroupModal } from './GroupModal'

/** The Groups section of the Wallets screen (issue #139; CONTEXT.md:
 * "Groups are a section of the Wallets screen, each opening into its own
 * page; they are not a tab"): the Groups the Account has a claim in,
 * oldest first as the API lists them, below the Wallets they are made of.
 * A row opens the Group's page; New group asks for its name and the
 * creator's own name in it, then opens the new Group so Members can be
 * added at once. The section is always there, also with no Wallet and no
 * Group: it is the only door to creating one. */
export function GroupsSection({ onOpen }: { onOpen: (groupId: number) => void }) {
  const { formatMessage } = useIntl()
  const token = localStorage.getItem(TOKEN_KEY) ?? ''
  const [groups, setGroups] = useState<GroupSummary[] | null>(null)
  const [loadError, setLoadError] = useState(false)
  const [creating, setCreating] = useState(false)
  // The cache clock (ADR-0022): a Member added on a Group's page changes
  // the count shown here.
  const dataVersion = useDataVersion()

  useEffect(() => {
    let cancelled = false
    fetchGroups(token)
      .then((data) => {
        if (!cancelled) {
          setGroups(data)
          setLoadError(false)
        }
      })
      .catch(() => {
        if (!cancelled) setLoadError(true)
      })
    return () => {
      cancelled = true
    }
  }, [token, dataVersion])

  return (
    <section aria-labelledby="wallets-groups" className="mt-5">
      <div className="flex items-center justify-between">
        <h3 id="wallets-groups" className="text-sm font-medium text-slate-700">
          {formatMessage({ id: 'groups.section' })}
        </h3>
        <button
          type="button"
          onClick={() => setCreating(true)}
          className="rounded-lg border border-indigo-200 px-3 py-1 text-sm font-medium text-indigo-600"
        >
          {formatMessage({ id: 'groups.newGroup' })}
        </button>
      </div>

      {loadError && (
        <p className="mt-2 text-sm text-red-600">{formatMessage({ id: 'groups.loadError' })}</p>
      )}

      {groups !== null && groups.length === 0 && (
        <p className="mt-2 text-sm text-slate-500">{formatMessage({ id: 'groups.empty' })}</p>
      )}

      {groups !== null && groups.length > 0 && (
        <ul className="mt-2 space-y-3">
          {groups.map((group) => (
            <li key={group.id}>
              <button
                type="button"
                onClick={() => onOpen(group.id)}
                className="flex w-full items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-3 text-left shadow-sm"
              >
                <span className="min-w-0 truncate font-medium text-slate-900">{group.name}</span>
                <span className="shrink-0 text-xs text-slate-500">
                  {formatMessage({ id: 'groups.memberCount' }, { count: group.member_count })}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {creating && (
        <GroupModal
          onCreated={(group) => {
            setCreating(false)
            onOpen(group.id)
          }}
          onClose={() => setCreating(false)}
        />
      )}
    </section>
  )
}
