/** Transactions resource (issue #17). */

import { request } from './transport'

export type TransactionType = 'expense' | 'income' | 'transfer' | 'opening_balance'

export type Transaction = {
  id: number
  type: TransactionType
  amount: string
  date: string
  wallet_id: number | null
  source_wallet_id: number | null
  destination_wallet_id: number | null
  category_id: number | null
  // The optional Recurring Cost link (issue #57, ADR-0027): an Expense —
  // or a Transfer to a Contact Wallet — pinning one cost, with the
  // Occurrence (its own date) the link paid at link time — stored, never
  // reassigned by later date edits. Both null when unlinked.
  recurring_cost_id: number | null
  // The optional Recurring Income link (issue #61, ADR-0027): an Income —
  // or a Transfer from a Contact Wallet — pinning one Recurring Income,
  // paying the same shared `occurrence_date` pin. A Transaction is one
  // type, so the two links never coexist.
  recurring_income_id: number | null
  occurrence_date: string | null
  description: string | null
  latitude: string | null
  longitude: string | null
  // The optional Place reference (ADR-0005): name plus provider id (e.g. a
  // Google place_id), written and cleared together with the coordinates.
  place_name: string | null
  place_id: string | null
  // The Shared Expense the Transaction came from (issue #141, ADR-0039);
  // null or absent for one typed by hand.
  shared_expense_id?: number | null
  // True while that Shared Expense fixes the amount and date and the
  // Transaction cannot be deleted from the ledger (issue #143).
  locked_by_shared_expense?: boolean
  // The mirrored pair (issue #146, ADR-0039): `origin` on a Transaction
  // recorded by hand that was proposed to the other Account, with
  // `mirror_state` saying whether their side is still a Draft or was
  // Approved; `twin` on the Approved mirror of a Transaction of theirs.
  // On either half `mirror_state` is `change_pending` while a change of
  // amount or date I made waits for their Approve (issue #147).
  // `mirror_key` is the pair's opaque key: sent back by Undo, so that the
  // pair or the pending mirror comes back with the Transaction.
  mirror_role?: 'origin' | 'twin' | null
  mirror_state?: 'pending' | 'approved' | 'change_pending' | null
  mirror_key?: string | null
  warning: boolean
  created_at: string
}

export type TransactionInput =
  | {
      type: 'expense' | 'income'
      amount: string
      date: string
      walletId: number
      categoryId: number | null
      // The optional Recurring Cost link (issue #57): Expenses only — the
      // form sends null for Income. A Transfer may carry it only toward a
      // Contact Wallet (ADR-0027); the form offers it there.
      recurringCostId: number | null
      // The optional Recurring Income link (issue #61): Incomes only — the
      // form sends null for Expense. A Transfer may carry it only from a
      // Contact Wallet (ADR-0027); the form offers it there.
      recurringIncomeId: number | null
      description: string
      latitude: string | null
      longitude: string | null
      place_name: string | null
      place_id: string | null
    }
  | {
      type: 'transfer'
      amount: string
      date: string
      sourceWalletId: number
      destinationWalletId: number
      // The matching-direction recurring link (ADR-0027): a Transfer may
      // carry one exactly when its legs are one own Wallet and one Contact
      // Wallet — from a Contact Wallet a Recurring Income (money-in), to a
      // Contact Wallet a Recurring Cost (money-out); the form sends the
      // other side null.
      recurringCostId: number | null
      recurringIncomeId: number | null
      description: string
      latitude: string | null
      longitude: string | null
      place_name: string | null
      place_id: string | null
    }

export type TransactionFilters = {
  walletId?: number
  categoryId?: number
  /** The Transaction type filter (issue #136): absent means every type. */
  type?: TransactionType
  /** Uncategorized (issue #136, CONTEXT.md): the Expenses and Incomes with
   * no Category. The Filters panel offers it inside the Category select,
   * so it is never set together with `categoryId`. */
  uncategorized?: true
  fromDate?: string
  toDate?: string
  /** The Recurring definition filter (issue #86): a specific Recurring
   * Cost or Recurring Income id — the Filters bar's single select lists
   * every created definition, so at most one of the two is ever set.
   * Absent means no link filter. */
  recurringCostId?: number
  recurringIncomeId?: number
  /** The Description needle (ADR-0009): sent only when non-blank; the
   * backend matches it case-insensitively as a literal substring. */
  q?: string
}

