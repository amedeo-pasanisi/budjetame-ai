import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { IntlProvider, useIntl } from 'react-intl'

import { fetchAccountLanguage, fetchAssistantSettings, openChangeStream, setLocale, TOKEN_KEY, deleteAccount, fetchCurrentAccount, googleSignIn, login, register, requestPasswordReset, resetPassword, type Account, updateAccountLanguage } from './api'
import { enMessages, itMessages } from './i18n/catalogs'
import { AssistantModal } from './AssistantModal'
import { CategoriesScreen } from './CategoriesScreen'
import { DashboardScreen } from './DashboardScreen'
import { useImportDraft, type ImportDraftController } from './importDraft'
import { invitationTokenFromLocation } from './invitationLink'
import { JoinScreen } from './JoinScreen'
import { LoginForm } from './LoginForm'
import { RecurringScreen } from './RecurringScreen'
import { ResetPassword } from './ResetPassword'
import { Screen } from './Screen'
import { SettingsModal } from './SettingsModal'
import { useTabSwipe } from './tabSwipe'
import { TransactionsScreen } from './TransactionsScreen'
import { useUndo } from './undoContext'
import { UndoProvider } from './UndoProvider'
import { WalletsScreen } from './WalletsScreen'

type AuthState =
  | { kind: 'checking' }
  | { kind: 'signedOut' }
  | { kind: 'signedIn'; account: Account }

type Tab = 'dashboard' | 'wallets' | 'transactions' | 'categories' | 'recurring'

/** The ledger jump (issue #90): a Wallet, Category, or Recurring
 * definition row on its own tab asks the Transactions tab to open with the
 * ledger pre-filtered to that entity (the Recurring kinds are the cards'
 * main tap, ADR-0026). The request lives in the shell — the Transactions
 * panel mounts lazily on its first visit (ADR-0022), so the request must
 * survive until the screen exists to consume it, exactly like the Import
 * Draft. Recurring Costs and Recurring Incomes are separate kinds: they
 * live in different tables and filter through different query parameters.
 *
 * The dashboard pie's rows jump too (issue #137), and theirs is the one
 * jump that carries dates: the month the pie is showing, as the ledger's
 * inclusive Rome-day range. A Category row sends that range on the
 * `category` kind — the Categories screen sends none, all time — and the
 * Uncategorized row is its own kind, with the Transaction type of the side
 * that was showing: no Category is there to imply it. The range is one
 * value, both days or neither: a jump never carries half a range. */
export type LedgerDateRange = { fromDate: string; toDate: string }
export type LedgerFilterRequest =
  | { kind: 'wallet'; id: number }
  | { kind: 'category'; id: number; range?: LedgerDateRange }
  | { kind: 'uncategorized'; type: 'expense' | 'income'; range: LedgerDateRange }
  | { kind: 'recurring-cost'; id: number }
  | { kind: 'recurring-income'; id: number }

/** The tabs in bottom-nav order — the swipe walks this list (issue #51). */
const TAB_ORDER: readonly Tab[] = [
  'dashboard',
  'wallets',
  'transactions',
  'categories',
  'recurring',
]

