/** The Shared Expense form's one call (issue #153, ADR-0040). A Shared
 * Expense is a way of entering, not a resource: Save writes ordinary
 * Transactions and answers with them, and there is nothing to read, edit
 * or delete afterwards but those Transactions. The write goes through the
 * transport, so it bumps the cache clock (ADR-0022). */

import type { Transaction } from './transactions'
import { request } from './transport'

/** What the form sends. When the user paid: split equally, or — with
 * `contactShares` — each Share typed (issue #154). When a Contact Wallet
 * paid (`paidByWalletId`): only the user's own Share, as `amount`, and its
 * Category; the paying Wallet and the people are not sent. */
export type SharedExpenseInput = {
  /** The Europe/Rome calendar day, `YYYY-MM-DD`. */
  date: string
  amount: string
  description: string
  /** The Wallet the user paid with; null is refused by the server's rule. */
  walletId: number | null
  /** The Category of the user's own Share, or null for none. */
  categoryId: number | null
  /** The Contact Wallets it was also for, in the order the form lists
   * them: the leftover cents of the split follow it, after the user. */
  contactWalletIds: number[]
  /** Whether the user is one of the people it was for (the equal
   * split's; typed Shares say it by `myShare`). */
  includeMe: boolean
  /** Typed Shares: the user's own, or null when it was not for the user. */
  myShare?: string | null
  /** Typed Shares: one per `contactWalletIds`, in the same order. */
  contactShares?: string[]
  /** The Contact Wallet that paid, when it was not the user. */
  paidByWalletId?: number
}

export type SharedExpenseResult = {
  /** The user's own Expense first, when included, then one Transfer per
   * Contact Wallet. */
  transactions: Transaction[]
  /** True when the write left the paying Cash Wallet negative: the same
   * indicator a Transaction write carries. */
  warning: boolean
}

export async function saveSharedExpense(
  token: string,
  input: SharedExpenseInput,
): Promise<SharedExpenseResult> {
  const response = await request('/shared-expenses', {
    method: 'POST',
    token,
    json: sharedExpenseBody(input),
    errorMessage: 'Could not save shared expense',
    readDetail: true,
  })
  return (await response.json()) as SharedExpenseResult
}

/** The wire body: a Contact Wallet that paid carries only the user's own
 * Share and its Category; the server refuses anything more beside it. */
export function sharedExpenseBody(input: SharedExpenseInput): Record<string, unknown> {
  const common = {
    date: input.date,
    amount: input.amount,
    description: input.description === '' ? null : input.description,
    category_id: input.categoryId,
  }
  if (input.paidByWalletId !== undefined) {
    return { ...common, paid_by_wallet_id: input.paidByWalletId }
  }
  return {
    ...common,
    wallet_id: input.walletId,
    contact_wallet_ids: input.contactWalletIds,
    include_me: input.includeMe,
    ...(input.contactShares !== undefined
      ? { my_share: input.myShare ?? null, contact_shares: input.contactShares }
      : {}),
  }
}
