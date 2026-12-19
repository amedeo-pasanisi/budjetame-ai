import { useEffect, useId, useRef, useState } from 'react'
import { useIntl } from 'react-intl'

import { fetchAuthConfig } from './api'
import { FormError } from './FormError'
import { loadGoogleIdentityScript, renderGoogleButton } from './googleIdentity'

type GoogleButtonProps = {
  onIdToken: (idToken: string) => void
}

/** Where the visitor is with Google: not chosen yet (our button shows),
 * chosen (Google's script loads and draws its button), or failed. */
type Stage = 'offered' | 'chosen' | 'failed'

/** The "Sign in with Google" button (issue #81): asks the backend for the
 * client id (empty → no button) and hands Google's ID token to the caller.
 *
 * Two clicks, on purpose (GDPR art. 5/6, ePrivacy): loading Google Identity
 * Services from accounts.google.com tells Google of the visit — IP address,
 * its own cookies — so it must not happen for a visitor who signs in with a
 * password. The first click is on our own button and is the visitor's
 * choice; only then is the script loaded and Google's button drawn in its
 * place, for the second click. The line under our button says so.
 *
 * A config failure hides the door — the visitor never asked for it and the
 * password form is the fallback. A script failure comes after the visitor
 * asked, so it is said (role="alert") rather than hidden. */
export function GoogleButton({ onIdToken }: GoogleButtonProps) {
  const { formatMessage } = useIntl()
  const containerRef = useRef<HTMLDivElement>(null)
  const hintId = useId()
  const [clientId, setClientId] = useState<string | null>(null)
  const [hidden, setHidden] = useState(false)
  const [stage, setStage] = useState<Stage>('offered')

  // The caller's callback, as of the last render: the auth screen passes a
  // new function every render, and Google's button must be drawn once —
  // redrawing it on each keystroke in the form flickers the iframe.
  const onIdTokenRef = useRef(onIdToken)
  useEffect(() => {
    onIdTokenRef.current = onIdToken
  }, [onIdToken])

  useEffect(() => {
    let cancelled = false
    fetchAuthConfig()
      .then((config) => {
        if (cancelled) return
        setClientId(config.google_client_id === '' ? null : config.google_client_id)
      })
      .catch(() => {
        if (!cancelled) setHidden(true)
      })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (stage !== 'chosen' || clientId === null) return
    let cancelled = false
    loadGoogleIdentityScript()
      .then(() => {
        const container = containerRef.current
        if (cancelled || container === null) return
        renderGoogleButton(container, clientId, (idToken) => onIdTokenRef.current(idToken))
        // Our button, which had the focus, is gone: put the focus where
        // Google's button now is, so the next Tab enters its iframe
        // instead of starting again from the top of the page (WCAG 2.4.3).
        container.focus()
      })
      .catch(() => {
        if (!cancelled) setStage('failed')
      })
    return () => {
      cancelled = true
    }
  }, [stage, clientId])

  if (hidden || clientId === null) {
    return null
  }
  if (stage === 'failed') {
    return (
      <FormError>{formatMessage({ id: 'auth.google.loadError' })}</FormError>
    )
  }
  if (stage === 'chosen') {
    return <div ref={containerRef} tabIndex={-1} className="w-full focus:outline-none" />
  }
  return (
    <div>
      <button
        type="button"
        onClick={() => setStage('chosen')}
        aria-describedby={hintId}
        className="w-full rounded-full border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700"
      >
        {formatMessage({ id: 'auth.google.continue' })}
      </button>
      <p id={hintId} className="mt-1 text-center text-xs text-slate-500">
        {formatMessage({ id: 'auth.google.hint' })}
      </p>
    </div>
  )
}
