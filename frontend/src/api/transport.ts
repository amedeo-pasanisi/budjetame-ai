/** The shared API transport: one place that knows the base URL, the bearer
 * token, and how a non-OK response becomes an ApiError (issue #17). Every
 * resource module (auth, wallets, categories, transactions, dashboard,
 * import) goes through `request()`; nothing else touches `fetch` or the
 * wire format — but for the live signal's stream (`changeStream.ts`, issue
 * #159), which never ends and so cannot be a `request()`.
 */

import { bumpDataVersion } from './dataVersion'

const API_BASE = '/api'

/** Read-only endpoints that still speak POST — the import pipeline's
 * computations (ADR-0022): they write nothing, so they must not bump the
 * cache clock. Every other successful non-GET changes the Account's data
 * and does bump. */
const READ_ONLY_POSTS = new Set([
  '/import/preview',
  '/import/validate-row',
  '/import/revalidate-rows',
])

export const TOKEN_KEY = 'budjetame.token'

export class ApiError extends Error {
  readonly status: number

  /** The backend's parsed `detail` when the response carried one — a string,
   * or a structured object like the category merge conflict (ADR-0007). */
  readonly detail: unknown

  /** The name of the rule a 422 broke, when the server names it (issue
   * #152): `ruleErrorMessage` says it from the catalog, with `params`. */
  readonly code?: string

  readonly params?: Record<string, string>

  constructor(
    message: string,
    status: number,
    detail?: unknown,
    code?: string,
    params?: Record<string, string>,
  ) {
    super(message)
    this.status = status
    this.detail = detail
    this.code = code
    this.params = params
  }
}

/** Human message for an API failure, shared by every screen. The status codes
 * are part of the API contract (409 duplicate name, 422 validation). */
export function apiErrorMessage(
  error: ApiError,
  conflictMessage: string,
  fallback: string,
): string {
  if (error.status === 409) return conflictMessage
  if (error.status === 422) return 'Check the fields and try again.'
  return fallback
}

/** The backend's error detail, when it carries one (e.g. "Unknown wallet
 * 'X'"); the generic fallback otherwise. A string detail becomes the
 * message; a structured detail (ADR-0007's merge conflict) contributes its
 * `message` field and stays attached to the ApiError for the caller. */
function messageOr(detail: unknown, fallback: string): string {
  if (typeof detail === 'string' && detail !== '') {
    return detail
  }
  if (
    typeof detail === 'object' &&
    detail !== null &&
    typeof (detail as { message?: unknown }).message === 'string' &&
    (detail as { message: string }).message !== ''
  ) {
    return (detail as { message: string }).message
  }
  return fallback
}

type RequestOptions = {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  token?: string
  /** JSON body: serialized and sent with a Content-Type header. */
  json?: unknown
  /** Multipart body (import upload): sent as-is; the browser sets the boundary. */
  formData?: FormData
  /** Extra request headers (the Assistant model listing sends the key it is
   * about to save in one, issue #127). */
  headers?: Record<string, string>
  /** The message carried by the ApiError when the request fails. */
  errorMessage: string
  /** Import endpoints surface the backend's error detail when it has one;
   * everything else shows the fixed `errorMessage`. */
  readDetail?: boolean
}

/** One fetch against the API: base URL, bearer token and JSON headers applied
 * here, a non-OK response thrown here as an ApiError. Callers parse the
 * response body (or ignore it for 204 deletes). */
export async function request(path: string, options: RequestOptions): Promise<Response> {
  const headers: Record<string, string> = { ...options.headers }
  if (options.token !== undefined) headers.Authorization = `Bearer ${options.token}`
  if (options.json !== undefined) headers['Content-Type'] = 'application/json'
  const method = options.method ?? 'GET'
  const response = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body: options.json !== undefined ? JSON.stringify(options.json) : options.formData,
  })
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as {
      detail?: unknown
      code?: unknown
      params?: unknown
    } | null
    const detail = body?.detail ?? undefined
    throw new ApiError(
      options.readDetail === true ? messageOr(detail, options.errorMessage) : options.errorMessage,
      response.status,
      detail,
      typeof body?.code === 'string' ? body.code : undefined,
      typeof body?.params === 'object' && body.params !== null
        ? (body.params as Record<string, string>)
        : undefined,
    )
  }
  // A successful write changed the Account's data: bump the cache clock so
  // every mounted tab re-fetches in the background (ADR-0022). Reads and
  // the import pipeline's computation endpoints never bump.
  if (method !== 'GET' && !READ_ONLY_POSTS.has(path)) {
    bumpDataVersion()
  }
  return response
}