/** The paged ledger response (issue #30): one page of rows, newest first, and
 * the opaque cursor for the next page — null on the last page. Clients hand
 * the cursor back verbatim; they never parse it. */
export type TransactionPage = {
  items: Transaction[]
  next_cursor: string | null
}

/** Page size for the ledger, matching the backend default (issue #30). */
export const PAGE_LIMIT = 50

/** The query params the ledger filters and the export share (US 7.3): the
 * same names the backend accepts on both endpoints, so what the list shows
 * is exactly what the export writes. `q` rides along only when non-blank —
 * a blank or whitespace-only needle means no search (ADR-0009). */
function transactionParams(filters: TransactionFilters): URLSearchParams {
  const params = new URLSearchParams()
  if (filters.walletId !== undefined) {
    params.set('wallet_id', String(filters.walletId))
  }
  if (filters.categoryId !== undefined) {
    params.set('category_id', String(filters.categoryId))
  }
  if (filters.type !== undefined) {
    params.set('type', filters.type)
  }
  if (filters.uncategorized === true) {
    params.set('uncategorized', 'true')
  }
  if (filters.recurringCostId !== undefined) {
    params.set('recurring_cost_id', String(filters.recurringCostId))
  }
  if (filters.recurringIncomeId !== undefined) {
    params.set('recurring_income_id', String(filters.recurringIncomeId))
  }
  if (filters.fromDate !== undefined && filters.fromDate !== '') {
    params.set('from_date', filters.fromDate)
  }
  if (filters.toDate !== undefined && filters.toDate !== '') {
    params.set('to_date', filters.toDate)
  }
  if (filters.q !== undefined && filters.q.trim() !== '') {
    params.set('q', filters.q)
  }
  return params
}

export async function fetchTransactions(
  token: string,
  filters: TransactionFilters = {},
  limit: number = PAGE_LIMIT,
  cursor: string | null = null,
): Promise<TransactionPage> {
  const params = transactionParams(filters)
  params.set('limit', String(limit))
  if (cursor !== null) {
    params.set('cursor', cursor)
  }
  const query = `?${params.toString()}`
  const response = await request(`/transactions${query}`, {
    token,
    errorMessage: 'Could not load transactions',
  })
  return (await response.json()) as TransactionPage
}

/** The export's download payload (US 7.3): the file's bytes and the filename
 * the server attached — the dated `budjetame-YYYY-MM-DD.xlsx` name decided
 * in Europe/Rome on the server, so the client never guesses the day. */
export type ExportFile = {
  blob: Blob
  filename: string
}

function exportFilename(disposition: string | null): string {
  const match = disposition?.match(/filename="([^"]+)"/)
  return match?.[1] ?? 'budjetame-export.xlsx'
}

/** The ledger as the import template's .xlsx (US 7.3): all rows matching
 * `filters`, not just the visible page. The caller triggers the browser
 * download; the filename comes from Content-Disposition. */
export async function exportTransactions(
  token: string,
  filters: TransactionFilters = {},
): Promise<ExportFile> {
  const response = await request(`/transactions/export?${transactionParams(filters).toString()}`, {
    token,
    errorMessage: 'Could not export transactions',
  })
  return {
    blob: await response.blob(),
    filename: exportFilename(response.headers.get('content-disposition')),
  }
}

/** The form's validated payload as the backend's `TransactionCreate` body:
 * what the create endpoint takes, and what Approve of a Draft Transaction
 * takes as its override (ADR-0036, #125) — one serialization, so the two
 * paths cannot drift. An empty description is sent as null. */
export function transactionCreateBody(input: TransactionInput): Record<string, unknown> {
  const base = {
    type: input.type,
    amount: input.amount,
    date: input.date,
    description: input.description === '' ? null : input.description,
    latitude: input.latitude,
    longitude: input.longitude,
    place_name: input.place_name,
    place_id: input.place_id,
  }
  return input.type === 'transfer'
    ? {
        ...base,
        source_wallet_id: input.sourceWalletId,
        destination_wallet_id: input.destinationWalletId,
      }
    : {
        ...base,
        wallet_id: input.walletId,
        category_id: input.categoryId,
        recurring_cost_id: input.recurringCostId,
        recurring_income_id: input.recurringIncomeId,
      }
}

