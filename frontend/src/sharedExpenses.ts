import type { Transaction } from './api'

/** Pure helpers for the Shared Expense form (issue #153), outside the api
 * barrel so they stay real under a mocked one. */

/** An equal split in integer cents among `people`: each Share floored to
 * the cent, the leftover cents one each in the order the form lists the
 * people — the user first, then the ticked Contact Wallets. It is the
 * server's own rule, repeated here only so the form can show the Shares
 * before Save; the server remains the authority. */
export function splitEqually(cents: number, people: number): number[] {
  const base = Math.floor(cents / people)
  const rest = cents - base * people
  return Array.from({ length: people }, (_, index) => base + (index < rest ? 1 : 0))
}

/** Euros as integer cents (`33.34` → `3334`): the one place the form and
 * the split round, so they cannot disagree by a cent. */
export function eurosToCents(euros: number): number {
  return Math.round(euros * 100)
}

/** Integer cents as the wire's euro string (`3334` → `"33.34"`). */
export function centsToAmount(cents: number): string {
  return (cents / 100).toFixed(2)
}

/** What the Shared Expense form starts from when it opens on a Shared
 * Expense the Assistant wrote (issue #161) instead of empty. */
export type SharedExpenseStart = {
  amount: string
  date: string
  description: string
  /** The Contact Wallet that paid; null when the user did. */
  paidByWalletId: number | null
  /** The user's own Share when a Contact Wallet paid. */
  myShare: string
  walletId: number | null
  categoryId: number | null
  includeMe: boolean
  contactWalletIds: number[]
  /** The Shares typed by person (`'me'` or a Wallet id) when they are not
   * the equal split of the amount; null for an equal split. */
  typedShares: Record<string, string> | null
}

/** A line of a bundle the Assistant wrote: a Draft Transaction's fields. */
type BundleLine = {
  type: string | null
  amount: string | null
  date: string | null
  description: string | null
  wallet_id: number | null
  source_wallet_id: number | null
  destination_wallet_id: number | null
  category_id: number | null
}

/** Who paid for a bundle the Assistant wrote (issue #161): the Contact
 * Wallet among `contactWallets` its one Expense is on when there is no
 * Transfer — a contact paid, and the line is the user's Share — or
 * undefined when the user paid. The one reading of the lines that the
 * card and the form share. */
export function bundlePayer<W extends { id: number }>(
  lines: BundleLine[],
  contactWallets: W[],
): W | undefined {
  if (lines.some((line) => line.type === 'transfer')) return undefined
  const mine = lines.find((line) => line.type !== 'transfer')
  return mine === undefined ? undefined : contactWallets.find((wallet) => wallet.id === mine.wallet_id)
}

/** The lines of a bundle the Assistant wrote — the Draft Transactions the
 * form would write — read back as what the form shows (issue #161): who
 * paid, the paying Wallet, the people and their Shares, equal when they
 * are the form's own equal split. A person whose Contact Wallet is still
 * to choose is left out, for the user to tick. `contactWallets` is the
 * form's list, whose order the equal split follows. */
export function sharedExpenseStart(
  lines: BundleLine[],
  contactWallets: { id: number }[],
): SharedExpenseStart {
  const cents = (amount: string | null) => (amount === null ? 0 : eurosToCents(Number(amount)))
  const first = lines[0]
  const transfers = lines.filter((line) => line.type === 'transfer')
  const mine = lines.find((line) => line.type !== 'transfer')
  const common = {
    date: first?.date ?? '',
    description: first?.description ?? '',
    categoryId: mine?.category_id ?? null,
  }
  const payer = bundlePayer(lines, contactWallets)
  if (payer !== undefined && mine !== undefined) {
    return {
      ...common,
      amount: '',
      paidByWalletId: payer.id,
      myShare: mine.amount ?? '',
      walletId: null,
      includeMe: true,
      contactWalletIds: [],
      typedShares: null,
    }
  }
  const total = lines.reduce((sum, line) => sum + cents(line.amount), 0)
  const known = transfers.filter((line) => line.destination_wallet_id !== null)
  const ids = contactWallets
    .map((wallet) => wallet.id)
    .filter((id) => known.some((line) => line.destination_wallet_id === id))
  const shareOf = new Map(known.map((line) => [line.destination_wallet_id, cents(line.amount)]))
  const inOrder = [...(mine !== undefined ? [cents(mine.amount)] : []), ...ids.map((id) => shareOf.get(id) ?? 0)]
  const people = inOrder.length
  const equal =
    known.length === transfers.length &&
    people > 0 &&
    splitEqually(total, people).every((share, index) => share === inOrder[index])
  const typedShares: Record<string, string> = {}
  if (mine !== undefined) typedShares.me = centsToAmount(cents(mine.amount))
  for (const id of ids) typedShares[String(id)] = centsToAmount(shareOf.get(id) ?? 0)
  return {
    ...common,
    amount: lines.some((line) => line.amount === null) ? '' : centsToAmount(total),
    paidByWalletId: null,
    myShare: '',
    walletId: mine?.wallet_id ?? transfers[0]?.source_wallet_id ?? null,
    includeMe: mine !== undefined,
    contactWalletIds: ids,
    typedShares: equal ? null : typedShares,
  }
}

/** The ledger fields `recentShareContacts` reads. */
type LedgerLine = Pick<
  Transaction,
  'id' | 'type' | 'date' | 'wallet_id' | 'destination_wallet_id' | 'is_share'
>

/** The Contact Wallet a Transaction shares an expense with, if it does:
 * the one a Share's Transfer (`is_share`) goes to, or the one an Expense
 * is on — the contact who paid. */
function sharedWith(line: LedgerLine): number | null {
  if (line.type === 'transfer') return line.is_share === true ? line.destination_wallet_id : null
  if (line.type === 'expense') return line.wallet_id
  return null
}

/** The Contact Wallets among `contactWallets` the user shared an expense
 * with, the latest first, each once: the Transfer of a Share (`is_share`)
 * names who it was for, an Expense on a Contact Wallet who paid. A
 * Transfer typed by hand is no sharing and counts for nothing. */
export function recentShareContacts(
  transactions: LedgerLine[],
  contactWallets: { id: number }[],
): number[] {
  const contactIds = new Set(contactWallets.map((wallet) => wallet.id))
  const latestFirst = [...transactions].sort((a, b) =>
    a.date === b.date ? b.id - a.id : b.date.localeCompare(a.date),
  )
  const found: number[] = []
  for (const line of latestFirst) {
    const id = sharedWith(line)
    if (id !== null && contactIds.has(id) && !found.includes(id)) found.push(id)
  }
  return found
}

/** How many people the "For" picker suggests before anything is typed. */
const MAX_SUGGESTIONS = 5

/** Who the "For" picker suggests before anything is typed: the recent
 * ones first, then the other Contact Wallets in the form's order, leaving
 * out who is already in — so with a few contacts all of them are one tap
 * away, and with many the usual ones are. */
export function suggestedContacts<W extends { id: number }>(
  contactWallets: W[],
  recentIds: number[],
  chosen: Set<number>,
): W[] {
  const free = contactWallets.filter((wallet) => !chosen.has(wallet.id))
  const recent = recentIds
    .map((id) => free.find((wallet) => wallet.id === id))
    .filter((wallet): wallet is W => wallet !== undefined)
  const others = free.filter((wallet) => !recent.includes(wallet))
  return [...recent, ...others].slice(0, MAX_SUGGESTIONS)
}
