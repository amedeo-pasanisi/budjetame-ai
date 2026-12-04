import { describe, expect, it } from 'vitest'

import { recentShareContacts, splitEqually, suggestedContacts } from './sharedExpenses'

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

/** Who the "For" picker suggests before anything is typed: with many
 * Contact Wallets, a long list of checkboxes hid who took part. */
describe('recentShareContacts', () => {
  const contacts = [{ id: 3 }, { id: 4 }, { id: 8 }]
  const tx = (over: Record<string, unknown>) => ({
    id: 1,
    type: 'transfer' as const,
    date: '2026-12-01',
    wallet_id: null,
    source_wallet_id: 5,
    destination_wallet_id: null,
    is_share: false,
    ...over,
  })

  it('names the Contact Wallets I shared with, the latest first, each once', () => {
    expect(
      recentShareContacts(
        [
          tx({ id: 1, date: '2026-11-01', destination_wallet_id: 3, is_share: true }),
          tx({ id: 2, date: '2026-12-02', destination_wallet_id: 4, is_share: true }),
          tx({ id: 3, date: '2026-12-01', destination_wallet_id: 3, is_share: true }),
        ],
        contacts,
      ),
    ).toEqual([4, 3])
  })

  it('counts an Expense a contact paid, but not a hand-typed Transfer', () => {
    expect(
      recentShareContacts(
        [
          tx({ id: 1, date: '2026-12-03', destination_wallet_id: 4 }),
          tx({ id: 2, date: '2026-12-02', type: 'expense', wallet_id: 8, source_wallet_id: null }),
          tx({ id: 3, date: '2026-12-01', type: 'expense', wallet_id: 5, source_wallet_id: null }),
        ],
        contacts,
      ),
    ).toEqual([8])
  })
})

describe('suggestedContacts', () => {
  const contacts = [1, 2, 3, 4, 5, 6, 7].map((id) => ({ id }))
  const ids = (list: { id: number }[]) => list.map((wallet) => wallet.id)

  it('puts the recent ones first, then the others in list order, five at most', () => {
    expect(ids(suggestedContacts(contacts, [6, 2], new Set()))).toEqual([6, 2, 1, 3, 4])
  })

  it('leaves out who is already in, and recent ids that are no active Contact Wallet', () => {
    expect(ids(suggestedContacts(contacts, [9, 6, 2], new Set([6, 1])))).toEqual([2, 3, 4, 5, 7])
  })
})
