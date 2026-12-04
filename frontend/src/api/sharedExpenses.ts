/** The Shared Expense form's one call (issue #153, ADR-0040). A Shared
 * Expense is a way of entering, not a resource: Save writes ordinary
 * Transactions and answers with them, and there is nothing to read, edit
 * or delete afterwards but those Transactions. The write goes through the
 * transport, so it bumps the cache clock (ADR-0022). */

import type { Transaction } from './transactions'
import { request } from './transport'

/** What the form sends when the user paid, split equally. */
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
  /** Whether the user is one of the people it was for. */
  includeMe: boolean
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
    json: {
      date: input.date,
      amount: input.amount,
      description: input.description === '' ? null : input.description,
      wallet_id: input.walletId,
      category_id: input.categoryId,
      contact_wallet_ids: input.contactWalletIds,
      include_me: input.includeMe,
    },
    errorMessage: 'Could not save shared expense',
    readDetail: true,
  })
  return (await response.json()) as SharedExpenseResult
}
