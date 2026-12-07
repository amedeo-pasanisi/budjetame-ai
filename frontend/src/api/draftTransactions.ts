/** Draft Transactions resource (ADR-0036, issues #122/#123/#125): the
 * stored, unapproved records the Assistant produces. The same columns as
 * a Transaction, each nullable — the Assistant may not have caught it —
 * and counting toward nothing until approved. Every write goes through
 * the transport, so it bumps the cache clock (ADR-0022). */

import {
  transactionCreateBody,
  type Transaction,
  type TransactionInput,
  type TransactionType,
} from './transactions'
import {
  sharedExpenseBody,
  type SharedExpenseInput,
  type SharedExpenseResult,
} from './sharedExpenses'
import { request } from './transport'

/** The types a Draft can take: a Transaction's minus Opening Balance,
 * which only the Wallet lifecycle creates. */
export type DraftTransactionType = Exclude<TransactionType, 'opening_balance'>

/** What Approving a Draft does (ADR-0039, issue #158): add a Transaction,
 * or replace or remove one the Account already has. */
export type DraftPurpose = 'new' | 'replacement' | 'removal'

/** One Recurring definition a Draft is meant to pay (ADR-0041, issue
 * #167): its kind and its id — a Recurring Cost's or a Recurring Income's,
 * by the kind. No Occurrence: Approve pins what is oldest then. Unlike a
 * Transaction's link entry it says its kind, since a Draft may have no
 * type yet to tell it. */
export type DraftLink = {
  kind: 'cost' | 'income'
  definition_id: number
}

export type DraftTransaction = {
  id: number
  type: DraftTransactionType | null
  amount: string | null
  /** The Europe/Rome calendar day, `YYYY-MM-DD`, or null when not caught. */
  date: string | null
  wallet_id: number | null
  source_wallet_id: number | null
  destination_wallet_id: number | null
  category_id: number | null
  /** The Recurring definitions it is meant to pay, in order; the same one
   * may be listed more than once. */
  links: DraftLink[]
  description: string | null
  /** Who produced the Draft (ADR-0039, issue #156): the Account's own
   * Assistant (also when absent), or mirroring — a Transaction a linked
   * person recorded on their Contact Wallet for the Account. Only an
   * Assistant Draft can be Discarded. */
  origin?: 'assistant' | 'mirror'
  /** What Approving does: add, replace or remove a Transaction. */
  purpose?: DraftPurpose
  /** Drafts sharing a key are Approved together. */
  bundle_key?: string | null
  /** What the Drafts sharing the key are about, as the server says it
   * (issue #152): the lines of a Shared Expense the Assistant wrote, or
   * one mirrored pair. The key itself is never read. */
  bundle_kind?: 'shared_expense' | 'mirror' | null
  /** On a mirrored Draft, the person who recorded the Transaction, under
   * the name the Account knows them by: whom to talk to, since there is
   * no Discard. */
  entered_by?: string | null
  /** On a mirrored Draft, the one Wallet field that is the Account's own
   * to pick — the other is its Contact Wallet for that person. */
  own_wallet_field?: 'source_wallet_id' | 'destination_wallet_id' | null
  created_at: string
}

/** The writable fields of a Draft: any subset on create; on update a field
 * present is applied even when null (clearing it), absent is untouched.
 * `links` is the whole list the Draft ends with. */
export type DraftTransactionInput = Partial<
  Pick<
    DraftTransaction,
    | 'type'
    | 'amount'
    | 'date'
    | 'wallet_id'
    | 'source_wallet_id'
    | 'destination_wallet_id'
    | 'category_id'
    | 'links'
    | 'description'
  >
>

export async function fetchDraftTransactions(token: string): Promise<DraftTransaction[]> {
  const response = await request('/draft-transactions', {
    token,
    errorMessage: 'Could not load draft transactions',
  })
  return (await response.json()) as DraftTransaction[]
}

export async function createDraftTransaction(
  token: string,
  input: DraftTransactionInput,
): Promise<DraftTransaction> {
  const response = await request('/draft-transactions', {
    method: 'POST',
    token,
    json: input,
    errorMessage: 'Could not create draft transaction',
  })
  return (await response.json()) as DraftTransaction
}

