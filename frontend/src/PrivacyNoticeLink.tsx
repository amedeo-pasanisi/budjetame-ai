import type { ReactNode } from 'react'
import { useIntl } from 'react-intl'

/** Where the privacy notice lives: two static pages served beside the app
 * (`frontend/public/`), one per Locale — the notice must be readable
 * without an Account and without the app's JavaScript. */
function privacyNoticeHref(locale: string): string {
  return locale === 'it' ? '/privacy.it.html' : '/privacy.html'
}

/** The link to the privacy notice (GDPR art. 13: the information is given
 * when the data is collected, so the auth screen carries it; art. 12: it
 * stays easy to find afterwards, so Settings carries it too). The notice
 * of the current Locale opens in a new tab — a half-typed form or an open
 * modal is not lost — and the link says so to a screen reader (WCAG 3.2.5).
 * Underlined: colour alone does not mark a link inside a sentence
 * (WCAG 1.4.1). `children` is the link text when the sentence around it
 * supplies one; the notice's own name otherwise. */
export function PrivacyNoticeLink({ children }: { children?: ReactNode }) {
  const { formatMessage, locale } = useIntl()
  return (
    <a
      href={privacyNoticeHref(locale)}
      target="_blank"
      rel="noopener noreferrer"
      className="font-medium text-indigo-600 underline"
    >
      {children ?? formatMessage({ id: 'privacy.link' })}{' '}
      <span className="sr-only">{formatMessage({ id: 'privacy.newTab' })}</span>
    </a>
  )
}
