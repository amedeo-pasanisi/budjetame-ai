/** Focus management of the shared modal shell (WCAG 2.4.3 Focus Order,
 * 2.1.2 No Keyboard Trap, 4.1.2): where the keyboard focus is when a modal
 * opens, while Tab walks it, and after it closes — with modals stacked
 * (ADR-0013) only the topmost holds the focus. Asserted on
 * `document.activeElement`, what a keyboard user experiences. */
import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { ModalShell } from './ModalShell'

/** A page with an opener and a modal holding two buttons; the modal can
 * stack a second one on top, as the inline entity modals do. */
function Page({ autoFocusInside = false }: { autoFocusInside?: boolean }) {
  const [open, setOpen] = useState(false)
  const [innerOpen, setInnerOpen] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Open
      </button>
      <button type="button">Behind</button>
      {open && (
        <ModalShell label="Outer" onClose={() => setOpen(false)}>
          <button type="button" onClick={() => setInnerOpen(true)}>
            First
          </button>
          <input aria-label="Name" autoFocus={autoFocusInside} />
          <button type="button" disabled>
            Disabled
          </button>
          <div hidden>
            <button type="button">Hidden</button>
          </div>
          <button type="button" onClick={() => setOpen(false)}>
            Last
          </button>
          {innerOpen && (
            <ModalShell label="Inner" onClose={() => setInnerOpen(false)}>
              <button type="button">Inner first</button>
              <button type="button" onClick={() => setInnerOpen(false)}>
                Inner last
              </button>
            </ModalShell>
          )}
        </ModalShell>
      )}
    </>
  )
}

const open = () => {
  const opener = screen.getByRole('button', { name: 'Open' })
  opener.focus()
  fireEvent.click(opener)
  return opener
}

const tab = (shiftKey = false) =>
  fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Tab', shiftKey })

describe('ModalShell focus management', () => {
  it('moves the focus into the dialog when it opens', () => {
    render(<Page />)

    open()

    expect(screen.getByRole('dialog', { name: 'Outer' })).toHaveFocus()
  })

  it('leaves the focus where a field inside the dialog already took it', () => {
    render(<Page autoFocusInside />)

    open()

    expect(screen.getByLabelText('Name')).toHaveFocus()
  })

  it('Tab from the last control wraps to the first, skipping disabled and hidden ones', () => {
    render(<Page />)
    open()

    screen.getByRole('button', { name: 'Last' }).focus()
    tab()

    expect(screen.getByRole('button', { name: 'First' })).toHaveFocus()
  })

  it('Shift+Tab from the first control wraps to the last', () => {
    render(<Page />)
    open()

    screen.getByRole('button', { name: 'First' }).focus()
    tab(true)

    expect(screen.getByRole('button', { name: 'Last' })).toHaveFocus()
  })

  it('Shift+Tab from the dialog itself, where the focus lands on open, goes to the last control', () => {
    render(<Page />)
    open()

    tab(true)

    expect(screen.getByRole('button', { name: 'Last' })).toHaveFocus()
  })

  it('leaves Tab between two controls inside the dialog to the browser', () => {
    render(<Page />)
    open()

    screen.getByRole('button', { name: 'First' }).focus()
    const notPrevented = tab()

    expect(notPrevented).toBe(true)
    expect(screen.getByRole('button', { name: 'First' })).toHaveFocus()
  })

  it('pulls the focus back in when Tab is pressed from the page behind', () => {
    render(<Page />)
    open()

    screen.getByRole('button', { name: 'Behind' }).focus()
    tab()

    expect(screen.getByRole('button', { name: 'First' })).toHaveFocus()
  })

  it('returns the focus to the control that opened it when it closes', () => {
    render(<Page />)
    const opener = open()

    fireEvent.keyDown(window, { key: 'Escape' })

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(opener).toHaveFocus()
  })

  it('with modals stacked, only the topmost contains Tab, and closing it returns the focus to the one below', () => {
    render(<Page />)
    open()
    const first = screen.getByRole('button', { name: 'First' })
    first.focus()
    fireEvent.click(first)

    expect(screen.getByRole('dialog', { name: 'Inner' })).toHaveFocus()

    screen.getByRole('button', { name: 'Inner last' }).focus()
    tab()
    expect(screen.getByRole('button', { name: 'Inner first' })).toHaveFocus()

    fireEvent.keyDown(window, { key: 'Escape' })

    expect(screen.getByRole('dialog', { name: 'Outer' })).toBeInTheDocument()
    expect(first).toHaveFocus()
  })
})
