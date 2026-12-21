/** The form-level announcements (WCAG 4.1.3 Status Messages), next to the
 * Field Error helper (ADR-0029): a refused write, a failed load or a
 * finished step appears without moving focus, so a screen reader says it
 * only when the element carries a live-region role. One component per
 * role, so no screen forgets it. */
import type { ReactNode } from 'react'

type AnnouncementProps = {
  children: ReactNode
  /** The message's look; each call site keeps the classes it had. */
  className?: string
  /** The element: a paragraph, or a `div` where the site had a box. */
  as?: 'p' | 'div'
}

/** A form- or screen-level error: `role="alert"` interrupts and reads the
 * message as it appears. Render it only while there is an error — the
 * announcement fires on insertion. Field-level messages stay with
 * `FieldError`, which also wires the field's `aria-describedby`. */
export function FormError({
  children,
  className = 'text-sm text-red-600',
  as: Element = 'p',
}: AnnouncementProps) {
  return (
    <Element role="alert" className={className}>
      {children}
    </Element>
  )
}

/** A non-urgent change of state (sent, restoring, done, listening):
 * `role="status"` reads it politely, after what is being said. */
export function FormStatus({ children, className, as: Element = 'p' }: AnnouncementProps) {
  return (
    <Element role="status" className={className}>
      {children}
    </Element>
  )
}
