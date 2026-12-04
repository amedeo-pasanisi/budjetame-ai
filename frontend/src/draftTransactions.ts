/** Pure helpers for the Drafts block (ADR-0036, issues #122/#123): how a
 * Draft Transaction — a Transaction's fields, any of them possibly missing
 * — reads in a row. The ledger's own helpers live in ./transactions; a
 * Draft differs only in what may be null. */
import type { DraftTransaction } from './api'
import { signAmount } from './transactions'

/** The Drafts row's amount, signed like a ledger row's. Null when the
 * Draft has no amount — the row marks it missing — and unsigned when the
 * amount is known but the type is not. */
export function draftSignedAmount(draft: DraftTransaction): string | null {
  return draft.amount === null ? null : signAmount(draft.type, draft.amount)
}

/** True when the Draft mirrors a Transaction a linked person recorded on
 * their Contact Wallet for the Account (issue #156, ADR-0039): it has no
 * Discard and keeps its type, amount, date and Contact Wallet — only the
 * Wallet of one's own is to pick, or, on a Share (an Expense on that
 * Contact Wallet, issue #157), only the Category. */
export function draftIsMirror(draft: DraftTransaction): boolean {
  return draft.origin === 'mirror'
}

/** True when the Draft proposes a change to a Transaction the Account
 * already has — the other person corrected or deleted their half of a
 * mirrored pair (issue #158): it is Approved as it stands, with nothing to
 * complete and no Discard. */
export function draftIsChange(draft: DraftTransaction): boolean {
  return draftIsMirror(draft) && (draft.purpose === 'replacement' || draft.purpose === 'removal')
}

/** The Transfer leg of a mirrored Draft that is the Account's own Wallet,
 * for the form; null for every other Draft. */
export function draftOwnTransferLeg(draft: DraftTransaction): 'source' | 'destination' | null {
  if (!draftIsMirror(draft)) return null
  if (draft.own_wallet_field === 'source_wallet_id') return 'source'
  if (draft.own_wallet_field === 'destination_wallet_id') return 'destination'
  return null
}

/** True when the Draft's Wallet side is a Transfer's two legs rather than
 * one Wallet: the type says so, or — type unknown — a leg was caught. */
export function draftIsTransfer(draft: DraftTransaction): boolean {
  if (draft.type !== null) return draft.type === 'transfer'
  return draft.source_wallet_id !== null || draft.destination_wallet_id !== null
}
