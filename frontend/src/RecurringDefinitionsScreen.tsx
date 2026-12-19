import { useEffect, useMemo, useState } from 'react'
import { useIntl } from 'react-intl'

import { FormError } from './FormError'
import type { LedgerFilterRequest } from './App'
import { TOKEN_KEY, formatEuros, type RecurringDefinition } from './api'
import { useDataVersion } from './api/dataVersion'
import { RecurringDefinitionModal } from './RecurringDefinitionModal'
import { dueMonthSections, intervalText, sortByDueDate } from './recurringDisplay'
import { SIDES, type RecurringSide } from './recurringSide'
import { useUndo } from './undoContext'

/** The modal's draft: create (no definition) or edit (a definition). Null
 * means the modal is closed — one modal serves both, like the Wallets and
 * Categories tabs (issue #49). */
type ModalDraft =
  | { kind: 'create' }
  | { kind: 'edit'; definition: RecurringDefinition }

/** One side of the Recurring tab — Costs or Incomes, one screen, the side
 * as a value (issues #56, #60; ADR-0011, ADR-0033): the active definitions
 * grouped into one section per Due Month (issue #134) — the month of each
 * one's oldest Unpaid, un-Skipped Occurrence, oldest month first — each
 * row showing name, amount, interval, the date of that Occurrence (derived
 * on the backend; the same date that places the row, so header and card
 * always agree), and the Backlog badge (issues #58, #62): the red "N
 * unpaid" badge that answers the original question — what remains to pay,
 * or to receive (ADR-0025). Create, edit, and freeze live in a modal.
 *
 * Row structure (ADR-0026): like the Wallets rows (issue #93), a row is a
 * main tap surface with a sibling trailing ✎ button inside one card —
 * nested buttons are illegal. The tap surface (name, amount, due date,
 * badge) sends the ledger jump (issue #90): the shell opens the
 * Transactions tab pre-filtered to this definition's linked Transactions.
 * The ✎ button opens the edit modal — whose Occurrences section carries
 * the per-Occurrence Skip/Un-skip controls: the card Skip/Un-skip button
 * is gone, and the badge stays the only Backlog signal. The badge is
 * derived state from the API: it refreshes whenever the list reloads (tab
 * switch after a link change) or a saved definition comes back from the
 * modal. */