function App() {
  const [auth, setAuth] = useState<AuthState>(() =>
    localStorage.getItem(TOKEN_KEY) !== null ? { kind: 'checking' } : { kind: 'signedOut' },
  )
  const [authCheckVersion, setAuthCheckVersion] = useState(0)
  // The reset link's token, when the app was opened from /reset-password?token=...
  const [resetToken, setResetToken] = useState<string | null>(
    () => new URLSearchParams(window.location.search).get('token'),
  )
  // An invitation's token, when the app was opened from its link
  // (/join?invite=..., issue #155). It lives here, above the auth switch,
  // so it survives sign in or register: a signed-out visitor passes through
  // the auth screen and lands on the join step.
  const [inviteToken, setInviteToken] = useState<string | null>(invitationTokenFromLocation)
  // A Contact link was just made through the join step: the shell opens on
  // the Wallets tab, where the linked Contact Wallet shows.
  const [justLinked, setJustLinked] = useState(false)
  // The Account's display Locale (issue #114): loaded from the API at sign-in
  // and updated when the user changes it in Settings. The module-level
  // setLocale() is kept in sync so every format helper sees the right locale.
  // This state lives here (not in AppShell) so the IntlProvider wrapping the
  // entire app tree re-renders when the locale changes (issue #117).
  // Until an Account says otherwise — on the auth and reset screens — the
  // browser's language decides, by the same rule as the auto-detect below:
  // an Italian browser reads Italian. Signed in, the Account's stored
  // language is authoritative (syncLocale).
  const [locale, setLanguageState] = useState<'en' | 'it'>(() =>
    navigator.language.startsWith('it') ? 'it' : 'en',
  )
  const autoDetectDone = useRef(false)

  // The document says which language it is in (WCAG 3.1.1): index.html
  // ships lang="en", so without this a screen reader reads the Italian UI
  // with English pronunciation. The module-level locale of the format
  // helpers follows the same value, the signed-out initial one included.
  useEffect(() => {
    document.documentElement.lang = locale
    setLocale(locale)
  }, [locale])

  /** Sync locale from account and auto-detect once on first load (issue #114). */
  const syncLocale = useCallback(
    (token: string, accountLang: string) => {
      if (!autoDetectDone.current && accountLang === 'en') {
        autoDetectDone.current = true
        const browserLang = navigator.language
        if (browserLang.startsWith('it')) {
          updateAccountLanguage(token, 'it').catch(() => {})
          setLocale('it')
          setLanguageState('it')
          return
        }
      }
      const lang = accountLang === 'it' ? 'it' : 'en'
      setLocale(lang)
      setLanguageState(lang)
    },
    [],
  )

  // Fetch locale when the auth state changes (first load, login, etc.)
  useEffect(() => {
    if (auth.kind !== 'signedIn') return
    const token = localStorage.getItem(TOKEN_KEY)
    if (token === null) return
    fetchAccountLanguage(token)
      .then((lang) => syncLocale(token, lang))
      .catch(() => {})
  }, [auth, syncLocale])

  /** User changed the locale in Settings: save to the API and update UI. */
  const handleChangeLanguage = async (language: 'en' | 'it') => {
    const token = localStorage.getItem(TOKEN_KEY)
    if (token === null) return
    try {
      await updateAccountLanguage(token, language)
    } catch { /* surface through the picker — keep the optimistic value */ }
    setLocale(language)
    setLanguageState(language)
  }

  useEffect(() => {
    const token = localStorage.getItem(TOKEN_KEY)
    if (token === null) {
      setAuth({ kind: 'signedOut' })
      return
    }
    let cancelled = false
    setAuth({ kind: 'checking' })
    fetchCurrentAccount(token)
      .then((account) => {
        if (!cancelled) {
          setAuth({ kind: 'signedIn', account })
        }
      })
      .catch(() => {
        if (cancelled) return
        localStorage.removeItem(TOKEN_KEY)
        setAuth({ kind: 'signedOut' })
      })
    return () => {
      cancelled = true
    }
  }, [authCheckVersion])

  const handleLogin = async (email: string, password: string): Promise<void> => {
    await signInWith(login(email, password))
  }

  const handleSignUp = async (email: string, password: string): Promise<void> => {
    await signInWith(register(email, password))
  }

  // A rejected Google token (clock skew, wrong origin) leaves the user on
  // the auth screen with the password form as the fallback — and, like the
  // other two doors, lets the rejection through: the auth screen says it
  // (it was swallowed here, and the screen stayed silent).
  const handleGoogleSignIn = async (idToken: string): Promise<void> => {
    await signInWith(googleSignIn(idToken))
  }

  const handleForgotPassword = async (email: string): Promise<void> => {
    await requestPasswordReset(email)
  }

  const handleResetPassword = async (token: string, newPassword: string): Promise<void> => {
    await resetPassword(token, newPassword)
  }

  const clearResetToken = () => {
    setResetToken(null)
    window.history.replaceState(null, '', window.location.pathname)
  }

  /** Leave the join step (issue #155): the invitation is spent or declined,
   * so the link goes from the address bar — a reload opens the app, not the
   * join step again — and, after linking, the shell opens on the Wallets
   * tab. */
  const leaveJoinStep = (linked: boolean) => {
    setJustLinked(linked)
    setInviteToken(null)
    window.history.replaceState(null, '', '/')
  }

  /** Store the bearer token and re-check /auth/me, which flips the screen
   * to the app shell. Shared by every sign-in door (issue #81). */
  const signInWith = async (tokenPromise: Promise<string>): Promise<void> => {
    const token = await tokenPromise
    localStorage.setItem(TOKEN_KEY, token)
    setAuthCheckVersion((count) => count + 1)
  }

  const handleSignOut = () => {
    localStorage.removeItem(TOKEN_KEY)
    setAuth({ kind: 'signedOut' })
  }

  const handleDeleteAccount = async (): Promise<void> => {
    await deleteAccount(localStorage.getItem(TOKEN_KEY) ?? '')
    // The Account is gone; the shell's onDeleted (= handleSignOut) clears the
    // dead token and returns to the auth screen (issue #84).
  }

  // Pick the right message catalog for the current locale: 'it' → Italian,
  // everything else → English (the fallback).
  const messages = locale === 'it' ? itMessages : enMessages

  const content = (() => {
    if (auth.kind === 'checking') {
      return <CheckingScreen />
    }
    if (auth.kind === 'signedOut') {
      if (resetToken !== null) {
        return <ResetPassword token={resetToken} onReset={handleResetPassword} onDone={clearResetToken} />
      }
      return (
        <LoginForm
          onLogin={handleLogin}
          onSignUp={handleSignUp}
          onGoogleSignIn={handleGoogleSignIn}
          onForgotPassword={handleForgotPassword}
          notice={inviteToken !== null ? 'auth.inviteNotice' : undefined}
        />
      )
    }
    if (inviteToken !== null) {
      return (
        <JoinScreen
          invitationToken={inviteToken}
          onJoined={() => leaveJoinStep(true)}
          onCancel={() => leaveJoinStep(false)}
        />
      )
    }
    return (
      <AppShell
        initialTab={justLinked ? 'wallets' : 'dashboard'}
        email={auth.account.email}
        onSignOut={handleSignOut}
        onDeleteAccount={handleDeleteAccount}
        locale={locale}
        onChangeLanguage={handleChangeLanguage}
      />
    )
  })()

  return (
    <IntlProvider messages={messages} locale={locale === 'it' ? 'it' : 'en'} defaultLocale="en">
      {content}
    </IntlProvider>
  )
}

