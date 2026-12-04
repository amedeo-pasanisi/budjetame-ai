import { useEffect, useState } from 'react'
import { useIntl } from 'react-intl'

import {
  TOKEN_KEY,
  fetchCategories,
  fetchGroup,
  fetchWallets,
  formatEuros,
  formatLedgerDate,
  formatSignedEuros,
  type Category,
  type Group,
  type GroupMember,
  type SharedExpense,
  type TallyRow,
  type Wallet,
} from './api'
import { useDataVersion } from './api/dataVersion'
import { GroupInvitationSection } from './GroupInvitationSection'
import { GroupLeaveSection } from './GroupLeaveSection'
import { GroupModal } from './GroupModal'
import { MemberLinkPrompt } from './MemberLinkPrompt'
import { MemberModal } from './MemberModal'
import { SharedExpenseModal } from './SharedExpenseModal'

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
 * form needs them for both.
 *
 * Since issue #141 the page lists the Group's Shared Expenses, newest day
 * first — day, amount, Description, who paid, each Share and who entered
 * it, all Member names — and enters one the Account paid through the
 * Shared Expense modal, which needs the Account's Wallets and Categories
 * for its own side (ADR-0039).
 *
 * Since issue #144 each Shared Expense says every Member's side in one
 * word — pending, Approved, not concerned, not on the app — which is all
 * the page tells about another Account's ledger (ADR-0037); the Group
 * Tally lists every pair of Members with the net of their Shares, labelled
 * as what the Group generated; and beside each other Member stands the
 * Balance of the Account's own Contact Wallet for them, the figure that is
 * really outstanding (ADR-0038).
 *
 * Since issue #143 every Shared Expense has an Edit button, whoever
 * entered it: the same modal corrects it or deletes it, and the row says
 * who last changed it when that is not who entered it.
 *
 * The Group's name has an Edit button beside it: any Account in the Group
 * renames it for everyone (issue #138).
 *
 * Since issue #145 the page ends with Leave: the Account releases its
 * claim and is taken back to its Wallets, where the Group is no longer
 * listed. A Group has no Delete. */
export function GroupScreen({ groupId, onBack }: { groupId: number; onBack: () => void }) {
  const { formatMessage } = useIntl()
  const token = localStorage.getItem(TOKEN_KEY) ?? ''
  const [group, setGroup] = useState<Group | null>(null)
  const [wallets, setWallets] = useState<Wallet[]>([])
  const [loadError, setLoadError] = useState(false)
  const [categories, setCategories] = useState<Category[]>([])
  const [modal, setModal] = useState<ModalDraft | null>(null)
  // The Shared Expense modal: entering a new one, or correcting (and
  // possibly deleting) one — anyone's (issue #143). Null means closed.
  const [expenseModal, setExpenseModal] = useState<
    { kind: 'new' } | { kind: 'edit'; sharedExpense: SharedExpense } | null
  >(null)
  // Renaming the Group (issue #138): the Group modal, on this Group.
  const [renaming, setRenaming] = useState(false)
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
    // The Category of the Account's own Share; without them the Shared
    // Expense form still saves, Uncategorized.
    fetchCategories(token)
      .then((data) => {
        if (!cancelled) setCategories(data)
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
    setExpenseModal(null)
    setRenaming(false)
  }

  // A deleted Shared Expense is gone for everyone; the write also ticks
  // the cache clock, which re-reads the Group and its Tally.
  const handleExpenseDeleted = (sharedExpenseId: number) => {
    setGroup((current) =>
      current === null
        ? current
        : {
            ...current,
            shared_expenses: (current.shared_expenses ?? []).filter(
              (sharedExpense) => sharedExpense.id !== sharedExpenseId,
            ),
          },
    )
    setExpenseModal(null)
  }

  const memberName = (memberId: number | null) =>
    group?.members.find((member) => member.id === memberId)?.name ?? null

  // One pair of the Group Tally, said from the side of whoever paid more
  // for the other (ADR-0038). Never worded as a balance, a debt or what is
  // owed: it is what the Group generated, and repayments do not enter it.
  const tallyLine = (row: TallyRow) => {
    const first = memberName(row.member_id) ?? ''
    const second = memberName(row.other_member_id) ?? ''
    const net = Number.parseFloat(row.amount)
    if (net === 0) return formatMessage({ id: 'group.tally.nothing' }, { first, second })
    return formatMessage(
      { id: 'group.tally.more' },
      {
        payer: net > 0 ? first : second,
        other: net > 0 ? second : first,
        amount: formatEuros(row.amount.replace(/^-/, '')),
      },
    )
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
          <div className="mt-3 flex items-center gap-1">
            <h2 className="min-w-0 truncate font-semibold text-slate-900">{group.name}</h2>
            <button
              type="button"
              aria-label={formatMessage({ id: 'group.rename' })}
              onClick={() => setRenaming(true)}
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-lg text-slate-400 hover:text-slate-700"
            >
              ✎
            </button>
          </div>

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
                      <span className="block text-xs text-slate-500">
                        {statusLabel(member)}
                        {member.wallet_balance != null && (
                          <>
                            {' · '}
                            {formatMessage(
                              { id: 'group.member.walletBalance' },
                              { amount: formatSignedEuros(member.wallet_balance) },
                            )}
                          </>
                        )}
                      </span>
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

          <section aria-labelledby="group-shared-expenses" className="mt-6">
            <div className="flex items-center justify-between">
              <h3 id="group-shared-expenses" className="text-sm font-medium text-slate-700">
                {formatMessage({ id: 'group.sharedExpenses' })}
              </h3>
              <button
                type="button"
                onClick={() => setExpenseModal({ kind: 'new' })}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white"
              >
                {formatMessage({ id: 'group.newSharedExpense' })}
              </button>
            </div>
            {(group.shared_expenses ?? []).length === 0 ? (
              <p className="mt-2 text-sm text-slate-500">
                {formatMessage({ id: 'group.sharedExpenses.empty' })}
              </p>
            ) : (
              <ul className="mt-2 space-y-3">
                {(group.shared_expenses ?? []).map((sharedExpense) => {
                  const enteredBy = memberName(sharedExpense.entered_by_member_id)
                  // Who last changed it, when that is someone else than
                  // who entered it (issue #143).
                  const changedBy =
                    sharedExpense.changed_by_member_id !== sharedExpense.entered_by_member_id
                      ? memberName(sharedExpense.changed_by_member_id)
                      : null
                  return (
                    <li
                      key={sharedExpense.id}
                      className="rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm"
                    >
                      <div className="flex items-baseline justify-between gap-2">
                        <span className="min-w-0 flex-1 truncate font-medium text-slate-900">
                          {sharedExpense.description}
                        </span>
                        <span className="shrink-0 font-semibold text-slate-900">
                          {formatEuros(sharedExpense.amount)}
                        </span>
                        <button
                          type="button"
                          aria-label={formatMessage(
                            { id: 'group.sharedExpense.editLabel' },
                            { description: sharedExpense.description },
                          )}
                          onClick={() => setExpenseModal({ kind: 'edit', sharedExpense })}
                          className="-mr-2 grid h-7 w-7 shrink-0 place-items-center self-center rounded-full text-lg text-slate-400 hover:text-slate-700"
                        >
                          ✎
                        </button>
                      </div>
                      <p className="mt-0.5 text-xs text-slate-500">
                        {formatLedgerDate(sharedExpense.date)}
                        {' · '}
                        {formatMessage(
                          { id: 'group.sharedExpense.paidBy' },
                          { name: memberName(sharedExpense.payer_member_id) ?? '' },
                        )}
                        {enteredBy !== null && (
                          <>
                            {' · '}
                            {formatMessage(
                              { id: 'group.sharedExpense.enteredBy' },
                              { name: enteredBy },
                            )}
                          </>
                        )}
                        {changedBy !== null && (
                          <>
                            {' · '}
                            {formatMessage(
                              { id: 'group.sharedExpense.changedBy' },
                              { name: changedBy },
                            )}
                          </>
                        )}
                      </p>
                      <ul
                        aria-label={formatMessage({ id: 'group.sharedExpense.shares' })}
                        className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-600"
                      >
                        {sharedExpense.shares.map((share) => (
                          <li key={share.member_id}>
                            {memberName(share.member_id)} {formatEuros(share.amount)}
                          </li>
                        ))}
                      </ul>
                      {sharedExpense.sides !== undefined && (
                        <ul
                          aria-label={formatMessage({ id: 'group.sharedExpense.sides' })}
                          className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-500"
                        >
                          {sharedExpense.sides.map((side) => (
                            <li key={side.member_id}>
                              {formatMessage(
                                { id: 'group.sharedExpense.side' },
                                {
                                  name: memberName(side.member_id) ?? '',
                                  state: formatMessage({ id: `group.side.${side.state}` }),
                                },
                              )}
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}
          </section>

          {(group.tally ?? []).length > 0 && (
            <section aria-labelledby="group-tally" className="mt-6">
              <h3 id="group-tally" className="text-sm font-medium text-slate-700">
                {formatMessage({ id: 'group.tally' })}
              </h3>
              <p className="mt-1 text-xs text-slate-500">
                {formatMessage({ id: 'group.tally.hint' })}
              </p>
              <ul className="mt-2 divide-y divide-slate-100 rounded-2xl border border-slate-200 bg-white px-4 text-sm text-slate-700 shadow-sm">
                {(group.tally ?? []).map((row) => (
                  <li key={`${row.member_id}-${row.other_member_id}`} className="py-2">
                    {tallyLine(row)}
                  </li>
                ))}
              </ul>
            </section>
          )}

          <GroupInvitationSection group={group} onChanged={handleChanged} />

          <GroupLeaveSection group={group} onLeft={onBack} />

          {expenseModal !== null && (
            <SharedExpenseModal
              group={group}
              wallets={wallets}
              categories={categories}
              editing={expenseModal.kind === 'edit' ? expenseModal.sharedExpense : null}
              onSaved={handleChanged}
              onDeleted={handleExpenseDeleted}
              onClose={() => setExpenseModal(null)}
            />
          )}

          {renaming && (
            <GroupModal
              editing={group}
              onSaved={handleChanged}
              onClose={() => setRenaming(false)}
            />
          )}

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
