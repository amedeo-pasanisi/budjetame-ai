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

/** The rules a Recurring link can be refused for (ADR-0041), by code: the
 * Transaction form says them under its link rows rather than in the banner
 * (ADR-0029). Listed one by one, so a code is never routed by the look of
 * its name: a new link rule the server names is added here and, as
 * `rule.<code>`, to both catalogs — `ruleErrors.test.ts` holds the three
 * together. Most carry the definition's `name`, and the Occurrence's
 * `date` where one is at stake, so the sentence says which link. */
export const LINK_RULES: ReadonlySet<string> = new Set([
  'transaction.recurring_cost_not_found',
  'transaction.recurring_income_not_found',
  'transaction.frozen_recurring_cost',
  'transaction.frozen_recurring_income',
  'transaction.cost_link_expense_only',
  'transaction.income_link_income_only',
  'transaction.cost_link_destination',
  'transaction.income_link_source',
  'transaction.contact_to_contact_link',
  'transaction.link_transfer_pair',
  'transaction.link_not_on_transaction',
  'transaction.link_listed_twice',
  'transaction.link_occurrence_twice',
  'transaction.occurrence_paid',
])
