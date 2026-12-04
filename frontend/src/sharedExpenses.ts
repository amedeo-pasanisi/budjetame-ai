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