export async function createTransaction(
  token: string,
  input: TransactionInput,
): Promise<Transaction> {
  const response = await request('/transactions', {
    method: 'POST',
    token,
    json: transactionCreateBody(input),
    errorMessage: 'Could not create transaction',
  })
  return (await response.json()) as Transaction
}

export async function updateTransaction(
  token: string,
  transactionId: number,
  input: {
    amount: string
    date: string
    categoryId?: number | null
    // The link is sent only when it changed: a field absent from the PATCH
    // leaves the stored pin untouched (a date edit must never reassign it,
    // issue #57); a value links, null unlinks.
    recurringCostId?: number | null
    // The Recurring Income link follows the same contract (issue #61):
    // omitted when unchanged, value links, null unlinks.
    recurringIncomeId?: number | null
    description: string
    latitude?: string | null
    longitude?: string | null
    place_name?: string | null
    place_id?: string | null
  },
): Promise<Transaction> {
  const body: Record<string, unknown> = {
    amount: input.amount,
    date: input.date,
    description: input.description === '' ? null : input.description,
  }
  // Transfers never carry a Category; omit category_id entirely for them.
  if (input.categoryId !== undefined) {
    body.category_id = input.categoryId
  }
  // Same contract for the Recurring Cost link: omitted when unchanged.
  if (input.recurringCostId !== undefined) {
    body.recurring_cost_id = input.recurringCostId
  }
  // Same contract for the Recurring Income link: omitted when unchanged.
  if (input.recurringIncomeId !== undefined) {
    body.recurring_income_id = input.recurringIncomeId
  }
  // The location is always sent: values set it, null clears it (the backend
  // applies any field present in the payload). The Place reference follows
  // the same contract (ADR-0005).
  body.latitude = input.latitude ?? null
  body.longitude = input.longitude ?? null
  body.place_name = input.place_name ?? null
  body.place_id = input.place_id ?? null
  const response = await request(`/transactions/${transactionId}`, {
    method: 'PATCH',
    token,
    json: body,
    errorMessage: 'Could not update transaction',
  })
  return (await response.json()) as Transaction
}

export type TransactionDeleteResult = {
  /** True when the delete left a Cash Wallet balance negative (US10/ID8):
   * the indicator belongs to writes — delete included — never to reads. */
  warning: boolean
}

export async function deleteTransaction(
  token: string,
  transactionId: number,
): Promise<TransactionDeleteResult> {
  const response = await request(`/transactions/${transactionId}`, {
    method: 'DELETE',
    token,
    errorMessage: 'Could not delete transaction',
  })
  return (await response.json()) as TransactionDeleteResult
}

/** Undo a deleted Transaction by re-inserting it with its original id
 * (ADR-0031). The client sends back the full Transaction row it kept in
 * its in-memory buffer. Returns the restored Transaction.
 * Answer 422 when the pinned Occurrence was already taken. */
export async function undoTransaction(
  token: string,
  transaction: Transaction,
): Promise<Transaction> {
  const response = await request('/transactions/undo', {
    method: 'POST',
    token,
    json: {
      id: transaction.id,
      type: transaction.type,
      amount: transaction.amount,
      date: transaction.date,
      wallet_id: transaction.wallet_id,
      source_wallet_id: transaction.source_wallet_id,
      destination_wallet_id: transaction.destination_wallet_id,
      category_id: transaction.category_id,
      recurring_cost_id: transaction.recurring_cost_id,
      recurring_income_id: transaction.recurring_income_id,
      occurrence_date: transaction.occurrence_date,
      description: transaction.description,
      latitude: transaction.latitude,
      longitude: transaction.longitude,
      place_name: transaction.place_name,
      place_id: transaction.place_id,
      // A mirrored Transaction comes back mirrored (issue #147).
      mirror_key: transaction.mirror_key ?? null,
    },
    errorMessage: 'Could not undo transaction',
    readDetail: true,
  })
  return (await response.json()) as Transaction
}