function CheckingScreen() {
  const { formatMessage } = useIntl()
  return (
    <Screen>
      <p className="text-sm text-slate-500">{formatMessage({ id: 'app.checking' })}</p>
    </Screen>
  )
}

type AppShellProps = {
  email: string
  onSignOut: () => void
  onDeleteAccount: () => Promise<void>
  locale: string
  onChangeLanguage: (language: 'en' | 'it') => void
  /** The tab the shell opens on: the dashboard, or the Wallets tab right
   * after a Contact link was made through an invitation (issue #155).
   * Read once, at mount. */
  initialTab?: Tab
}

/** The signed-in app: the undo stack provider (ADR-0031, app-wide since
 * ADR-0034 — one stack of deleted Transactions, Wallets and Recurring
 * definitions, its toasts visible on every tab) around the shell body
 * that renders the tabs. */
export function AppShell(props: AppShellProps) {
  return (
    <UndoProvider>
      <AppShellBody {...props} />
    </UndoProvider>
  )
}

function AppShellBody({
  email,
  onSignOut,
  onDeleteAccount,
  locale,
  onChangeLanguage,
  initialTab = 'dashboard',
}: AppShellProps) {
  const { formatMessage } = useIntl()
  const [tab, setTab] = useState<Tab>(initialTab)
  // A successful Restore (ADR-0030) replaced the whole state: every pending
  // undo is stale and must go, or an Undo could re-insert a row into a
  // state that no longer exists (ADR-0034).
  const { clear: clearUndoStack } = useUndo()
  // Tab keep-alive (ADR-0022): a tab mounts on its first visit and stays
  // mounted afterwards, hidden with the `hidden` attribute — switching back
  // renders instantly from the data already loaded. Writes anywhere bump
  // the data version (transport.ts), so every mounted tab re-fetches in the
  // background; nothing is stale when the user returns.
  const [visited, setVisited] = useState<Partial<Record<Tab, boolean>>>({
    [initialTab]: true,
  })

  /** Switch tabs, lazily mounting the target and hiding the previous ones. */
  const activate = (next: Tab) => {
    // A hidden panel keeps its DOM — focus included: blur the active element
    // so the focus ring and the soft keyboard don't linger on the tab that
    // was left behind. Only when the focus is inside the panel being
    // hidden: a keyboard user who activated a bottom-nav button must find
    // the focus still on it (WCAG 2.4.3), not thrown back to the top of
    // the page.
    const active = document.activeElement
    if (
      next !== tab &&
      active instanceof HTMLElement &&
      active.closest(`[data-tab="${tab}"]`) !== null
    ) {
      active.blur()
    }
    setTab(next)
    setVisited((current) => (current[next] ? current : { ...current, [next]: true }))
  }

  const [settingsOpen, setSettingsOpen] = useState(false)

  // The live signal (issue #159): one stream for as long as the shell is
  // mounted — signed in — closed on sign out. Each event bumps the data
  // version, so what another Account did (a Contact link made or cut)
  // shows up in every mounted tab like a write made here.
  useEffect(() => openChangeStream(localStorage.getItem(TOKEN_KEY) ?? ''), [])

  // The Assistant (ADR-0035, issue #132): one button on every tab, shown
  // only while the Assistant Settings status reports configured — an
  // Account without Assistant Settings has no Assistant. The status is
  // checked at mount and again whenever the Settings modal closes (the
  // key is set or removed there), so the button goes right after a
  // removal; a 409 from a turn (removed elsewhere) hides it too.
  const [assistantConfigured, setAssistantConfigured] = useState(false)
  const [assistantOpen, setAssistantOpen] = useState(false)
  const [assistantStatusTick, setAssistantStatusTick] = useState(0)
  useEffect(() => {
    let cancelled = false
    fetchAssistantSettings(localStorage.getItem(TOKEN_KEY) ?? '')
      .then((status) => {
        if (!cancelled) setAssistantConfigured(status.configured)
      })
      .catch(() => {
        if (!cancelled) setAssistantConfigured(false)
      })
    return () => {
      cancelled = true
    }
  }, [assistantStatusTick])

  const closeSettings = () => {
    setSettingsOpen(false)
    setAssistantStatusTick((count) => count + 1)
  }

  const handleAssistantGone = useCallback(() => {
    setAssistantOpen(false)
    setAssistantConfigured(false)
  }, [])

  const closeAssistant = useCallback(() => setAssistantOpen(false), [])

  // The Import Draft lives here, not in the Transactions screen, so it
  // survives tab switches (issue #43) — under keep-alive the screen never
  // unmounts, and the shell-owned draft is what it was from the start.
  const importState = useImportDraft()

  // The pending ledger jump (issue #90): a Wallet, Category, or Recurring
  // definition row requested the Transactions ledger pre-filtered to it,
  // and the request waits here until the Transactions screen consumes it.
  // Shell state, not screen state: the request can arrive before the
  // Transactions panel exists (it mounts lazily on first visit, ADR-0022),
  // and it must not be lost while the screen is showing the Import Draft.
  // A newer request replaces an unconsumed one.
  const [pendingLedgerRequest, setPendingLedgerRequest] =
    useState<LedgerFilterRequest | null>(null)

  // The locale state is now lifted to App (issue #117), so the IntlProvider
  // wrapping the whole tree re-renders when the locale changes.

  /** Send a ledger jump: hold the request pending and switch to the
   * Transactions tab — the screen applies it on first mount (initial
   * state) or, when already mounted, through the filter-change reload.
   * Passed to the Wallets, Categories, and Recurring screens; their rows
   * fire it (issues #93/#94; the Recurring cards since ADR-0026). */
  const requestLedgerFilter = (request: LedgerFilterRequest) => {
    setPendingLedgerRequest(request)
    activate('transactions')
  }

  /** The consume side of the jump: the Transactions screen calls this once
   * it has applied the pending request. Cleared, the request cannot reach
   * a later render as stale state. */
  const consumeLedgerRequest = useCallback(() => {
    setPendingLedgerRequest(null)
  }, [])

  // Swipe between tabs (issue #51): one step per gesture, clamped at the
  // ends. The gesture evaluator only ever asks for a direction, never a
  // target tab, so tab state stays a plain value in the shell.
  const handleTabSwipe = (direction: 1 | -1) => {
    const next = TAB_ORDER.indexOf(tab) + direction
    if (next >= 0 && next < TAB_ORDER.length) {
      activate(TAB_ORDER[next])
    }
  }
  const swipeHandlers = useTabSwipe(handleTabSwipe)

  return (
    <div className="min-h-svh bg-slate-50 px-4 pt-6 pb-24">
      <header className="mx-auto flex max-w-sm items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">{formatMessage({ id: 'app.brand' })}</h1>
          <p className="mt-0.5 text-xs text-slate-500">{email}</p>
        </div>
        <div className="flex items-center gap-2">
          {assistantConfigured && (
            <button
              type="button"
              onClick={() => setAssistantOpen(true)}
              aria-label={formatMessage({ id: 'app.assistantLabel' })}
              className="rounded-lg border border-indigo-300 bg-indigo-50 px-3 py-1.5 text-sm font-medium text-indigo-700"
            >
              ✦
            </button>
          )}
          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            aria-label={formatMessage({ id: 'app.settingsLabel' })}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-600"
          >
            ⚙
          </button>
          <button
            type="button"
            onClick={onSignOut}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-600"
          >
            {formatMessage({ id: 'app.signOut' })}
          </button>
        </div>
      </header>

      {settingsOpen && (
        <SettingsModal
          email={email}
          language={locale}
          onChangeLanguage={onChangeLanguage}
          onDeleteAccount={onDeleteAccount}
          onDeleted={onSignOut}
          onClose={closeSettings}
          onRestored={clearUndoStack}
        />
      )}

      {assistantOpen && (
        <AssistantModal locale={locale} onClose={closeAssistant} onNoSettings={handleAssistantGone} />
      )}

      <main className="mx-auto mt-6 max-w-sm" {...swipeHandlers}>
        {TAB_ORDER.filter((candidate) => visited[candidate]).map((candidate) => (
          <div key={candidate} data-tab={candidate} hidden={candidate !== tab}>
            {tabContent(
              candidate,
              importState,
              pendingLedgerRequest,
              consumeLedgerRequest,
              requestLedgerFilter,
            )}
          </div>
        ))}
      </main>

      {/* Five tabs (issue #56 added Recurring): one bottom row on a phone,
       * full-width, five equal columns. */}
      <nav
        aria-label={formatMessage({ id: 'app.navLabel' })}
        className="fixed inset-x-0 bottom-0 border-t border-slate-200 bg-white"
      >
        <div className="mx-auto grid max-w-sm grid-cols-5 gap-0.5 px-2 py-1.5">
          <TabButton active={tab === 'dashboard'} onClick={() => activate('dashboard')}>
            {formatMessage({ id: 'app.tab.dashboard' })}
          </TabButton>
          <TabButton active={tab === 'wallets'} onClick={() => activate('wallets')}>
            {formatMessage({ id: 'app.tab.wallets' })}
          </TabButton>
          <TabButton
            active={tab === 'transactions'}
            onClick={() => activate('transactions')}
          >
            {formatMessage({ id: 'app.tab.transactions' })}
          </TabButton>
          <TabButton active={tab === 'categories'} onClick={() => activate('categories')}>
            {formatMessage({ id: 'app.tab.categories' })}
          </TabButton>
          <TabButton active={tab === 'recurring'} onClick={() => activate('recurring')}>
            {formatMessage({ id: 'app.tab.recurring' })}
          </TabButton>
        </div>
      </nav>
    </div>
  )
}

