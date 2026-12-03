import { useEffect, useState } from 'react'
import { useIntl } from 'react-intl'

import {
  TOKEN_KEY,
  fetchGroup,
  fetchWallets,
  type Group,
  type GroupMember,
  type Wallet,
} from './api'
import { useDataVersion } from './api/dataVersion'
import { GroupInvitationSection } from './GroupInvitationSection'
import { MemberLinkPrompt } from './MemberLinkPrompt'
import { MemberModal } from './MemberModal'

/** The Member modal's draft: add a Member, or edit (rename, remove) one.
 * Null means the modal is closed. */
type ModalDraft = { kind: 'add' } | { kind: 'edit'; member: GroupMember }

/** A Group's own page (issue #139, CONTEXT.md "Groups are a section of the
 * Wallets screen, each opening into its own page; they are not a tab"):
 * the Wallets screen renders it in place of its list. At this stage it
 * holds the Members, in the Group's Member order — the order the leftover
 * cents of an equal split follow, so it is never re-sorted here. A Member
 * is its name and whether an Account claimed it (ADR-0037): never an
 * email. Adding, renaming and removing happen in the Member modal.
 *
 * Since issue #140 the page also holds the Group's invitation link (copy,
 * revoke) and, under a Member the Account has no Contact Wallet for yet,
 * the question that resolves it: every other Member is one of the
 * Account's Contact Wallets, and a name the Account already uses is never
 * reused silently (ADR-0038). Opening the page is what catches the Account
 * up with Members others added.
 *
 * The page reads the Account's Wallets too: adding a Member means picking
 * one of the Contact Wallets or typing a new name (ADR-0038), and the
 * form needs them for both. */
export function GroupScreen({ groupId, onBack }: { groupId: number; onBack: () => void }) {
  const { formatMessage } = useIntl()
  const token = localStorage.getItem(TOKEN_KEY) ?? ''
  const [group, setGroup] = useState<Group | null>(null)
  const [wallets, setWallets] = useState<Wallet[]>([])
  const [loadError, setLoadError] = useState(false)
  const [modal, setModal] = useState<ModalDraft | null>(null)
  // The cache clock (ADR-0022): a write anywhere — a Member added here
  // creates a Contact Wallet — re-fetches both reads in the background.
  const dataVersion = useDataVersion()

  useEffect(() => {
    let cancelled = false
    fetchGroup(token, groupId)
      .then((data) => {
        if (!cancelled) {
          setGroup(data)
          setLoadError(false)
        }
      })
      .catch(() => {
        if (!cancelled) setLoadError(true)
      })
    // The picker's source; a failure only leaves the picker empty, typing a
    // name still works and the server judges it.
    fetchWallets(token)
      .then((data) => {
        if (!cancelled) setWallets(data)
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [token, groupId, dataVersion])

  // Every Member write answers the whole Group: show it and close.
  const handleChanged = (changed: Group) => {
    setGroup(changed)
    setModal(null)
  }

  const handleRemoved = (memberId: number) => {
    setGroup((current) =>
      current === null
        ? current
        : { ...current, members: current.members.filter((member) => member.id !== memberId) },
    )
    setModal(null)
  }

  const statusLabel = (member: GroupMember) =>
    formatMessage({
      id: member.is_me
        ? 'group.member.you'
        : member.claimed
          ? 'group.member.claimed'
          : 'group.member.unclaimed',
    })

  return (
    <>
      <button
        type="button"
        onClick={onBack}
        className="text-sm font-medium text-indigo-600"
      >
        <span aria-hidden="true">← </span>
        {formatMessage({ id: 'group.back' })}
      </button>

      {group === null ? (
        <p className={`mt-3 text-sm ${loadError ? 'text-red-600' : 'text-slate-500'}`}>
          {formatMessage({ id: loadError ? 'group.loadError' : 'group.loading' })}
        </p>
      ) : (
        <>
          <h2 className="mt-3 font-semibold text-slate-900">{group.name}</h2>

          <section aria-labelledby="group-members" className="mt-5">
            <div className="flex items-center justify-between">
              <h3 id="group-members" className="text-sm font-medium text-slate-700">
                {formatMessage({ id: 'group.members' })}
              </h3>
              <button
                type="button"
                onClick={() => setModal({ kind: 'add' })}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white"
              >
                {formatMessage({ id: 'group.addMember' })}
              </button>
            </div>
            <ul className="mt-2 space-y-3">
              {group.members.map((member) => (
                <li key={member.id}>
                  <div className="flex items-center rounded-2xl border border-slate-200 bg-white shadow-sm">
                    <span className="min-w-0 flex-1 py-3 pl-4 pr-2">
                      <span className="block truncate font-medium text-slate-900">
                        {member.name}
                      </span>
                      <span className="block text-xs text-slate-500">{statusLabel(member)}</span>
                    </span>
                    <button
                      type="button"
                      aria-label={formatMessage(
                        { id: 'group.member.editLabel' },
                        { name: member.name },
                      )}
                      onClick={() => setModal({ kind: 'edit', member })}
                      className="mr-1.5 grid h-9 w-9 shrink-0 place-items-center rounded-full text-lg text-slate-400 hover:text-slate-700"
                    >
                      ✎
                    </button>
                  </div>
                  {!member.is_me && member.wallet_id === null && (
                    <MemberLinkPrompt
                      key={member.match_wallet_id ?? 'name'}
                      group={group}
                      member={member}
                      wallets={wallets}
                      onChanged={handleChanged}
                    />
                  )}
                </li>
              ))}
            </ul>
          </section>

          <GroupInvitationSection group={group} onChanged={handleChanged} />

          {modal !== null && (
            <MemberModal
              group={group}
              wallets={wallets}
              member={modal.kind === 'edit' ? modal.member : undefined}
              onChanged={handleChanged}
              onRemoved={handleRemoved}
              onClose={() => setModal(null)}
            />
          )}
        </>
      )}
    </>
  )
}
