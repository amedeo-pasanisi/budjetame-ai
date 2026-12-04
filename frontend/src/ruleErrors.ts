import type { IntlShape } from 'react-intl'

/** What a refused write carries when its rule names itself (issue #152):
 * the server's 422 has, beside its English `detail`, a stable `code` and
 * the names the sentence needs. Read by shape, not by class: the API
 * barrel — and with it `ApiError` — is replaced in tests. */
type Coded = { code?: unknown; params?: unknown }

/** The sentence for a refusal, in the user's Language: the catalog entry
 * `rule.<code>` when the server named the rule and the catalog knows it,
 * `fallback` — already a catalog string — otherwise. The server's English
 * `detail` is never shown: every rule a Shared Expense or Contact link
 * screen can meet is said from the catalog, in English and Italian. */
export function ruleErrorMessage(
  intl: Pick<IntlShape, 'formatMessage' | 'messages'>,
  error: unknown,
  fallback: string,
): string {
  const { code, params } = (error ?? {}) as Coded
  if (typeof code !== 'string') return fallback
  const id = `rule.${code}`
  if (!(id in intl.messages)) return fallback
  return intl.formatMessage(
    { id },
    typeof params === 'object' && params !== null ? (params as Record<string, string>) : {},
  )
}
