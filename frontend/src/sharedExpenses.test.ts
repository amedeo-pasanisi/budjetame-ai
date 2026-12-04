import { describe, expect, it } from 'vitest'

import { splitEqually } from './sharedExpenses'

/** The form's preview of the equal split must be the server's split
 * (issue #152: the arithmetic lives on the server, the form echoes it).
 * These are the very cases of `backend/tests/test_shared_expenses.py`
 * (`test_save_writes_my_share_as_an_expense_and_a_transfer_to_each_contact`,
 * `test_not_included_writes_only_the_transfers`,
 * `test_leftover_cents_go_one_each_in_the_order_the_form_lists_the_people`):
 * same amounts, same people in the same order — the user first when
 * included — same leftover cents. Change one side, change both. */
describe('splitEqually, pinned to the server split', () => {
  it.each([
    ['60.00 among me, Chicca and Marco', 6000, 3, [2000, 2000, 2000]],
    ['60.00 among Chicca and Marco, me not included', 6000, 2, [3000, 3000]],
    ['100.00 among me, Marco and Chicca: the cent over is mine', 10000, 3, [3334, 3333, 3333]],
    ['0.05 among me, Marco and Chicca: two cents over', 5, 3, [2, 2, 1]],
    ['0.05 among Marco and Chicca, me not included', 5, 2, [3, 2]],
  ])('%s', (_case, cents, people, shares) => {
    expect(splitEqually(cents, people)).toEqual(shares)
  })
})
