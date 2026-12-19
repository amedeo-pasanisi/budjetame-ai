import { useEffect, useRef, type ReactNode } from 'react'

type ModalShellProps = {
  /** The accessible name of the dialog (e.g. "Edit category"). */
  label: string
  onClose: () => void
  children: ReactNode
}

// The open modals, innermost last (ADR-0013's stacked-modal contract): the
// inline entity modals stack on top of the form modals that opened them,
// and one Escape press must close only the topmost — the listeners below
// would otherwise all fire for the same keypress and take the whole stack
// down, losing the outer form's draft.
const openModals: number[] = []
let nextModalId = 0

// The page-behind scroll lock, reference-counted across the stack: the
// first shell to lock remembers what the body had, the last to unlock
// restores it. Per-shell save/restore broke under stacking: a parent
// re-render (the cache clock bumping after an inline Wallet/Category
// creation, ADR-0022) re-ran both shells' effects in tree order — the
// outer's cleanup restored '', the inner's restored 'hidden', then the
// outer's setup re-captured 'hidden' as "previous" and left the page locked
// after every modal had closed. A count is also indifferent to unmount
// order.
let lockedShells = 0
let overflowBeforeLock = ''

function lockPageScroll(): void {
  if (lockedShells === 0) {
    overflowBeforeLock = document.body.style.overflow
    document.body.style.overflow = 'hidden'
  }
  lockedShells += 1
}

function unlockPageScroll(): void {
  lockedShells -= 1
  if (lockedShells === 0) {
    document.body.style.overflow = overflowBeforeLock
  }
}

// What Tab can land on inside a panel. A control under a `hidden` ancestor
// is skipped by the browser's own Tab order too; layout-based checks
// (offsetParent) are avoided so the rule reads the same under jsdom.
const TABBABLE = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

function tabbableIn(panel: HTMLElement): HTMLElement[] {
  return Array.from(panel.querySelectorAll<HTMLElement>(TABBABLE)).filter(
    (element) => element.closest('[hidden]') === null,
  )
}

/** Keep Tab inside the panel (WCAG 2.4.3; `aria-modal` promises it): the
 * browser walks the controls in between, and only the two ends — or a
 * focus that is somewhere outside, on the page behind — are redirected. */
function containTab(event: KeyboardEvent, panel: HTMLElement): void {
  const tabbable = tabbableIn(panel)
  if (tabbable.length === 0) {
    event.preventDefault()
    panel.focus()
    return
  }
  const first = tabbable[0]
  const last = tabbable[tabbable.length - 1]
  const active = document.activeElement
  const outside = active === null || active === panel || !panel.contains(active)
  if (event.shiftKey && (outside || active === first)) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && ((outside && active !== panel) || active === last)) {
    event.preventDefault()
    first.focus()
  }
}

/** The shared modal shell (issue #41; ADR-0008), used by every modal. The
 * dialog centers vertically on every screen size, fully inside the viewport
 * with rounded corners on all sides and a small side margin on phones; tall
 * content scrolls inside the modal. The three dismissal paths — backdrop
 * tap, Escape, and Cancel (via the form's onCancel) — all abandon the draft
 * without saving. The page behind is scroll-locked while open. With modals
 * stacked (ADR-0013), Escape closes only the topmost: the shell registers
 * itself in a module-level stack and its keydown listener yields when it is
 * not the topmost, so one keypress closes exactly one modal.
 *
 * The shell also owns the keyboard focus (WCAG 2.4.3, 4.1.2): opening moves
 * it into the dialog — onto the panel itself, so a screen reader announces
 * the dialog's name, unless a field inside already took it (autoFocus) —
 * Tab stays within the topmost modal, and closing hands the focus back to
 * the control that opened it. */
export function ModalShell({ label, onClose, children }: ModalShellProps) {
  const panelRef = useRef<HTMLDivElement>(null)
  const modalIdRef = useRef(0)
  if (modalIdRef.current === 0) {
    modalIdRef.current = ++nextModalId
  }
  // The place in the stack is taken once per mount, apart from the listener
  // below: that effect re-runs whenever the parent passes a new onClose,
  // and re-registering there moved an outer modal back on top of the inner
  // one it had just opened — Escape and Tab then answered for the wrong
  // modal.
  useEffect(() => {
    const id = modalIdRef.current
    openModals.push(id)
    return () => {
      const index = openModals.indexOf(id)
      if (index !== -1) {
        openModals.splice(index, 1)
      }
    }
  }, [])
  useEffect(() => {
    const id = modalIdRef.current
    const onKeyDown = (event: KeyboardEvent) => {
      if (openModals[openModals.length - 1] !== id) {
        return
      }
      if (event.key === 'Escape') {
        onClose()
      } else if (event.key === 'Tab' && panelRef.current !== null) {
        containTab(event, panelRef.current)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [onClose])
  // Lock the page behind the modal so the list cannot scroll out from under
  // the draft — once per mount, deliberately apart from the effect above:
  // that one re-runs whenever the parent passes a new onClose, and the lock
  // must not.
  useEffect(() => {
    lockPageScroll()
    return unlockPageScroll
  }, [])
  // Take the focus on open and give it back on close — once per mount, for
  // the same reason as the lock. The opener is restored only while it is
  // still in the document: a row deleted from inside its own modal has no
  // control left to return to.
  useEffect(() => {
    const opener = document.activeElement
    const panel = panelRef.current
    if (panel !== null && !panel.contains(opener)) {
      panel.focus()
    }
    return () => {
      if (opener instanceof HTMLElement && opener.isConnected) {
        opener.focus()
      }
    }
  }, [])

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center"
      // The open modal owns its touches (issue #51): a swipe that starts
      // anywhere inside the overlay — panel or backdrop — must never reach
      // the page behind and switch tabs.
      onTouchStart={(event) => event.stopPropagation()}
    >
      {/* The backdrop is a sibling of the panel so clicks inside the panel
       * never reach it. */}
      <div className="absolute inset-0 bg-slate-900/50" onClick={onClose} aria-hidden="true" />
      <div
        ref={panelRef}
        // Focusable by script only: where the focus lands on open.
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        className="relative mx-4 flex max-h-[92svh] w-full max-w-sm flex-col overflow-hidden rounded-2xl bg-slate-50 shadow-xl focus:outline-none"
      >
        <div className="overflow-y-auto p-4">{children}</div>
      </div>
    </div>
  )
}
