/** Pure helpers for Shared Expenses (issue #141), outside the api barrel so
 * they stay real under a mocked one. */

import type { SharedExpense } from './api/groups'

/** A Shared Expense as the form's starting values, for correcting it
 * (issue #143). Its Shares come back as typed ones unless they are exactly
 * the equal split of its amount among those Members, so an equal split
 * stays one when the amount is corrected. The Wallet and Category are the
 * Account's own and are not in a Shared Expense. */
export function sharedExpenseAsInput(sharedExpense: SharedExpense) {
  const toCents = (amount: string) => eurosToCents(Number(amount))
  const memberIds = sharedExpense.shares.map((share) => share.member_id)
  const equal = splitEqually(toCents(sharedExpense.amount), memberIds)
  const isEqual = sharedExpense.shares.every(
    (share) => equal.get(share.member_id) === toCents(share.amount),
  )
  return {
    date: sharedExpense.date,
    amount: sharedExpense.amount,
    description: sharedExpense.description,
    payerMemberId: sharedExpense.payer_member_id,
    memberIds,
    ...(isEqual
      ? {}
      : {
          shares: sharedExpense.shares.map((share) => ({
            memberId: share.member_id,
            amount: share.amount,
          })),
        }),
  }
}

/** An equal split in integer cents: each Share floored to the cent, the
 * leftover cents one each in the order given — which must be the Group's
 * Member order. It is the server's own rule, repeated here only so the
 * form can show the Shares before Save; the server remains the authority. */
export function splitEqually(cents: number, memberIds: number[]): Map<number, number> {
  const base = Math.floor(cents / memberIds.length)
  const rest = cents - base * memberIds.length
  return new Map(memberIds.map((id, index) => [id, base + (index < rest ? 1 : 0)]))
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
