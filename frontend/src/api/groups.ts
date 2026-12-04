/** Groups resource (issue #139, ADR-0037/0038): the Groups the Account has
 * a claim in, a Group's page and its Members. A Group is shared data — the
 * one exception to Account isolation — so a Member is only ever its name,
 * its position in the Member order and whether an Account claimed it;
 * `is_me` and `wallet_id` are the caller's own facts (am I the claimer,
 * and which of my Contact Wallets stands for this Member). */

import { request } from './transport'

export type GroupSummary = {
  id: number
  name: string
  member_count: number
}

export type GroupMember = {
  id: number
  name: string
  position: number
  claimed: boolean
  is_me: boolean
  /** The caller's Contact Wallet for this Member: null for the caller's
   * own Member and while the Member is unresolved for the caller. */
  wallet_id: number | null
  /** The question of an unresolved Member (issue #140, ADR-0038): the
   * caller's Contact Wallet of the same name, to confirm as the same
   * person or not. Null when resolved, and when the name is held by a
   * Wallet that cannot stand for a Member — then only another Wallet name
   * can be typed. */
  match_wallet_id: number | null
  /** The Balance of that Contact Wallet in the caller's own ledger (issue
   * #144, ADR-0038): what is really outstanding between the two, across
   * every Group and outside them. Null where `wallet_id` is. */
  wallet_balance?: string | null
}

/** Where one Member's side of a Shared Expense stands (issue #144): the
 * one word an Account learns about another Account's ledger. `unclaimed`
 * is a Member no Account claimed — not on the app. */
export type SideState = 'pending' | 'approved' | 'not_concerned' | 'unclaimed'

export type Side = { member_id: number; state: SideState }

/** One pair's Group Tally (issue #144, ADR-0038): what `member_id` paid
 * for `other_member_id`'s Shares in this Group minus the reverse — above
 * zero when the first paid more for the second. What the Group generated,
 * never what is outstanding: repayments do not enter it. */
export type TallyRow = { member_id: number; other_member_id: number; amount: string }

export type Group = {
  id: number
  name: string
  /** The secret of the Group's one invitation link (issue #140); the link
   * itself is built by `invitationLink.ts`. */
  invitation_token: string
  members: GroupMember[]
  /** The Group's Shared Expenses, newest day first (issue #141). */
  shared_expenses?: SharedExpense[]
  /** Every pair of Members once, the earlier in Member order first (issue
   * #144). */
  tally?: TallyRow[]
}

/** One Member's Share of a Shared Expense, exact to the cent. */
export type Share = { member_id: number; amount: string }

/** What a Member paid for the Group (issue #141, ADR-0039): the same for
 * every Account in it. Payer, author and Shares are Members — names, never
 * Accounts; the author is null once that Member was removed. */
export type SharedExpense = {
  id: number
  /** The Europe/Rome calendar day, `YYYY-MM-DD`. */
  date: string
  amount: string
  description: string
  payer_member_id: number
  entered_by_member_id: number | null
  changed_by_member_id: number | null
  /** In the Group's Member order. */
  shares: Share[]
  /** Every Member's side, in the Group's Member order (issue #144). */
  sides?: Side[]
}

/** A Shared Expense as the form enters it (issues #141, #142): paid by any
 * Member, for `memberIds` — split equally among them, unless `shares`
 * gives each one's Share typed by hand (then it is `shares` that is sent,
 * and they must sum to the amount). `walletId` and `categoryId` are the
 * author's own side when the author paid — the Wallet the money left and
 * the Category of their own Share — and reach nobody else; null when
 * someone else paid. */
export type SharedExpenseInput = {
  date: string
  amount: string
  description: string
  payerMemberId: number
  memberIds: number[]
  shares?: { memberId: number; amount: string }[]
  walletId: number | null
  categoryId: number | null
}

/** What an invitation link shows before joining: the Group's name and its
 * unclaimed Member names, nothing else. `joined_group_id` is set when the
 * caller is already in the Group. */
export type GroupInvitation = {
  group_name: string
  unclaimed_members: { id: number; name: string }[]
  joined_group_id: number | null
}

