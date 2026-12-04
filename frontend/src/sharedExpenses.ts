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

/** The lines of a bundle the Assistant wrote — the Draft Transactions the
 * form would write — read back as what the form shows (issue #161): who
 * paid, the paying Wallet, the people and their Shares, equal when they
 * are the form's own equal split. A person whose Contact Wallet is still
 * to choose is left out, for the user to tick. `contactWallets` is the
 * form's list, whose order the equal split follows. */
export function sharedExpenseStart(
  lines: {
    type: string | null
    amount: string | null
    date: string | null
    description: string | null
    wallet_id: number | null
    source_wallet_id: number | null
    destination_wallet_id: number | null
    category_id: number | null
  }[],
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
  const contactPaid =
    transfers.length === 0 &&
    mine !== undefined &&
    contactWallets.some((wallet) => wallet.id === mine.wallet_id)
  if (contactPaid) {
    return {
      ...common,
      amount: '',
      paidByWalletId: mine.wallet_id,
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