function TabButton({
  active,
  onClick,
  children,
}: {
  active: boolean
  onClick: () => void
  children: string
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      // Colour alone marks the active tab on screen; this says it to a
      // screen reader (WCAG 1.4.1, 4.1.2).
      aria-current={active ? 'page' : undefined}
      className={`truncate rounded-lg px-0.5 py-2 text-[11px] font-medium ${
        active ? 'bg-indigo-600 text-white' : 'text-slate-600'
      }`}
    >
      {children}
    </button>
  )
}

/** The screen each tab renders, inside its keep-alive panel (ADR-0022): the
 * panel mounts the screen on the tab's first visit and hides it — `hidden`
 * attribute, not unmount — while another tab is active. The ledger jump
 * (issue #90) rides the same channel: the pending request and its consume
 * callback go to the Transactions screen; the request setter goes to the
 * Wallets, Categories, and Recurring screens, whose rows fire it (the
 * Wallets rows since #93, the Categories rows since #94, the Recurring
 * cards since ADR-0026) and to the Dashboard, whose pie rows fire it with
 * the pie's month (issue #137). */
function tabContent(
  tab: Tab,
  importState: ImportDraftController,
  pendingLedgerRequest: LedgerFilterRequest | null,
  consumeLedgerRequest: () => void,
  requestLedgerFilter: (request: LedgerFilterRequest) => void,
): ReactNode {
  switch (tab) {
    case 'dashboard':
      return <DashboardScreen requestLedgerFilter={requestLedgerFilter} />
    case 'wallets':
      return <WalletsScreen requestLedgerFilter={requestLedgerFilter} />
    case 'transactions':
      return (
        <TransactionsScreen
          importState={importState}
          pendingLedgerRequest={pendingLedgerRequest}
          onConsumeLedgerRequest={consumeLedgerRequest}
        />
      )
    case 'categories':
      return <CategoriesScreen requestLedgerFilter={requestLedgerFilter} />
    case 'recurring':
      return <RecurringScreen requestLedgerFilter={requestLedgerFilter} />
  }
}

export default App
