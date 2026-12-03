/** Draft Shared Expenses resource (issue #149, ADR-0036/0039): what the
 * Account's Assistant wrote for a Group and only its author sees. The
 * fields of a Shared Expense, each nullable — the Assistant may not have
 * caught it — plus the author's own side. Nothing reaches the Group or
 * another Account before Approve. Every write goes through the transport,
 * so it bumps the cache clock (ADR-0022). */

import { sharedExpenseBody, type Group, type Share, type SharedExpenseInput } from './groups'
import { request } from './transport'

export type DraftSharedExpense = {
  id: number
  group_id: number | null
  group_name: string | null
  /** The Europe/Rome calendar day, `YYYY-MM-DD`, or null when not caught. */
  date: string | null
  amount: string | null
  description: string | null
  payer_member_id: number | null
  payer_name: string | null
  /** The Members it was for, in the Group's Member order. Null is the
   * default: everyone in the Group, equally. */
  member_ids: number[] | null
  member_names: string[] | null
  /** Each Member's Share, only when they were typed one by one. */
  shares: Share[] | null
  /** The author's own side: the Wallet they paid with and the Category of
   * their own Share. */
  wallet_id: number | null
  category_id: number | null
  created_at: string
}

/** What the Shared Expense form sends back to Approve a Draft it opened:
 * the Group — a Draft may not have caught it — and the form's payload. */
export type DraftSharedExpenseApproval = {
  groupId: number
  input: SharedExpenseInput
}

export async function fetchDraftSharedExpenses(token: string): Promise<DraftSharedExpense[]> {
  const response = await request('/draft-shared-expenses', {
    token,
    errorMessage: 'Could not load draft shared expenses',
  })
  return (await response.json()) as DraftSharedExpense[]
}

/** Approve (issue #149): one request enters the Draft into its Group
 * through the rules the Shared Expense form runs — the author's own
 * Transactions when the author paid, a Draft Transaction for everyone
 * else it concerns — and removes it. Without `approval` the Draft is
 * judged as it stands, the one tap; with it, the form's payload replaces
 * the Draft's fields, the Save after a refused one tap. Anything missing
 * or refused is a 422 whose `detail` is the message, carried on the
 * ApiError; a Draft already Approved or Discarded is a 403. Resolves to
 * the Group it entered. */
export async function approveDraftSharedExpense(
  token: string,
  draftId: number,
  approval?: DraftSharedExpenseApproval,
): Promise<Group> {
  const response = await request(`/draft-shared-expenses/${draftId}/approve`, {
    method: 'POST',
    token,
    json:
      approval === undefined
        ? undefined
        : { group_id: approval.groupId, ...sharedExpenseBody(approval.input) },
    errorMessage: 'Could not approve draft shared expense',
    readDetail: true,
  })
  return (await response.json()) as Group
}

/** Discard: the Draft is removed and no one else ever knew of it. */
export async function discardDraftSharedExpense(token: string, draftId: number): Promise<void> {
  await request(`/draft-shared-expenses/${draftId}`, {
    method: 'DELETE',
    token,
    errorMessage: 'Could not discard draft shared expense',
  })
}
