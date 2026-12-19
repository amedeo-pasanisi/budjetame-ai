/** A rejected Google sign-in reaches the auth screen (it used to be
 * swallowed in App, and the screen stayed exactly as it was). The whole
 * signed-out app is rendered: the visitor chooses Google, Google hands a
 * token back, the backend refuses it. The api barrel lists only what the
 * signed-out tree touches; the Google Identity glue is stubbed — jsdom has
 * no window.google — with a button standing in for Google's own. */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import App from './App'
import { googleSignIn } from './api'

vi.mock('./api', () => {
  class ApiError extends Error {
    status: number

    constructor(message: string, status: number) {
      super(message)
      this.status = status
    }
  }
  return {
    ApiError,
    TOKEN_KEY: 'budjetame.token',
    setLocale: vi.fn(),
    fetchAuthConfig: vi.fn(async () => ({ google_client_id: 'x.apps.googleusercontent.com' })),
    googleSignIn: vi.fn(),
  }
})

vi.mock('./googleIdentity', () => ({
  loadGoogleIdentityScript: vi.fn(async () => {}),
  renderGoogleButton: (
    container: HTMLElement,
    _clientId: string,
    onIdToken: (idToken: string) => void,
  ) => {
    const button = document.createElement('button')
    button.textContent = "Google's own button"
    button.addEventListener('click', () => onIdToken('google-issued-id-token'))
    container.appendChild(button)
  },
}))

const googleSignInMock = vi.mocked(googleSignIn)

afterEach(() => {
  localStorage.clear()
  document.documentElement.lang = 'en'
})

describe('App: a Google sign-in the backend refuses', () => {
  it('is said on the auth screen, and the password form is still there', async () => {
    googleSignInMock.mockRejectedValue(new Error('Invalid Google token'))
    render(<App />)

    fireEvent.click(await screen.findByRole('button', { name: 'Continue with Google' }))
    fireEvent.click(await screen.findByRole('button', { name: "Google's own button" }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not sign in with Google. Try again, or use your email and password.',
    )
    expect(googleSignInMock).toHaveBeenCalledWith('google-issued-id-token')
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeInTheDocument()
    expect(localStorage.getItem('budjetame.token')).toBeNull()
  })
})
