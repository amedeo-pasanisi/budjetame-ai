# Working in this repo

The conventions and test traps that the code and configs do not confess.
Layout, scripts and commands: read the directory tree, `backend/pyproject.toml`,
`frontend/package.json` and the README; this file only caches what a lookup
cannot give.

## Shape of a change

A behaviour change lands as one vertical slice per tier:

- **Backend**: the rule in `backend/app/services/<resource>.py` (raise a
  module-level exception), the wire shape in `backend/app/schemas.py`, the
  handler in `backend/app/<resource>.py` mapping the exception to a status
  (422 rule error with the message as `detail`, 409 name conflict, 403 for
  foreign *and* missing rows, ADR-0003), and the case in
  `backend/tests/test_<resource>.py`. Recurring Costs and Recurring Incomes
  are one module keyed by `Kind` (ADR-0033); a rule lands once there.
  A rule the app must say in both Locales subclasses
  `app.services.rules.RuleError` with a `code`; the handler answers
  `raise rule_violation(error)` (`app/rule_errors.py`), and the screen says
  it with `ruleErrorMessage` from the catalog key `rule.<code>`. A 403 the
  app must say too (the definition a Recurring link names) is a `NotOwned`
  that is also a `RuleError`, answered `raise not_owned(error, detail)`.
  A rule about a Recurring link also goes in `LINK_RULES`
  (`frontend/src/ruleErrors.ts`), or the form says it in its banner.
- **Frontend**: the call in `frontend/src/api/<resource>.ts`, re-exported from
  `frontend/src/api/index.ts` (the barrel every screen imports and every
  test mocks); for Recurring, also the per-side binding in
  `frontend/src/recurringSide.ts`. A screen is a trio: `<X>Screen.tsx`
  (list, state), `<X>Modal.tsx` (shell), `<X>Form.tsx` (fields, actions,
  inline errors). Every user-facing string goes in
  `frontend/src/i18n/catalogs.ts` in both `enMessages` and `itMessages`.
- **Docs**: cite the ADR or issue in the docstring or comment of what you
  add; amend `CONTEXT.md` terms and rules; add the change to `CHANGELOG.md`
  under Unreleased. ADRs are numbered in order; two share `0024`.

Module-level docstrings and comments explain the *why* with the ADR number;
match that register.

## A write another Account sees must signal (ADR-0040, issue #159)

Open apps learn of other Accounts' writes through one stream
(`GET /changes`) that only says "changed". Nothing reaches it unless the
handler says so:

- A handler whose write makes or cuts a Contact link, or creates, changes
  or removes another Account's Draft Transaction, or turns a side Approved,
  takes `signal: ChangeSignal = Depends()` (`backend/app/change_signal.py`)
  and, **after the service has committed**, calls
  `signal.counterpart(contact_link_service.counterpart(session, wallet))`
  (None, a Wallet with no link, is a no-op) or `signal.accounts(ids)`. The
  caller is never signalled.
- A write that removes what says who the other side is (cut, Wallet or
  Account deletion, Restore) reads the counterpart *before* the write and
  signals after the commit. A handler that cannot depend on `ChangeSignal`
  (`app/auth.py`, which it imports) takes `deps.get_change_notifier`.
- Own-data writes (the caller's Wallets, invitations, Transactions, own
  Drafts) signal nobody.
- `backend/tests/test_change_signal.py` fails on any write route it does
  not know: add the route to `SIGNALLING` or to `OWN_DATA_ONLY` there. A
  `SIGNALLING` route needs a case asserting exactly which Accounts are
  told, in that file or the ticket's own: ask for the `recorded` fixture
  (`conftest.py`: `client, notifier = recorded`), register with
  `account_helpers.register_person` (it has `.id`), call
  `notifier.take()` after the setup, then assert
  `notifier.take() == [{other.id}]` — and `== []` for the refused write.
  An existing route that starts reaching other Accounts moves to
  `SIGNALLING`.
- The frontend needs nothing per write: `frontend/src/api/changeStream.ts`
  bumps the cache clock, and a screen that lists the data version in its
  fetch effect re-reads. `openChangeStream` is a barrel export: a test that
  renders `AppShell` or `App` signed in lists it in its `vi.mock('./api')`
  (`openChangeStream: vi.fn(() => () => {})`).

## What a push starts

The table is in `docs/deploy-oracle.md` (Environments & pipeline); read it
before pushing. What it means for the work:

- **A branch with no pull request gets no CI.** Run its suites locally
  before handing it over, or open a pull request to have them run.
- **A push to `dev` deploys to `dev.budjetame.de`** once CI passes, about
  8 minutes later; a red CI means nothing was deployed. Watch it with
  `gh run watch`.
- **A push to `dev` touching only root `*.md` or `docs/` runs nothing**,
  CI included: docs can be pushed alone without a redeploy.
- **A change to `.github/workflows/` is tested by pushing it**: it is not
  in the ignore list, so the push to `dev` runs the new pipeline end to
  end. Report the run's result with the change.

## Backend tests

- The seam is HTTP: tests call the app through `httpx`; `app.services` is
  never imported from a test.
- One Postgres per session, never cleaned between files: every name a test
  creates (Wallet, Category, definition) must be unique across the whole
  suite, or a 409 appears only in the full run. Prefix fixture names with the
  test's topic.
- A rule that crosses Accounts is tested with two or three signed in:
  `backend/tests/account_helpers.py` registers them (pass the file's own
  email `prefix`) and links their Contact Wallets. Don't redefine
  `_register` per file.
- The ledger list is paginated (default page size in
  `backend/app/transactions.py`); read a Transaction back through a filter
  (`?wallet_id=`) rather than scanning the first page.
- Per-file suites take 25–45 s, the whole suite about 4 min; run files while
  iterating and the whole suite once at the end, in the background.

## Frontend tests

- `vi.mock('./api', …)` replaces the barrel with a literal object: every
  export the rendered tree touches must be listed, including what a
  provider or modal below the screen calls (the undo provider calls every
  kind's undo). A missing key fails only when reached.
- Vitest globals are off: import `describe`/`it`/`vi` from `vitest`. Render
  through `src/test/renderWithIntl.tsx`; pass `{ locale: 'it' }` to assert
  Italian.
- Screens read the token with `localStorage.getItem(TOKEN_KEY) ?? ''`, so
  mocks are called with `''`; the Settings restore flow returns early without
  a token, so set one when driving it.
- The Recurring tab remembers its side at module level
  (`frontend/src/recurringSide.ts`); a suite that opened the Incomes side
  leaves it there for later cases in the same file — call
  `setRecurringSide('costs')` in `beforeEach`.
- Collapsible sections (Frozen lists) keep their expanded state across list
  updates; check `aria-expanded` before clicking a header a second time.
- Anything with a toast or app-wide state lives in a provider rendered by the
  app shell (`frontend/src/App.tsx`); to observe it from a screen test, wrap
  the screen in that provider.
