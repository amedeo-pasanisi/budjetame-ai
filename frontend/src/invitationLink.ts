/** A Contact Wallet's invitation link (issue #155, ADR-0040): the app's
 * own origin, the `/join` path and the invitation's token. The app has no
 * router — every path serves the same page — so the shell recognises the
 * link by its query parameter alone. It is not called `token`: the shell
 * reads that one, on any path, as a password-reset token. */

export const INVITE_PARAM = 'invite'

/** The link to send for an invitation token. */
export function invitationLink(invitationToken: string): string {
  return `${window.location.origin}/join?${INVITE_PARAM}=${encodeURIComponent(invitationToken)}`
}

/** The invitation token the app was opened with, if any. */
export function invitationTokenFromLocation(): string | null {
  const value = new URLSearchParams(window.location.search).get(INVITE_PARAM)
  return value === null || value === '' ? null : value
}
