/** Display helpers for Recurring definitions (issues #56, #60): the interval
 * text, the ordering and the Due Month sections read the same on the Costs
 * and the Incomes sides (ADR-0011, ADR-0033). */

import type { IntervalUnit } from './api'

const UNIT_LABELS: Record<IntervalUnit, [string, string]> = {
  days: ['day', 'days'],
  weeks: ['week', 'weeks'],
  months: ['month', 'months'],
  years: ['year', 'years'],
}

/** The interval as display text: "Every month", "Every 2 weeks", "Every
 * 5 days", "Every year" — singular for 1, plural otherwise. */
export function intervalText(value: number, unit: IntervalUnit): string {
  const [one, many] = UNIT_LABELS[unit]
  return value === 1 ? `Every ${one}` : `Every ${value} ${many}`
}

/** Definitions ordered by the date of their oldest Unpaid, un-Skipped
 * Occurrence ascending, ties by name — the one order the Recurring screen
 * renders, and the date that places each one in its Due Month section
 * (issue #134). Not the next due date: that one ignores payments, so a
 * definition paid ahead would sort into a month with nothing left to pay.
 * Locally upserted rows go through here too. A frozen definition carries
 * no such date; the Frozen Recurring section falls back to the name. */
export function sortByDueDate<
  T extends { next_unpaid_occurrence_date: string | null; name: string },
>(items: T[]): T[] {
  return [...items].sort((a, b) => {
    const aDate = a.next_unpaid_occurrence_date ?? ''
    const bDate = b.next_unpaid_occurrence_date ?? ''
    return (
      aDate.localeCompare(bDate) ||
      a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })
    )
  })
}

/** Active definitions grouped by Due Month (issue #134; CONTEXT.md): the
 * month — "YYYY-MM" — of each one's oldest Unpaid, un-Skipped Occurrence,
 * past, current or future. Sections come out in the order their first
 * definition arrives and keep the incoming row order, so a list already in
 * the screen's one order yields sections oldest month first. Only months
 * that hold a definition appear. */
export function dueMonthSections<T extends { next_unpaid_occurrence_date: string | null }>(
  items: T[],
): { month: string; items: T[] }[] {
  const sections: { month: string; items: T[] }[] = []
  for (const item of items) {
    const month = (item.next_unpaid_occurrence_date ?? '').slice(0, 7)
    const last = sections[sections.length - 1]
    if (last !== undefined && last.month === month) {
      last.items.push(item)
    } else {
      sections.push({ month, items: [item] })
    }
  }
  return sections
}