export async function updateDraftTransaction(
  token: string,
  draftId: number,
  changes: DraftTransactionInput,
): Promise<DraftTransaction> {
  const response = await request(`/draft-transactions/${draftId}`, {
    method: 'PATCH',
    token,
    json: changes,
    errorMessage: 'Could not update draft transaction',
  })
  return (await response.json()) as DraftTransaction
}

/** Approve (ADR-0036, #125): one request creates the Transaction through
 * the create rules the form runs and removes the Draft. Without `input`
 * the Draft is judged as it stands — the one tap; with it, the form's
 * validated payload replaces the Draft's fields — the Save after a
 * rejected one tap. A rule the Draft breaks is a 422 whose `detail` is
 * the message, carried on the ApiError (`readDetail`) so the form can
 * show it in its banner; a Draft already approved or discarded is a 403.
 * Resolves to the Transaction the ledger shows, warning included. */
export async function approveDraftTransaction(
  token: string,
  draftId: number,
  input?: TransactionInput,
): Promise<Transaction> {
  const response = await request(`/draft-transactions/${draftId}/approve`, {
    method: 'POST',
    token,
    json: input === undefined ? undefined : transactionCreateBody(input),
    errorMessage: 'Could not approve draft transaction',
    readDetail: true,
  })
  return (await response.json()) as Transaction
}

/** Approve a replacement or a removal (issue #158): another person
 * corrected or deleted their half of a mirrored pair, and mine is changed
 * in place — keeping my Category, Geographic Location, Recurring link and
 * Description — or removed. Resolves to the changed Transaction, or to
 * nothing after a removal. A refusal (a frozen Wallet) is a 422 whose
 * code, when it has one, says which rule. */
export async function approveDraftChange(
  token: string,
  draftId: number,
): Promise<Transaction[]> {
  const response = await request(`/draft-transactions/${draftId}/approve-change`, {
    method: 'POST',
    token,
    errorMessage: 'Could not approve draft transaction',
    readDetail: true,
  })
  return (await response.json()) as Transaction[]
}

/** Discard (ADR-0036): the Draft is removed, nothing is created, nothing
 * it referred to changes, and there is no Undo. */
export async function discardDraftTransaction(token: string, draftId: number): Promise<void> {
  await request(`/draft-transactions/${draftId}`, {
    method: 'DELETE',
    token,
    errorMessage: 'Could not discard draft transaction',
  })
}

/** What Approving a Shared Expense the Assistant wrote sends (issue #161):
 * from its card, the paying Wallet and the Category chosen once (null
 * keeps what the lines carry); from the Shared Expense form opened after
 * a refusal, the form's whole input in place of the lines. */
export type DraftBundleApproval =
  | { walletId: number | null; categoryId: number | null }
  | { sharedExpense: SharedExpenseInput }

/** Approve a bundle whole (issue #161): the Transactions the Shared
 * Expense form would write, every one or none, answered like its Save. A
 * refusal is a 422 carrying the rule's code (`draft.bundle_incomplete`
 * when the lines cannot say the Shared Expense). */
export async function approveDraftBundle(
  token: string,
  bundleKey: string,
  approval: DraftBundleApproval,
): Promise<SharedExpenseResult> {
  const json =
    'sharedExpense' in approval
      ? { shared_expense: sharedExpenseBody(approval.sharedExpense) }
      : { wallet_id: approval.walletId, category_id: approval.categoryId }
  const response = await request(
    `/draft-transactions/bundles/${encodeURIComponent(bundleKey)}/approve`,
    {
      method: 'POST',
      token,
      json,
      errorMessage: 'Could not approve the shared expense',
      readDetail: true,
    },
  )
  return (await response.json()) as SharedExpenseResult
}

/** Discard a bundle whole (issue #161): every line goes; no Undo. */
export async function discardDraftBundle(token: string, bundleKey: string): Promise<void> {
  await request(`/draft-transactions/bundles/${encodeURIComponent(bundleKey)}`, {
    method: 'DELETE',
    token,
    errorMessage: 'Could not discard the shared expense',
  })
}