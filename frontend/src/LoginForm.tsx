import { useState, type FormEvent } from 'react'
import { useIntl } from 'react-intl'

import { ApiError } from './api'
import { FormError, FormStatus } from './FormError'
import { GoogleButton } from './GoogleButton'
import { PrivacyNoticeLink } from './PrivacyNoticeLink'
import { Card, Screen } from './Screen'

type Mode = 'signin' | 'signup' | 'forgot'

type LoginFormProps = {
  onLogin: (email: string, password: string) => Promise<void>
  onSignUp: (email: string, password: string) => Promise<void>
  onGoogleSignIn: (idToken: string) => Promise<void>
  onForgotPassword: (email: string) => Promise<void>
  /** The message id of a line saying why the visitor is here, shown above
   * the form — an invitation link opened while signed out (issue #155).
   * The auth screen itself is unchanged. */
  notice?: string
}

export function LoginForm({
  onLogin,
  onSignUp,
  onGoogleSignIn,
  onForgotPassword,
  notice,
}: LoginFormProps) {
  const { formatMessage } = useIntl()
  const [mode, setMode] = useState<Mode>('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [resetSent, setResetSent] = useState(false)
  // A rejected Google sign-in, said beside the Google button: it is not a
  // refusal of the form below, whose own error line stays for the fields.
  const [googleFailed, setGoogleFailed] = useState(false)

  /** Hand Google's ID token on. A rejection (clock skew, wrong origin, an
   * unverified Google email) used to leave the screen exactly as it was;
   * the visitor is told, and the password form remains the fallback. */
  const handleGoogleIdToken = async (idToken: string) => {
    setGoogleFailed(false)
    try {
      await onGoogleSignIn(idToken)
    } catch {
      setGoogleFailed(true)
    }
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setSubmitting(true)
    setError(null)
    try {
      if (mode === 'forgot') {
        await onForgotPassword(email)
        setResetSent(true)
      } else if (mode === 'signin') {
        await onLogin(email, password)
      } else {
        await onSignUp(email, password)
      }
    } catch (err) {
      // The auth doors are metered (backend `app/auth_throttle.py`): a 429
      // is no verdict on what was typed, so it is said as what it is.
      if (err instanceof ApiError && err.status === 429) {
        setError(formatMessage({ id: 'auth.error.tooMany' }))
      } else if (mode === 'forgot') {
        setError(formatMessage({ id: 'auth.error.forgot' }))
      } else if (mode === 'signin') {
        setError(
          err instanceof ApiError && err.status === 401
            ? formatMessage({ id: 'auth.error.signIn.401' })
            : formatMessage({ id: 'auth.error.signIn.other' }),
        )
      } else {
        setError(
          err instanceof ApiError && err.status === 409
            ? formatMessage({ id: 'auth.error.signUp.409' })
            : err instanceof ApiError && err.status === 422
              ? formatMessage({ id: 'auth.error.signUp.422' })
              : formatMessage({ id: 'auth.error.signUp.other' }),
        )
      }
    } finally {
      setSubmitting(false)
    }
  }

  const switchMode = (next: Mode) => {
    setMode(next)
    setError(null)
    setResetSent(false)
    setGoogleFailed(false)
  }

  const signUp = mode === 'signup'

  return (
    <Screen>
      <Card>
        <h1 className="text-2xl font-semibold text-slate-900">Budjetame</h1>
        <p className="mt-1 text-sm text-slate-500">
          {mode === 'forgot'
            ? formatMessage({ id: 'auth.forgotTitle' })
            : signUp
              ? formatMessage({ id: 'auth.signUpTitle' })
              : formatMessage({ id: 'auth.signInTitle' })}
        </p>
        {notice !== undefined && (
          <p className="mt-4 rounded-lg bg-indigo-50 px-3 py-2 text-sm text-indigo-900">
            {formatMessage({ id: notice })}
          </p>
        )}
        {mode !== 'forgot' && (
          <>
            <div className="mt-6">
              <GoogleButton onIdToken={handleGoogleIdToken} />
              {googleFailed && (
                <FormError className="mt-2 text-sm text-red-600">
                  {formatMessage({ id: 'auth.error.google' })}
                </FormError>
              )}
            </div>
            <div className="mt-4 flex items-center gap-3">
              <div className="h-px flex-1 bg-slate-200" />
              <span className="text-xs text-slate-400">{formatMessage({ id: 'auth.or' })}</span>
              <div className="h-px flex-1 bg-slate-200" />
            </div>
          </>
        )}
        {resetSent ? (
          <div className="mt-6 space-y-4">
            <FormStatus className="text-sm text-slate-700">
              {formatMessage({ id: 'auth.resetSentTitle' })}
            </FormStatus>
            <button
              type="button"
              onClick={() => switchMode('signin')}
              className="w-full rounded-lg bg-indigo-600 px-4 py-2 font-medium text-white"
            >
              {formatMessage({ id: 'auth.backToSignIn' })}
            </button>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="mt-4 space-y-4">
            <div>
              <label htmlFor="email" className="block text-sm font-medium text-slate-700">
                {formatMessage({ id: 'auth.email' })}
              </label>
              <input
                id="email"
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                placeholder={formatMessage({ id: 'auth.emailPlaceholder' })}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none"
              />
            </div>
            {mode !== 'forgot' && (
              <div>
                <label htmlFor="password" className="block text-sm font-medium text-slate-700">
                  {formatMessage({ id: 'auth.password' })}
                </label>
                <input
                  id="password"
                  type="password"
                  required
                  minLength={signUp ? 8 : undefined}
                  autoComplete={signUp ? 'new-password' : 'current-password'}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none"
                />
              </div>
            )}
            {error !== null && <FormError>{error}</FormError>}
            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-indigo-600 px-4 py-2 font-medium text-white disabled:opacity-60"
            >
              {submitting
                ? mode === 'forgot'
                  ? formatMessage({ id: 'auth.sending' })
                  : signUp
                    ? formatMessage({ id: 'auth.creating' })
                    : formatMessage({ id: 'auth.signingIn' })
                : mode === 'forgot'
                  ? formatMessage({ id: 'auth.sendReset' })
                  : signUp
                    ? formatMessage({ id: 'auth.signUp' })
                    : formatMessage({ id: 'auth.signIn' })}
            </button>
          </form>
        )}
        {/* The privacy notice (GDPR art. 13), at the point of collection:
         * creating an Account is where the data starts, so that mode says
         * what the visitor confirms; the other modes keep the plain link. */}
        <p className="mt-4 text-center text-xs text-slate-500">
          {signUp ? (
            formatMessage(
              { id: 'auth.privacy.signUp' },
              { link: (chunks) => <PrivacyNoticeLink>{chunks}</PrivacyNoticeLink> },
            )
          ) : (
            <PrivacyNoticeLink />
          )}
        </p>
        <p className="mt-4 text-center text-sm text-slate-500">
          {mode === 'signin' && (
            <>
              {formatMessage({ id: 'auth.forgotPassword' })}{' '}
              <button
                type="button"
                onClick={() => switchMode('forgot')}
                className="font-medium text-indigo-600"
              >
                {formatMessage({ id: 'auth.resetIt' })}
              </button>
            </>
          )}
        </p>
        <p className="mt-2 text-center text-sm text-slate-500">
          {mode === 'forgot' ? (
            <>
              {formatMessage({ id: 'auth.remembered' })}{' '}
              <button
                type="button"
                onClick={() => switchMode('signin')}
                className="font-medium text-indigo-600"
              >
                {formatMessage({ id: 'auth.signInLink' })}
              </button>
            </>
          ) : signUp ? (
            <>
              {formatMessage({ id: 'auth.alreadyAccount' })}{' '}
              <button
                type="button"
                onClick={() => switchMode('signin')}
                className="font-medium text-indigo-600"
              >
                {formatMessage({ id: 'auth.signInLink' })}
              </button>
            </>
          ) : (
            <>
              {formatMessage({ id: 'auth.noAccount' })}{' '}
              <button
                type="button"
                onClick={() => switchMode('signup')}
                className="font-medium text-indigo-600"
              >
                {formatMessage({ id: 'auth.signUpLink' })}
              </button>
            </>
          )}
        </p>
      </Card>
    </Screen>
  )
}