export function RecurringDefinitionsScreen({
  side,
  requestLedgerFilter,
}: {
  /** Which side the screen shows: its list call, its catalog strings and
   * its Ledger jump kind come from the side table. */
  side: RecurringSide
  /** Send a ledger jump (issue #90): open the Transactions tab with the
   * ledger pre-filtered to one definition. Fired by the whole-row tap
   * surface (ADR-0026). Optional so tests can render the screen bare. */
  requestLedgerFilter?: (request: LedgerFilterRequest) => void
}) {
  const { formatMessage, formatDate, locale } = useIntl()
  const { api, messages, jumpKind, undoKind } = SIDES[side]
  /** One of the side's screen strings. */
  const text = (key: string, values?: Record<string, string | number | null>) =>
    formatMessage({ id: `${messages.screen}.${key}` }, values)
  const token = localStorage.getItem(TOKEN_KEY) ?? ''
  const [definitions, setDefinitions] = useState<RecurringDefinition[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [modal, setModal] = useState<ModalDraft | null>(null)
  const [frozenExpanded, setFrozenExpanded] = useState(false)
  // The cache clock (ADR-0022): a write anywhere re-fetches this list in
  // the background, so the tab is never stale when switched back to.
  const dataVersion = useDataVersion()
  const loadErrorText = text('loadError')
  // The app-wide undo stack (ADR-0034): a deleted frozen definition goes
  // in under this side's kind, and the one an Undo brings back comes out,
  // to reappear in the Frozen Recurring section — same id, still frozen.
  const { pushDeleted, restored } = useUndo()

  // Active and frozen definitions, split from the fetched set
  // (include_frozen=true on the fetch for the collapsed Frozen Recurring
  // section, ADR-0028).
  const active = useMemo(
    () => definitions?.filter((definition) => !definition.frozen) ?? null,
    [definitions],
  )
  const frozen = useMemo(
    () => definitions?.filter((definition) => definition.frozen) ?? null,
    [definitions],
  )

  // The active list as Due Month sections (issue #134), derived at render
  // time from the one order.
  const sections = useMemo(() => dueMonthSections(active ?? []), [active])
  /** "2026-12" → "December 2026" / "Dicembre 2026": the section header,
   * always with the year, in the Account's Locale. It opens with a capital
   * letter in every locale, like the other section headers — Italian
   * writes month names lowercase, so the formatted text is capitalised. */
  const monthLabel = (month: string) => {
    const [year, monthIndex] = month.split('-').map(Number)
    const label = formatDate(new Date(year, monthIndex - 1, 1), {
      month: 'long',
      year: 'numeric',
    })
    return label.charAt(0).toLocaleUpperCase(locale) + label.slice(1)
  }

  useEffect(() => {
    let cancelled = false
    api
      .fetchAll(token, true)
      .then((loaded) => {
        if (cancelled) return
        setDefinitions(sortByDueDate(loaded))
      })
      .catch(() => {
        if (!cancelled) setLoadError(loadErrorText)
      })
    return () => {
      cancelled = true
    }
  }, [api, token, dataVersion, loadErrorText])

  const closeModal = () => {
    setModal(null)
  }

  /** Upsert the saved definition and keep the one order. */
  const upsert = (saved: RecurringDefinition) => {
    setDefinitions((current) => {
      if (current === null) {
        return [saved]
      }
      return sortByDueDate(
        current.some((existing) => existing.id === saved.id)
          ? current.map((existing) => (existing.id === saved.id ? saved : existing))
          : [...current, saved],
      )
    })
    closeModal()
  }

  /** Delete (ADR-0034): the row leaves the list — the Frozen Recurring
   * section collapses away when it was the last — and the deleted row
   * enters the undo stack; its toast is the confirmation. */
  const handleDeleted = (deleted: RecurringDefinition) => {
    setDefinitions((current) =>
      current === null ? current : current.filter((existing) => existing.id !== deleted.id),
    )
    closeModal()
    pushDeleted(
      undoKind === 'recurring-cost'
        ? { kind: 'recurring-cost', entity: deleted }
        : { kind: 'recurring-income', entity: deleted },
    )
  }

  // An Undo restored a definition of this side's kind (ADR-0034): upsert
  // it, still frozen, so it reappears in the Frozen Recurring section.
  useEffect(() => {
    if (restored === null) return
    if (restored.kind !== 'recurring-cost' && restored.kind !== 'recurring-income') return
    if (restored.kind !== undoKind) return
    const definition = restored.entity
    setDefinitions((current) => {
      if (current === null) return [definition]
      return sortByDueDate(
        current.some((existing) => existing.id === definition.id)
          ? current.map((existing) => (existing.id === definition.id ? definition : existing))
          : [...current, definition],
      )
    })
  }, [restored, undoKind])

  /** One row's card: the main tap surface (the ledger jump) and the
   * trailing ✎ button. Frozen rows read the frozen text and carry
   * no badge: a frozen definition's Timeline generates nothing (ADR-0028). */
  const row = (definition: RecurringDefinition) => (
    <li key={definition.id}>
      <div className="flex items-center rounded-2xl border border-slate-200 bg-white shadow-sm">
        <button
          type="button"
          onClick={() => requestLedgerFilter?.({ kind: jumpKind, id: definition.id })}
          className="flex min-w-0 flex-1 items-center justify-between gap-3 py-3 pl-4 pr-2 text-left"
        >
          <span className="min-w-0">
            <span className="block truncate font-medium text-slate-900">
              {definition.name}
            </span>
            <span className="block truncate text-xs text-slate-500">
              {definition.frozen
                ? text('frozenLine', {
                    interval: intervalText(definition.interval_value, definition.interval_unit, { formatMessage }),
                  })
                : text('due', {
                    interval: intervalText(definition.interval_value, definition.interval_unit, { formatMessage }),
                    date: definition.next_unpaid_occurrence_date,
                  })}
            </span>
          </span>
          <span className="shrink-0 text-right">
            <span className="block font-semibold text-slate-900">
              {formatEuros(definition.amount)}
            </span>
            {!definition.frozen && definition.backlog_count > 0 && (
              <span className="mt-1 inline-block rounded-full bg-red-100 px-2 py-0.5 text-[11px] font-semibold text-red-700">
                {text('backlog', { count: definition.backlog_count })}
              </span>
            )}
          </span>
        </button>
        <button
          type="button"
          aria-label={text('editLabel', { name: definition.name })}
          onClick={() => setModal({ kind: 'edit', definition })}
          className="mr-1.5 grid h-9 w-9 shrink-0 place-items-center rounded-full text-lg text-slate-400 hover:text-slate-700"
        >
          ✎
        </button>
      </div>
    </li>
  )

  return (
    <>
      <div className="flex items-center justify-between">
        <h2 className="font-semibold text-slate-900">{text('title')}</h2>
        <button
          type="button"
          onClick={() => setModal({ kind: 'create' })}
          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white"
        >
          {text('new')}
        </button>
      </div>

      {loadError !== null && <FormError className="mb-4 mt-2 text-sm text-red-600">{loadError}</FormError>}

      {definitions === null ? (
        <p className="mt-3 text-sm text-slate-500">{text('loading')}</p>
      ) : active !== null && active.length === 0 && frozen?.length === 0 ? (
        <p className="mt-3 text-sm text-slate-500">{text('empty')}</p>
      ) : (
        <>
          {/* One section per Due Month (issue #134), in the Wallets
              sections' markup: a past month's header reads like any other
              — the badge stays the only Backlog signal (ADR-0025). */}
          {sections.map((section) => (
            <section
              key={section.month}
              aria-labelledby={`recurring-${side}-${section.month}`}
              className="mt-5"
            >
              <h3
                id={`recurring-${side}-${section.month}`}
                className="text-sm font-medium text-slate-700"
              >
                {monthLabel(section.month)}
              </h3>
              <ul className="mt-2 space-y-3">{section.items.map(row)}</ul>
            </section>
          ))}

          {frozen !== null && frozen.length > 0 && (
            <div className="mt-5">
              <button
                type="button"
                aria-expanded={frozenExpanded}
                onClick={() => setFrozenExpanded((open) => !open)}
                className="w-full rounded-2xl border border-dashed border-slate-300 bg-white px-4 py-3 text-sm font-medium text-slate-600"
              >
                {text('frozen.header', { count: frozen.length })}
              </button>
              {frozenExpanded && <ul className="mt-2 space-y-3">{frozen.map(row)}</ul>}
            </div>
          )}
        </>
      )}

      {modal !== null && (
        <RecurringDefinitionModal
          side={side}
          definition={modal.kind === 'edit' ? modal.definition : undefined}
          onSaved={upsert}
          onFreeze={upsert}
          onUnfreeze={upsert}
          onDeleted={handleDeleted}
          onClose={closeModal}
        />
      )}
    </>
  )
}
