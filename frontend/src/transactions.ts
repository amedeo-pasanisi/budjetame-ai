import type { IntlShape } from 'react-intl'

import type { Transaction } from './api'

/** Expense/Income move money in and out of one Wallet; only Transfer touches
 * Contact Wallets (CONTEXT.md). */
export const NON_CONTACT_WALLET_TYPES = ['checking', 'credit_card', 'cash']

/** Today's date in the app's single fixed timezone (CONTEXT.md: Europe/Rome). */
export function todayInRome(): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Rome' }).format(new Date())
}

/** A ledger amount signed by its type: an Expense negative, an Income
 * positive, anything else — a Transfer, an Opening Balance, a Draft whose
 * type is not yet known — unsigned. Shared by the ledger rows and the
 * Drafts block (ADR-0036) so both read alike. */
export function signAmount(type: string | null, amount: string): string {
  if (type === 'expense') return `-€${amount}`
  if (type === 'income') return `+€${amount}`
  return `€${amount}`
}

export function signedAmount(transaction: Transaction): string {
  return signAmount(transaction.type, transaction.amount)
}

/** The Description as display text: trimmed, or null when missing or blank —
 * a whitespace-only Description counts as blank (CONTEXT.md). */
export function descriptionText(description: string | null): string | null {
  const trimmed = description?.trim() ?? ''
  return trimmed === '' ? null : trimmed
}

/** The ledger row's bold identifying line: an Opening Balance keeps its
 * fixed label; otherwise the Category leads (it implies the type), then the
 * whole Description — falling back to the type word only when neither
 * exists. A whitespace-only Description counts as blank (CONTEXT.md). */
export function transactionTitle(
  transaction: Transaction,
  categoryName: string | null,
  intl: Pick<IntlShape, 'formatMessage'>,
): string {
  if (transaction.type === 'opening_balance') {
    return intl.formatMessage({ id: 'transactions.rowTitle.openingBalance' })
  }
  const description = descriptionText(transaction.description)
  const parts: string[] = []
  if (categoryName !== null) parts.push(categoryName)
  if (description !== null) parts.push(description)
  if (parts.length > 0) return parts.join(' · ')
  if (transaction.type === 'expense') return intl.formatMessage({ id: 'txForm.type.expense' })
  if (transaction.type === 'income') return intl.formatMessage({ id: 'txForm.type.income' })
  return intl.formatMessage({ id: 'txForm.type.transfer' })
}

/** True when the Transaction carries a coordinate pair (a Geographic
 * Location needs both halves; a Place may or may not ride along). */
function hasLocation(transaction: Transaction): boolean {
  return transaction.latitude !== null && transaction.longitude !== null
}

/** The ledger subtitle's location suffix (issue #91): a Transaction with
 * coordinates appends a pin after `date · wallet` — bare when the location
 * has no Place (Leaflet taps, GPS and imports attach coordinates alone),
 * reading `📍 <place_name>` when it carries one (the name is the anchor,
 * ADR-0005). A whitespace-only name counts as none (CONTEXT.md), and null
 * means no location at all (the subtitle then ends at the wallet label). */
export function locationSuffix(transaction: Transaction): string | null {
  if (!hasLocation(transaction)) return null
  const placeName = transaction.place_name?.trim() ?? ''
  return placeName === '' ? ' · 📍' : ` · 📍 ${placeName}`
}
