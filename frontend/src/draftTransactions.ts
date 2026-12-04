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

/** True when another person's hand is behind the Draft (ADR-0039, issue
 * #141): it came from a Shared Expense, not from the Account's own
 * Assistant. Such a Draft has no Discard and keeps its amount, date and
 * Wallets. */
export function draftIsForeign(draft: DraftTransaction): boolean {
  return draft.origin !== undefined && draft.origin !== 'assistant'
}

/** True when the Draft mirrors a Transaction another person recorded by
 * hand on their Contact Wallet for the Account (issue #146): foreign too,
 * but one of its two Wallets is the Account's own to pick. */
export function draftIsMirror(draft: DraftTransaction): boolean {
  return draft.origin === 'mirror'
}

/** The Transfer leg of a mirrored Draft that is the Account's own Wallet,
 * for the form; null for every other Draft. */
export function draftOwnTransferLeg(draft: DraftTransaction): 'source' | 'destination' | null {
  if (!draftIsMirror(draft)) return null
  if (draft.own_wallet_field === 'source_wallet_id') return 'source'
  if (draft.own_wallet_field === 'destination_wallet_id') return 'destination'
  return null
}

/** True when the Draft proposes a change to a Transaction of a mirrored
 * pair the Account already has (issue #147): the other person edited or
 * deleted their half. It is the Account's own Transaction as it would
 * become, or as it is before going: Approve only, nothing to pick. */
export function draftIsMirrorChange(draft: DraftTransaction): boolean {
  return (
    draftIsMirror(draft) && (draft.purpose === 'replacement' || draft.purpose === 'removal')
  )
}

/** One entry of the Drafts block: a Draft on its own (`bundleKey` null),
 * or the bundle of Drafts one Shared Expense means for the Account. */
export type DraftItem = { bundleKey: string | null; drafts: DraftTransaction[] }

/** The Drafts as the block shows them (issue #142, ADR-0039): the Drafts
 * of one Shared Expense gathered into one bundle, placed where its first
 * line stands, the lines in the order given; every other Draft alone. A
 * replacement or a removal of a mirrored Transaction is a bundle of one
 * (issue #147): Approved from its card like any correction. */
export function draftItems(drafts: DraftTransaction[]): DraftItem[] {
  const items: DraftItem[] = []
  const bundles = new Map<string, DraftItem>()
  for (const draft of drafts) {
    const key =
      draft.origin === 'shared_expense' || draftIsMirrorChange(draft)
        ? (draft.bundle_key ?? null)
        : null
    if (key === null) {
      items.push({ bundleKey: null, drafts: [draft] })
      continue
    }
    const bundle = bundles.get(key)
    if (bundle !== undefined) {
      bundle.drafts.push(draft)
      continue
    }
    const created = { bundleKey: key, drafts: [draft] }
    bundles.set(key, created)
    items.push(created)
  }
  return items
}

/** True when the Draft's Wallet side is a Transfer's two legs rather than
 * one Wallet: the type says so, or — type unknown — a leg was caught. */
export function draftIsTransfer(draft: DraftTransaction): boolean {
  if (draft.type !== null) return draft.type === 'transfer'
  return draft.source_wallet_id !== null || draft.destination_wallet_id !== null
}
