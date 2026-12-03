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
}

export type Group = {
  id: number
  name: string
  members: GroupMember[]
}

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
