/** Pure helpers for the Drafts block (ADR-0036, issues #122/#123): how a
 * Draft Transaction — a Transaction's fields, any of them possibly missing
 * — reads in a row. The ledger's own helpers live in ./transactions; a
 * Draft differs only in what may be null. */
import type { DraftPurpose, DraftTransaction } from './api'
import { signAmount } from './transactions'

/** The purposes of a Draft that changes a Transaction the Account already
 * has (issue #158): the server's `models.DRAFT_CHANGE_PURPOSES`. */
export const DRAFT_CHANGE_PURPOSES: readonly DraftPurpose[] = ['replacement', 'removal']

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
  return (
    draftIsMirror(draft) &&
    draft.purpose !== undefined &&
    DRAFT_CHANGE_PURPOSES.includes(draft.purpose)
  )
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

/** The key of the Shared Expense the Assistant wrote that the Draft is a
 * line of (issue #161), or null: such lines are Approved and Discarded
 * together, from one card. The server says which bundles those are
 * (`bundle_kind`); a mirrored Draft's key pairs it with the other
 * person's Transaction instead and never makes a card. */
export function draftSharedExpenseKey(draft: DraftTransaction): string | null {
  return draft.bundle_kind === 'shared_expense' ? (draft.bundle_key ?? null) : null
}

/** What the Drafts block lists, in the order the Drafts came: a row per
 * Draft, but one card per Shared Expense, where its first line was. */
export type DraftItem =
  | { kind: 'draft'; draft: DraftTransaction }
  | { kind: 'bundle'; key: string; drafts: DraftTransaction[] }

export function draftItems(drafts: DraftTransaction[]): DraftItem[] {
  const items: DraftItem[] = []
  const bundles = new Map<string, DraftTransaction[]>()
  for (const draft of drafts) {
    const key = draftSharedExpenseKey(draft)
    if (key === null) {
      items.push({ kind: 'draft', draft })
      continue
    }
    const lines = bundles.get(key)
    if (lines !== undefined) {
      lines.push(draft)
      continue
    }
    const fresh = [draft]
    bundles.set(key, fresh)
    items.push({ kind: 'bundle', key, drafts: fresh })
  }
  return items
}
