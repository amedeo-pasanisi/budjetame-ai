/** The undo toast stack (ADR-0031; one stack for every deletable kind since
 * ADR-0034): up to three toasts at the bottom of the screen, each naming
 * what was deleted — "Wallet deleted · Revolut", "Transaction deleted ·
 * Coffee" — with its own 10-second countdown. Tapping Undo re-creates the
 * entity via client replay. Expiry or dismissal removes a toast.
 *
 * The component takes the current stack of entries, a callback for Undo,
 * and a callback for dismiss, plus the last undo failure to show above the
 * toasts. It manages countdown timers internally: each entry gets a
 * decreasing counter that reaches 0 at UNDO_WINDOW_MS after its createdAt.
 *
 * A toast that holds the pointer or the keyboard focus asks its owner to
 * pause the entry, and to resume it when it lets go (WCAG 2.2.1 Timing
 * Adjustable): the stack lives in the provider, which also expires it, so
 * the pause is a fact of the entry, not of this component. The seconds are
 * for the eye only — inside the `status` live region they would be
 * announced again every second (WCAG 4.1.3), so they are aria-hidden. */

import { useCallback, useEffect, useRef, useState } from 'react'
import { useIntl } from 'react-intl'
import { entryKey, remainingMs, type UndoEntry, type UndoKind } from './undoStack'

export type { UndoEntry } from './undoStack'

type UndoToastStackProps = {
  /** The current undo stack, newest first. */
  stack: UndoEntry[]
  /** Called on Undo tap with the entry to restore. */
  onUndo: (entry: UndoEntry) => void
  /** Called on dismiss or expiry with the entry's key (see `entryKey`). */
  onDismiss: (key: string) => void
  /** Called when a toast starts holding the pointer or the focus, and when
   * it holds neither any more, with the entry's key. Without them the
   * countdown cannot be paused. */
  onPause?: (key: string) => void
  onResume?: (key: string) => void
  /** The last undo failure, shown above the toasts until dismissed. */
  error?: string | null
  onDismissError?: () => void
}

/** The headline each kind's toast opens with. */
const HEADLINE_IDS: Record<UndoKind, string> = {
  transaction: 'undoToast.transactionDeleted',
  wallet: 'undoToast.walletDeleted',
  'recurring-cost': 'undoToast.recurringCostDeleted',
  'recurring-income': 'undoToast.recurringIncomeDeleted',
}

/** How often the countdown ticks (ms). Per the 10-second window, every
 * second is enough — 1-second granularity matches the UX. */
const TICK_MS = 1000

export function UndoToastStack({
  stack,
  onUndo,
  onDismiss,
  onPause,
  onResume,
  error = null,
  onDismissError,
}: UndoToastStackProps) {
  const { formatMessage } = useIntl()
  // Track countdowns: remaining seconds for each entry key.
  // Re-computed every TICK_MS from the entries' createdAt.
  const [countdowns, setCountdowns] = useState<Record<string, number>>({})

  // Track which entries we've already called onDismiss for, to avoid
  // calling it multiple times for the same expired entry.
  const dismissedRef = useRef<Set<string>>(new Set())

  // Refresh countdowns every TICK_MS and expire entries.
  const tick = useCallback(() => {
    const now = Date.now()
    const next: Record<string, number> = {}
    for (const entry of stack) {
      const key = entryKey(entry)
      const remaining = Math.ceil(remainingMs(entry, now) / 1000)
      next[key] = remaining
      if (remaining <= 0 && !dismissedRef.current.has(key)) {
        dismissedRef.current.add(key)
        onDismiss(key)
      }
    }
    setCountdowns(next)
  }, [stack, onDismiss])

  useEffect(() => {
    tick()
    const timer = setInterval(tick, TICK_MS)
    return () => clearInterval(timer)
  }, [tick])

  // Reset dismissed set when the stack empties or fills again.
  const stackEmpty = stack.length === 0
  useEffect(() => {
    dismissedRef.current = new Set()
  }, [stackEmpty])

  // What each toast holds right now: the pointer, the focus, both or
  // neither. It resumes only when it holds neither — the focus leaving a
  // toast the pointer still rests on must not restart the clock.
  const heldRef = useRef<Map<string, { pointer: boolean; focus: boolean }>>(new Map())
  useEffect(() => {
    // An entry that left the stack holds nothing: the same entity deleted
    // again later starts clean.
    const keys = new Set(stack.map(entryKey))
    for (const key of heldRef.current.keys()) {
      if (!keys.has(key)) heldRef.current.delete(key)
    }
  }, [stack])
  const hold = (key: string, what: 'pointer' | 'focus', held: boolean) => {
    const state = heldRef.current.get(key) ?? { pointer: false, focus: false }
    state[what] = held
    heldRef.current.set(key, state)
    if (state.pointer || state.focus) {
      onPause?.(key)
    } else {
      onResume?.(key)
    }
  }

  if (stack.length === 0 && error === null) return null

  return (
    <div
      // A bare div drops its aria-label; as a region the stack is a
      // landmark a screen reader can jump to within the window.
      role="region"
      aria-label={formatMessage({ id: 'undoToast.label' })}
      className="fixed bottom-0 left-1/2 z-50 flex w-full max-w-md -translate-x-1/2 flex-col-reverse gap-2 p-4"
    >
      {stack.map((entry) => {
        const key = entryKey(entry)
        const remaining = countdowns[key] ?? 10
        return (
          <div
            key={key}
            className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-lg"
            role="status"
            onMouseEnter={() => hold(key, 'pointer', true)}
            onMouseLeave={() => hold(key, 'pointer', false)}
            onFocus={() => hold(key, 'focus', true)}
            onBlur={(event) => {
              // Undo → Dismiss stays inside the toast: not a leave.
              if (!event.currentTarget.contains(event.relatedTarget)) {
                hold(key, 'focus', false)
              }
            }}
          >
            <span className="min-w-0 text-sm text-slate-700">
              <span className="font-medium">{formatMessage({ id: HEADLINE_IDS[entry.kind] })}</span>
              {entry.label !== null && (
                <span>{formatMessage({ id: 'undoToast.descriptionSeparator' }, { description: entry.label })}</span>
              )}
            </span>
            <div className="flex shrink-0 items-center gap-3">
              <span aria-hidden="true" className="text-xs tabular-nums text-slate-400">
                {formatMessage({ id: 'undoToast.seconds' }, { remaining })}
              </span>
              <button
                type="button"
                onClick={() => onUndo(entry)}
                className="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-medium text-white hover:bg-indigo-700 active:bg-indigo-800"
              >
                {formatMessage({ id: 'undoToast.undo' })}
              </button>
              <button
                type="button"
                aria-label={formatMessage({ id: 'undoToast.dismiss' })}
                onClick={() => onDismiss(key)}
                className="text-xs text-slate-400 hover:text-slate-600"
              >
                ✕
              </button>
            </div>
          </div>
        )
      })}
      {error !== null && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 shadow-lg"
        >
          <span className="min-w-0">{error}</span>
          <button
            type="button"
            aria-label={formatMessage({ id: 'undoToast.errorDismiss' })}
            onClick={onDismissError}
            className="shrink-0 text-xs text-red-400 hover:text-red-700"
          >
            ✕
          </button>
        </div>
      )}
    </div>
  )
}
