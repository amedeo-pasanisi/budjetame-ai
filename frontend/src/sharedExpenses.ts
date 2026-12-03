/** Pure helpers for Shared Expenses (issue #141), outside the api barrel so
 * they stay real under a mocked one. */

/** An equal split in integer cents: each Share floored to the cent, the
 * leftover cents one each in the order given — which must be the Group's
 * Member order. It is the server's own rule, repeated here only so the
 * form can show the Shares before Save; the server remains the authority. */
export function splitEqually(cents: number, memberIds: number[]): Map<number, number> {
  const base = Math.floor(cents / memberIds.length)
  const rest = cents - base * memberIds.length
  return new Map(memberIds.map((id, index) => [id, base + (index < rest ? 1 : 0)]))
}

/** Integer cents as the wire's euro string (`3334` → `"33.34"`). */
export function centsToAmount(cents: number): string {
  return (cents / 100).toFixed(2)
}
