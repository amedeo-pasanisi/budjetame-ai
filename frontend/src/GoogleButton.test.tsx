/** The "Sign in with Google" button (issue #81): config-driven visibility,
 * script loading, and credential hand-off. Google's script is loaded only
 * once the visitor has chosen Google (GDPR/ePrivacy: loading it tells
 * Google about the visit) — the first click is on our own button. The API and the Google Identity
 * Services glue are mocked — jsdom has neither fetch-to-backend nor
 * window.google. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'

import { GoogleButton } from './GoogleButton'
import { fetchAuthConfig } from './api'
import { loadGoogleIdentityScript, renderGoogleButton } from './googleIdentity'

vi.mock('./api', () => ({
  fetchAuthConfig: vi.fn(),
}))

vi.mock('./googleIdentity', () => ({
  loadGoogleIdentityScript: vi.fn(),
  renderGoogleButton: vi.fn(),
}))

const fetchAuthConfigMock = vi.mocked(fetchAuthConfig)
const loadScriptMock = vi.mocked(loadGoogleIdentityScript)
const renderButtonMock = vi.mocked(renderGoogleButton)

const configured = () =>
  fetchAuthConfigMock.mockResolvedValue({
    google_client_id: 'x.apps.googleusercontent.com',
  })

beforeEach(() => {
  fetchAuthConfigMock.mockReset()
  loadScriptMock.mockReset()
  renderButtonMock.mockReset()
})

describe('GoogleButton (issue #81)', () => {
  it('renders nothing when the backend has no Google client id', async () => {
    fetchAuthConfigMock.mockResolvedValue({ google_client_id: '' })

    const { container } = renderWithIntl(<GoogleButton onIdToken={vi.fn()} />)

    await waitFor(() => expect(fetchAuthConfigMock).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it('hides the button when the config request fails', async () => {
    fetchAuthConfigMock.mockRejectedValue(new Error('network down'))

    const { container } = renderWithIntl(<GoogleButton onIdToken={vi.fn()} />)

    await waitFor(() => expect(fetchAuthConfigMock).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it("once configured, offers our own button and does not load Google's script", async () => {
    configured()
    loadScriptMock.mockResolvedValue(undefined)

    renderWithIntl(<GoogleButton onIdToken={vi.fn()} />)

    expect(await screen.findByRole('button', { name: 'Continue with Google' })).toBeInTheDocument()
    expect(screen.getByText('Google loads only after you choose it.')).toBeInTheDocument()
    expect(loadScriptMock).not.toHaveBeenCalled()
    expect(renderButtonMock).not.toHaveBeenCalled()
  })

  it('reads in Italian', async () => {
    configured()

    renderWithIntl(<GoogleButton onIdToken={vi.fn()} />, { locale: 'it' })

    expect(await screen.findByRole('button', { name: 'Continua con Google' })).toBeInTheDocument()
    expect(screen.getByText('Google viene caricato solo dopo che lo scegli.')).toBeInTheDocument()
  })

  it("on the visitor's click, loads the script and renders Google's button in place of ours", async () => {
    configured()
    loadScriptMock.mockResolvedValue(undefined)

    renderWithIntl(<GoogleButton onIdToken={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Continue with Google' }))

    await waitFor(() =>
      expect(renderButtonMock).toHaveBeenCalledWith(
        expect.any(HTMLElement),
        'x.apps.googleusercontent.com',
        expect.any(Function),
      ),
    )
    expect(loadScriptMock).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('button', { name: 'Continue with Google' })).not.toBeInTheDocument()
  })

  it("moves the focus to where Google's button appears, so the next Tab reaches it", async () => {
    configured()
    loadScriptMock.mockResolvedValue(undefined)

    renderWithIntl(<GoogleButton onIdToken={vi.fn()} />)
    const ours = await screen.findByRole('button', { name: 'Continue with Google' })
    ours.focus()
    fireEvent.click(ours)

    await waitFor(() => expect(renderButtonMock).toHaveBeenCalled())
    expect(renderButtonMock.mock.calls[0][0]).toHaveFocus()
  })

  it('hands the Google ID token to the caller', async () => {
    configured()
    loadScriptMock.mockResolvedValue(undefined)
    renderButtonMock.mockImplementation((_container, _clientId, onIdToken) => {
      onIdToken('google-issued-id-token')
    })
    const onIdToken = vi.fn()

    renderWithIntl(<GoogleButton onIdToken={onIdToken} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Continue with Google' }))

    await waitFor(() => expect(onIdToken).toHaveBeenCalledWith('google-issued-id-token'))
  })

  it("does not render Google's button again when the parent re-renders with a new callback", async () => {
    configured()
    loadScriptMock.mockResolvedValue(undefined)

    const { rerender } = renderWithIntl(<GoogleButton onIdToken={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Continue with Google' }))
    await waitFor(() => expect(renderButtonMock).toHaveBeenCalledTimes(1))

    const latest = vi.fn()
    rerender(<GoogleButton onIdToken={latest} />)
    renderButtonMock.mock.calls[0][2]('token-after-rerender')

    expect(renderButtonMock).toHaveBeenCalledTimes(1)
    expect(latest).toHaveBeenCalledWith('token-after-rerender')
  })

  it('says so when the Google script fails to load, and offers nothing that cannot work', async () => {
    configured()
    loadScriptMock.mockRejectedValue(new Error('blocked'))

    renderWithIntl(<GoogleButton onIdToken={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Continue with Google' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not load Google sign-in. Use your email and password.',
    )
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(renderButtonMock).not.toHaveBeenCalled()
  })
})
