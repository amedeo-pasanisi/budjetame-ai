/** Contact links resource (issue #155, ADR-0040): a Contact Wallet's
 * invitation and link, and the invitation as the Account that opens it
 * meets it. Every write answers the caller's own Wallet, with its new link
 * state. A refusal carries the rule's code on the ApiError
 * (`ruleErrorMessage` says it from the catalog). */

import { request } from './transport'
import type { Wallet } from './wallets'

/** An invitation before it is accepted: the inviter's typed name, nothing
 * else. */
export type ContactInvitation = {
  inviter_name: string
}

/** How an invitation is opened: with one of one's Contact Wallets, or with
 * a name that creates one. */
export type ContactInvitationAnswer = { walletId: number } | { name: string }

/** Create the Contact Wallet's invitation under the name the inviter goes
 * by; a pending one is replaced. */
export async function createContactInvitation(
  token: string,
  walletId: number,
  name: string,
): Promise<Wallet> {
  const response = await request(`/wallets/${walletId}/invitation`, {
    method: 'POST',
    token,
    json: { name },
    errorMessage: 'Could not create the invitation',
  })
  return (await response.json()) as Wallet
}

/** Revoke the Contact Wallet's pending invitation: its link stops working. */
export async function revokeContactInvitation(token: string, walletId: number): Promise<Wallet> {
  const response = await request(`/wallets/${walletId}/invitation`, {
    method: 'DELETE',
    token,
    errorMessage: 'Could not revoke the invitation',
  })
  return (await response.json()) as Wallet
}

/** Cut the Contact link of one's own Contact Wallet. */
export async function cutContactLink(token: string, walletId: number): Promise<Wallet> {
  const response = await request(`/wallets/${walletId}/link`, {
    method: 'DELETE',
    token,
    errorMessage: 'Could not cut the link',
  })
  return (await response.json()) as Wallet
}

/** What the join step shows. 403 for a used, revoked or unknown
 * invitation; 422 with a rule code for one's own, or one from a person
 * already linked. */
export async function fetchContactInvitation(
  token: string,
  invitationToken: string,
): Promise<ContactInvitation> {
  const response = await request(`/invitations/${encodeURIComponent(invitationToken)}`, {
    token,
    errorMessage: 'Could not load the invitation',
  })
  return (await response.json()) as ContactInvitation
}

/** Open the invitation; answers the caller's Contact Wallet, now linked.
 * 409 when the typed name is already one of the caller's Wallets. */
export async function acceptContactInvitation(
  token: string,
  invitationToken: string,
  answer: ContactInvitationAnswer,
): Promise<Wallet> {
  const response = await request(`/invitations/${encodeURIComponent(invitationToken)}/accept`, {
    method: 'POST',
    token,
    json: 'walletId' in answer ? { wallet_id: answer.walletId } : { name: answer.name },
    errorMessage: 'Could not accept the invitation',
  })
  return (await response.json()) as Wallet
}