/** How an Account joins: by claiming an unclaimed Member, or under a new
 * name it types. */
export type GroupJoinInput = { memberId: number } | { name: string }

/** The answer to "same person?" for an unresolved Member: link the
 * existing Contact Wallet, or name a new one for someone else. */
export type MemberLinkInput = { walletId: number } | { name: string }

/** How a Member is added (ADR-0038): by picking one of the caller's
 * Contact Wallets, or by typing a name — the Contact Wallet is then
 * created at once. */
export type GroupMemberInput = { walletId: number } | { name: string }

export async function fetchGroups(token: string): Promise<GroupSummary[]> {
  const response = await request('/groups', {
    token,
    errorMessage: 'Could not load groups',
  })
  return (await response.json()) as GroupSummary[]
}

/** Create a Group: the caller becomes its first Member, claimed by their
 * Account, under `memberName` — the name the others will see instead of
 * an email. */
export async function createGroup(
  token: string,
  input: { name: string; memberName: string },
): Promise<Group> {
  const response = await request('/groups', {
    method: 'POST',
    token,
    json: { name: input.name, member_name: input.memberName },
    errorMessage: 'Could not create group',
  })
  return (await response.json()) as Group
}

export async function fetchGroup(token: string, groupId: number): Promise<Group> {
  const response = await request(`/groups/${groupId}`, {
    token,
    errorMessage: 'Could not load group',
  })
  return (await response.json()) as Group
}

/** Rename the Group for everyone in it (issue #138); answers the whole
 * Group. Any Account in it may. */
export async function renameGroup(token: string, groupId: number, name: string): Promise<Group> {
  const response = await request(`/groups/${groupId}`, {
    method: 'PATCH',
    token,
    json: { name },
    errorMessage: 'Could not rename group',
  })
  return (await response.json()) as Group
}

/** Add a Member; answers the whole Group. A typed name that is already one
 * of the caller's Contact Wallets, or a name a Member already has, is a
 * 409. */
export async function addGroupMember(
  token: string,
  groupId: number,
  input: GroupMemberInput,
): Promise<Group> {
  const response = await request(`/groups/${groupId}/members`, {
    method: 'POST',
    token,
    json: 'walletId' in input ? { wallet_id: input.walletId } : { name: input.name },
    errorMessage: 'Could not add member',
  })
  return (await response.json()) as Group
}

/** Rename a Member in the Group; no Contact Wallet is renamed. */
export async function renameGroupMember(
  token: string,
  groupId: number,
  memberId: number,
  name: string,
): Promise<Group> {
  const response = await request(`/groups/${groupId}/members/${memberId}`, {
    method: 'PATCH',
    token,
    json: { name },
    errorMessage: 'Could not rename member',
  })
  return (await response.json()) as Group
}

/** Remove a Member; the Contact Wallets that stood for it stay. */
export async function removeGroupMember(
  token: string,
  groupId: number,
  memberId: number,
): Promise<void> {
  await request(`/groups/${groupId}/members/${memberId}`, {
    method: 'DELETE',
    token,
    errorMessage: 'Could not remove member',
  })
}

/** Answer "same person?" for an unresolved Member (ADR-0038); answers the
 * whole Group. A typed Wallet name already in use is a 409. */
export async function resolveGroupMember(
  token: string,
  groupId: number,
  memberId: number,
  input: MemberLinkInput,
): Promise<Group> {
  const response = await request(`/groups/${groupId}/members/${memberId}/link`, {
    method: 'POST',
    token,
    json: 'walletId' in input ? { wallet_id: input.walletId } : { name: input.name },
    errorMessage: 'Could not link member',
  })
  return (await response.json()) as Group
}

/** The wire body of a Shared Expense, as the create endpoint and the
 * Approve of a Draft Shared Expense (issue #149) both take it. */
export function sharedExpenseBody(input: SharedExpenseInput): Record<string, unknown> {
  return {
    date: input.date,
    amount: input.amount,
    description: input.description,
    payer_member_id: input.payerMemberId,
    ...(input.shares !== undefined
      ? {
          shares: input.shares.map((share) => ({
            member_id: share.memberId,
            amount: share.amount,
          })),
        }
      : { member_ids: input.memberIds }),
    wallet_id: input.walletId,
    category_id: input.categoryId,
  }
}

