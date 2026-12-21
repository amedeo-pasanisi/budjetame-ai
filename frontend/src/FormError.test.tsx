/** The form-level announcements (WCAG 4.1.3): an error is an alert, a
 * change of state a status, each keeping the look its call site gives. */
import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'

import { FormError, FormStatus } from './FormError'

describe('FormError', () => {
  it('announces its message as an alert', () => {
    render(<FormError>Could not save the wallet.</FormError>)

    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('Could not save the wallet.')
    expect(alert).toHaveClass('text-sm', 'text-red-600')
  })

  it('keeps the look of its call site', () => {
    render(
      <FormError as="div" className="mt-2 text-xs text-red-600">
        Could not delete the Account.
      </FormError>,
    )

    const alert = screen.getByRole('alert')
    expect(alert.tagName).toBe('DIV')
    expect(alert).toHaveClass('mt-2', 'text-xs')
    expect(alert).not.toHaveClass('text-sm')
  })
})

describe('FormStatus', () => {
  it('announces its message politely, as a status', () => {
    render(<FormStatus className="text-sm text-slate-700">Check your inbox.</FormStatus>)

    const status = screen.getByRole('status')
    expect(status).toHaveTextContent('Check your inbox.')
    expect(status).toHaveClass('text-sm', 'text-slate-700')
  })
})