/** Enter a Shared Expense (issues #141, #142); answers the whole Group.
 * Paid by the caller, their own Transactions exist at once and every other
 * Account it was for receives a Draft Transaction; paid by another Member,
 * everyone it concerns — the caller too — receives Drafts and no ledger
 * changes. A broken rule is a 422 whose message is the server's. */
export async function createSharedExpense(
  token: string,
  groupId: number,
  input: SharedExpenseInput,
): Promise<Group> {
  const response = await request(`/groups/${groupId}/shared-expenses`, {
    method: 'POST',
    token,
    json: sharedExpenseBody(input),
    errorMessage: 'Could not save shared expense',
    readDetail: true,
  })
  return (await response.json()) as Group
}

/** Correct a Shared Expense, one's own or anyone's (issue #143); answers
 * the whole Group. The whole of it is sent, as on entering it. The
 * caller's own Transactions for it change at once; an Account that already
 * Approved is proposed a replacement, or a removal. `walletId` and
 * `categoryId` null keep the Wallet and Category of the caller's own
 * Transactions; the Wallet is needed when the caller becomes the payer. A
 * broken rule is a 422 whose message is the server's. */
export async function updateSharedExpense(
  token: string,
  groupId: number,
  sharedExpenseId: number,
  input: SharedExpenseInput,
): Promise<Group> {
  const response = await request(`/groups/${groupId}/shared-expenses/${sharedExpenseId}`, {
    method: 'PATCH',
    token,
    json: sharedExpenseBody(input),
    errorMessage: 'Could not save shared expense',
    readDetail: true,
  })
  return (await response.json()) as Group
}

/** Delete a Shared Expense, one's own or anyone's (issue #143): it is
 * gone from the Group for everyone; an Account that already Approved is
 * proposed the removal of its Transactions. */
export async function deleteSharedExpense(
  token: string,
  groupId: number,
  sharedExpenseId: number,
): Promise<void> {
  await request(`/groups/${groupId}/shared-expenses/${sharedExpenseId}`, {
    method: 'DELETE',
    token,
    errorMessage: 'Could not delete shared expense',
    readDetail: true,
  })
}

/** Replace the Group's invitation link: the old one stops working. */
export async function revokeGroupInvitation(token: string, groupId: number): Promise<Group> {
  const response = await request(`/groups/${groupId}/invitation/revoke`, {
    method: 'POST',
    token,
    errorMessage: 'Could not revoke invitation',
  })
  return (await response.json()) as Group
}

/** Leave the Group by releasing one's claim (issue #145, ADR-0037): the
 * Member stays in the Group as a name, the caller keeps its Wallets and
 * Transactions, loses the pending Drafts that came from the Group and gets
 * a 403 for it from now on. The last Account to leave ends the Group. */
export async function leaveGroup(token: string, groupId: number): Promise<void> {
  await request(`/groups/${groupId}/leave`, {
    method: 'POST',
    token,
    errorMessage: 'Could not leave group',
  })
}

/** What the invitation link leads to. A revoked or unknown link is a 403. */
export async function fetchGroupInvitation(
  token: string,
  invitationToken: string,
): Promise<GroupInvitation> {
  const response = await request(`/invitations/${encodeURIComponent(invitationToken)}`, {
    token,
    errorMessage: 'Could not load invitation',
  })
  return (await response.json()) as GroupInvitation
}

/** Join the Group behind the link; answers the Group as the caller now
 * sees it. A name a Member already has is a 409; an Account already in the
 * Group, or a Member claimed in the meantime, a 422. */
export async function joinGroup(
  token: string,
  invitationToken: string,
  input: GroupJoinInput,
): Promise<Group> {
  const response = await request(`/invitations/${encodeURIComponent(invitationToken)}/join`, {
    method: 'POST',
    token,
    json: 'memberId' in input ? { member_id: input.memberId } : { name: input.name },
    errorMessage: 'Could not join group',
  })
  return (await response.json()) as Group
}
