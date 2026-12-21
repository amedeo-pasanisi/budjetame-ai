import { useCallback, useEffect, useRef, useState } from 'react'
import { useIntl } from 'react-intl'

import { FormError } from './FormError'
import {
  PAGE_LIMIT,
  approveDraftBundle,
  approveDraftChange,
  approveDraftTransaction,
  discardDraftBundle,
  discardDraftTransaction,
  exportTransactions,
  fetchCategories,
  fetchDraftTransactions,
  fetchRecurringCosts,
  fetchRecurringIncomes,
  fetchTransactions,
  fetchWallets,
  formatEuros,
  formatLedgerDate,
  TOKEN_KEY,
  ApiError,
  type Category,
  type DraftTransaction,
  type RecurringCost,
  type RecurringIncome,
  type SharedExpenseResult,
  type Transaction,
  type TransactionFilters,
  type TransactionType,
  type Wallet,
} from './api'
import { useDataVersion, getDataVersion } from './api/dataVersion'
import type { LedgerFilterRequest } from './App'
import { CategoryModal } from './CategoryModal'
import type { DraftBundleChoices } from './DraftBundleCard'
import { DraftBundleModal } from './DraftBundleModal'
import { DraftTransactionsBlock } from './DraftTransactionsBlock'
import {
  draftIsChange,
  draftIsMirror,
  draftOwnTransferLeg,
  draftSharedExpenseKey,
} from './draftTransactions'
import { ImportScreen } from './ImportScreen'
import type { ImportDraftController } from './importDraft'
import { RecurringDefinitionModal } from './RecurringDefinitionModal'
import { ruleErrorMessage } from './ruleErrors'
import { TransactionModal } from './TransactionModal'
import type { TransactionFormType, WalletTarget } from './transactionFields'
import { useUndo } from './undoContext'
import { WalletModal } from './WalletModal'
import { signedAmount, locationSuffix, transactionTitle } from './transactions'
import { recentShareContacts } from './sharedExpenses'

const ALL_CATEGORIES = -1
/** The Category filter's second sentinel (issue #136): Uncategorized — the
 * Expenses and Incomes with no Category (CONTEXT.md). It lives in the same
 * select as the Categories, so "one Category" and "no Category" can never
 * both be chosen. */
const UNCATEGORIZED = -2

/** The Type filter's options (issue #136), in the order the panel lists
 * them — all four Transaction types — and each one's catalog key. */
const LEDGER_TYPES: readonly TransactionType[] = [
  'expense',
  'income',
  'transfer',
  'opening_balance',
]
const LEDGER_TYPE_LABEL: Record<TransactionType, string> = {
  expense: 'transactions.filter.type.expense',
  income: 'transactions.filter.type.income',
  transfer: 'transactions.filter.type.transfer',
  opening_balance: 'transactions.filter.type.openingBalance',
}

/** A Transfer or an Opening Balance can never carry a Category (issue
 * #136): with one of them chosen the Category filter has nothing to offer. */
const takesNoCategory = (type: TransactionType | undefined): boolean =>
  type === 'transfer' || type === 'opening_balance'

/** The whole filter state a Ledger jump lands on (issues #90, #137): a jump
 * REPLACES every filter, so each field is either what the request names or
 * the filter's "all" value. One mapping serves both places a request is
 * applied — the initial-state seeds of a first mount and the effect of an
 * already-mounted screen — so the two can never disagree. Only the
 * dashboard pie's jumps carry dates and, for its Uncategorized row, a type
 * (issue #137); every other jump leaves them empty, which is also what
 * clears the dates a dashboard jump left behind. */
function ledgerJumpFilters(request: LedgerFilterRequest): {
  walletId: number | undefined
  categoryId: number
  type: TransactionType | undefined
  fromDate: string
  toDate: string
  recurring: { kind: 'cost' | 'income'; id: number } | undefined
} {
  const none = {
    walletId: undefined,
    categoryId: ALL_CATEGORIES,
    type: undefined,
    fromDate: '',
    toDate: '',
    recurring: undefined,
  }
  switch (request.kind) {
    case 'wallet':
      return { ...none, walletId: request.id }
    case 'category':
      // The Category already implies its type: the Type stays empty.
      return { ...none, categoryId: request.id, ...request.range }
    case 'uncategorized':
      return { ...none, categoryId: UNCATEGORIZED, type: request.type, ...request.range }
    case 'recurring-cost':
      return { ...none, recurring: { kind: 'cost', id: request.id } }
    case 'recurring-income':
      return { ...none, recurring: { kind: 'income', id: request.id } }
  }
}

/** The modal form's draft: create (no Transaction), edit (a Transaction),
 * or approve (a Draft Transaction opened pre-filled, ADR-0036 — after a
 * rejected one-tap Approve, carrying the rule message the endpoint
 * answered, or straight from Edit with none). Null means the modal is
 * closed (US8–US10). */
type FormDraft =
  | { kind: 'create' }
  | { kind: 'edit'; transaction: Transaction }
  | { kind: 'approve'; draft: DraftTransaction; message: string | null }

/** The merged ledger (issue #33): the History tab's filters live in a
 * collapsible bar (closed by default) over the paged all-transactions list.
 * Any filter change refetches the first page with it applied; the bar, its
 * values, and the search persist across tab switches (the tab keeps-alive,
 * ADR-0022). The Import Draft (issue #43) is NOT screen state: it arrives
 * from the app shell, so it survives even a real unmount. The ledger jump
 * (issue #90) is shell state too — the pending Wallet/Category/Recurring
 * filter request arrives with the panel's props and is consumed here
 * exactly once. */
export function TransactionsScreen({
  importState,
  pendingLedgerRequest,
  onConsumeLedgerRequest,
}: {
  importState: ImportDraftController
  /** The pending ledger jump (issue #90): a Wallet, Category, or Recurring
   * definition row asked the shell to open this ledger pre-filtered to
   * that entity. Null while no jump is pending. */
  pendingLedgerRequest: LedgerFilterRequest | null
  /** The consume side of the jump: call once the pending request has been
   * applied, so the shell clears it and no later render can reapply it. */
  onConsumeLedgerRequest: () => void
}) {
  const intl = useIntl()
  const { formatMessage } = intl
  const token = localStorage.getItem(TOKEN_KEY) ?? ''
  const [wallets, setWallets] = useState<Wallet[] | null>(null)
  const [categories, setCategories] = useState<Category[] | null>(null)
  // The link picker's costs (issue #57): an auxiliary fetch, so a recurring-
  // costs failure never takes down the ledger — the picker just shows no
  // costs until the next reload.
  const [recurringCosts, setRecurringCosts] = useState<RecurringCost[]>([])
  // The link picker's incomes (issue #61), the mirror of the costs fetch:
  // auxiliary and silent, same reasoning.
  const [recurringIncomes, setRecurringIncomes] = useState<RecurringIncome[]>([])
  // The pinned Drafts (ADR-0036): an auxiliary fetch like the recurring
  // lists — a Drafts failure never takes down the ledger, the block just
  // stays hidden until the next reload. Empty hides the block.
  const [drafts, setDrafts] = useState<DraftTransaction[]>([])
  const [draftError, setDraftError] = useState<string | null>(null)
  // A Shared Expense bundle whose one-tap Approve was refused (issue #161),
  // open in the Shared Expense form.
  const [bundleForm, setBundleForm] = useState<{
    key: string
    drafts: DraftTransaction[]
    choices: DraftBundleChoices
    message: string | null
  } | null>(null)
  const [transactions, setTransactions] = useState<Transaction[] | null>(null)
  // The accumulated list pages one at a time: the sentinel at the bottom of
  // the list (IntersectionObserver) fetches the next page while scrolling.
  // Null while the first page is still loading.
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [loadingMore, setLoadingMore] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [form, setForm] = useState<FormDraft | null>(null)
  // Inline entity creation (ADR-0013): the inner Category create modal,
  // stacked on top of the transaction form's modal, and the new Category it
  // created — reported back to the open form so its field selects it. The
  // locked type is the form's current type at open time — Expense for an
  // Expense, Income for an Income — so the created Category is always valid
  // for the transaction being recorded. The Transfer form has no Category
  // field, so it never opens this.
  const [categoryModalOpen, setCategoryModalOpen] = useState(false)
  const [categoryModalType, setCategoryModalType] = useState<'expense' | 'income'>(
    'expense',
  )
  const [categoryToSelect, setCategoryToSelect] = useState<number | null>(null)
  // The inner Wallet create modal (ADR-0013), stacked on top of the
  // transaction form's modal, and the new Wallet it created — reported back
  // to the open form with the exact field whose sentinel was picked, so
  // that field selects it. The target doubles as the open flag (null =
  // closed) and, together with the form's current type, drives the
  // eligibility lock (ADR-0017): an Expense's 'wallet' field allows all
  // four types — the modal can create a Contact Wallet to record
  // consumption it paid for — while an Income's 'wallet' field stays
  // Checking/Credit Card/Cash, and a Transfer's From/To
  // ('source'/'destination') allow all four types, since Transfers are
  // where Contact Wallets belong.
  const [walletModalTarget, setWalletModalTarget] = useState<{
    target: WalletTarget
    type: TransactionFormType
  } | null>(null)
  const [walletToSelect, setWalletToSelect] = useState<{
    id: number
    target: WalletTarget
  } | null>(null)
  // Inline entity creation (ADR-0013): the inner Recurring Cost create
  // modal, stacked on top of the transaction form's modal (depth 2 of the
  // chain: transaction → recurring cost), and the new definition it created
  // — reported back to the open form so its Recurring Cost field selects
  // it, which per the linking contract immediately pays the new cost's
  // oldest Unpaid Occurrence (due today for a fresh definition with no
  // start date).
  const [recurringCostModalOpen, setRecurringCostModalOpen] = useState(false)
  const [recurringCostToSelect, setRecurringCostToSelect] = useState<number | null>(null)
  // The Recurring Income create modal, the mirror of the cost one (issue
  // #61): same contract, reported back to the Recurring Income field.
  const [recurringIncomeModalOpen, setRecurringIncomeModalOpen] = useState(false)
  const [recurringIncomeToSelect, setRecurringIncomeToSelect] = useState<number | null>(null)
  const [savedWarning, setSavedWarning] = useState<string | null>(null)
  const [exportError, setExportError] = useState<string | null>(null)
  // The undo stack (ADR-0031) lives in the app shell since ADR-0034 — one
  // stack for every deletable kind, visible on every tab. The screen only
  // reports a delete and reloads when an Undo brings a Transaction back.
  const { pushDeleted, restored } = useUndo()
  // True only when the unfiltered, unsearched ledger is empty (issue #54):
  // then the whole toolbar row hides (issue #92) — there is nothing to
  // search or filter.
  const [ledgerEmpty, setLedgerEmpty] = useState(false)

  // Filters bar (issue #33): closed by default; every change refetches the
  // first page. Empty wallet/date/category values mean "all" (the tab keeps
  // its role as the full ledger). The wallet, category, and recurring seeds
  // read the pending ledger jump (issue #90): the panel can mount because a
  // Wallet, Category, or Recurring definition row fired the jump, and the
  // very first fetch must already carry that filter — initial state applies
  // it, never an apply-then-refetch. The jump's other resets (dates, the
  // other filters, search, the bar itself) are the fresh-mount defaults
  // anyway.
  const [filtersOpen, setFiltersOpen] = useState(false)
  // The chip strip's scroll state (filtered line, issue #92): the chips
  // never wrap — when they overflow, the strip scrolls sideways with the
  // scrollbar hidden and a fade on each edge that has hidden chips under
  // it. The fades re-measure after every render (a chip appears, a name
  // finishes loading, the window resizes) and on the strip's own scroll.
  const stripRef = useRef<HTMLDivElement | null>(null)
  const [stripFades, setStripFades] = useState({ left: false, right: false })
  const refreshStripFades = useCallback(() => {
    const strip = stripRef.current
    if (strip === null) return
    const next = {
      left: strip.scrollLeft > 0,
      right: strip.scrollLeft + strip.clientWidth < strip.scrollWidth - 1,
    }
    setStripFades((current) =>
      current.left === next.left && current.right === next.right ? current : next,
    )
  }, [])
  useEffect(() => {
    refreshStripFades()
    window.addEventListener('resize', refreshStripFades)
    return () => window.removeEventListener('resize', refreshStripFades)
  })
  // The filter seeds: a Ledger jump pending at first mount is applied as
  // initial state, so the very first fetch is already filtered (issue #90)
  // — dates and Type included, for a jump from the dashboard pie (issue
  // #137).
  const seed = () =>
    pendingLedgerRequest !== null ? ledgerJumpFilters(pendingLedgerRequest) : null
  const [filterWalletId, setFilterWalletId] = useState<number | undefined>(
    () => seed()?.walletId,
  )
  const [filterFromDate, setFilterFromDate] = useState(() => seed()?.fromDate ?? '')
  const [filterToDate, setFilterToDate] = useState(() => seed()?.toDate ?? '')
  const [filterCategoryId, setFilterCategoryId] = useState<number>(
    () => seed()?.categoryId ?? ALL_CATEGORIES,
  )
  // The Transaction type filter (issue #136): undefined = every type, the
  // ledger as it always was. Only the pie's Uncategorized row jumps with a
  // type (issue #137); every other jump resets it along with the other
  // filters. Type and Category never contradict each other (CONTEXT.md,
  // Rules): each select greys out the options the other one rules out.
  const [filterType, setFilterType] = useState<TransactionType | undefined>(
    () => seed()?.type,
  )
  // The Recurring definition filter (issue #86): one select listing every
  // created Recurring Cost and Recurring Income (grouped — names may
  // collide across kinds); picking one narrows the ledger to the
  // Transactions linked to exactly that definition. The options come from
  // the link picker's auxiliary fetches, so the filter costs no extra
  // request. Undefined = all. Seeded by the ledger jump's recurring kinds
  // (ADR-0026): the definition row's tap must land on a ledger already
  // narrowed to its linked Transactions.
  const [filterRecurring, setFilterRecurring] = useState<
    { kind: 'cost' | 'income'; id: number } | undefined
  >(() => seed()?.recurring)

  // Search (issue #54, ADR-0009): the input updates instantly; the request
  // needle is trimmed and debounced ~300ms, then refetches the first page
  // like any filter. It lives in the screen, so it survives tab switches
  // (keep-alive, ADR-0022) and resets only on app load.
  const [search, setSearch] = useState('')
  const [searchNeedle, setSearchNeedle] = useState('')

  useEffect(() => {
    const timer = setTimeout(() => {
      setSearchNeedle(search.trim())
    }, 300)
    return () => clearTimeout(timer)
  }, [search])

  // The ledger jump (issue #90), while-mounted side: a Wallet, Category, or
  // Recurring definition row on another tab asked for this ledger
  // pre-filtered to that entity. The request REPLACES the whole filter
  // state — wallet, category, from/to dates, and the recurring filter all
  // reset to the request's one entity — clears the search (input and
  // debounced needle together, so no late debounce can resurrect it),
  // closes the Filters bar, and then rides the existing filter-change
  // reload: the first page refetches once with the new state. First mounts
  // need none of these updates (the seeds above already applied the
  // request); they still consume it, exactly once, here. Consuming in the
  // same tick the request arrives is what makes it safe: the shell's
  // pending is null on every later render, so a stale request can never
  // reapply. An open Import Draft changes nothing — the filter applies
  // underneath the Import screen, and the user exits the draft to find the
  // ledger already filtered (nothing waits on the draft's lifecycle).
  useEffect(() => {
    if (pendingLedgerRequest === null) {
      return
    }
    const next = ledgerJumpFilters(pendingLedgerRequest)
    setFilterWalletId(next.walletId)
    setFilterCategoryId(next.categoryId)
    // Every jump resets the Type along with the others (issue #136); only
    // the pie's Uncategorized row names one (issue #137).
    setFilterType(next.type)
    // The recurring state is an object: setting a fresh equal object would
    // re-render (and refetch) for nothing — the seed already applied it on
    // first mount. The updater returns the current object when the values
    // match, so React bails out exactly like the primitive setters.
    const recurringNext = next.recurring
    setFilterRecurring((current) =>
      current?.kind === recurringNext?.kind && current?.id === recurringNext?.id
        ? current
        : recurringNext,
    )
    // The dates are the request's — the pie's month (issue #137) — or
    // empty: a jump without dates clears the ones an earlier jump left.
    setFilterFromDate(next.fromDate)
    setFilterToDate(next.toDate)
    setSearch('')
    setSearchNeedle('')
    setFiltersOpen(false)
    onConsumeLedgerRequest()
  }, [pendingLedgerRequest, onConsumeLedgerRequest])

  const filters = useCallback((): TransactionFilters => {
    const result: TransactionFilters = {}
    if (filterWalletId !== undefined) result.walletId = filterWalletId
    if (filterType !== undefined) result.type = filterType
    if (filterCategoryId === UNCATEGORIZED) {
      result.uncategorized = true
    } else if (filterCategoryId !== ALL_CATEGORIES) {
      result.categoryId = filterCategoryId
    }
    if (filterFromDate !== '') result.fromDate = filterFromDate
    if (filterToDate !== '') result.toDate = filterToDate
    if (filterRecurring !== undefined) {
      if (filterRecurring.kind === 'cost') {
        result.recurringCostId = filterRecurring.id
      } else {
        result.recurringIncomeId = filterRecurring.id
      }
    }
    return result
  }, [
    filterWalletId,
    filterType,
    filterCategoryId,
    filterFromDate,
    filterToDate,
    filterRecurring,
  ])

  // The Filters bar and the search compose into one request (ADR-0009): the
  // client omits a blank q, so a cleared search refetches the filtered list.
  const requestFilters = useCallback((): TransactionFilters => {
    const result = filters()
    if (searchNeedle !== '') result.q = searchNeedle
    return result
  }, [filters, searchNeedle])

  // How many of the panel filters are set (issue #92's taxonomy, plus the
  // type since issue #136) — wallet, type, category (a Category or
  // Uncategorized), from-date, to-date, recurring. Drives the filtered
  // line's visibility and the footer's Clear all filters. The toggle itself
  // shows no count: the chips on the filtered line say what is applied, and
  // the search never counts (the box shows its own text and ✕).
  const panelFilterCount = Object.keys(filters()).length
  const panelFiltersActive = panelFilterCount > 0

  // Generation counter: any write (save/delete/import) or filter change
  // resets the list to the first page; a further page still in flight when
  // that happens must not append its pre-reset rows.
  const generation = useRef(0)
  const sentinelRef = useRef<HTMLDivElement | null>(null)
  // The cache clock (ADR-0022) and the version the last write's explicit
  // reload() covered: the effect below skips a reload when this screen's
  // own write already reloaded explicitly (save/delete/import-done), so
  // one write never fetches the ledger twice. Filter and search changes
  // always reload — the version did not change then.
  const dataVersion = useDataVersion()
  const lastWriteReloadVersion = useRef(-1)
  // The version the effect last saw, so a bump is told apart from a filter
  // change (which re-runs the effect through `reload`'s identity).
  const lastSeenVersion = useRef(-1)

  const reload = useCallback(() => {
    // The bump is synchronous inside the awaited write, so this records the
    // fresh version — the effect then knows this write is already covered.
    lastWriteReloadVersion.current = getDataVersion()
    generation.current += 1
    setLoadError(null)
    const active = requestFilters()
    // Frozen Wallets are included (issue #33): the Wallet filter lists them
    // and their rows stay viewable but read-only.
    Promise.all([
      fetchWallets(token, true),
      fetchCategories(token),
      fetchTransactions(token, active),
    ])
      .then(([walletData, categoryData, page]) => {
        setWallets(walletData)
        setCategories(categoryData)
        setTransactions(page.items)
        setNextCursor(page.next_cursor)
        // The unfiltered, unsearched fetch is the truth about the ledger:
        // only when it returns nothing is the ledger truly empty (and the
        // search bar hidden — nothing to search).
        if (Object.keys(active).length === 0) {
          setLedgerEmpty(page.items.length === 0)
        }
      })
      .catch(() => setLoadError(formatMessage({ id: 'transactions.error.load' })))
    // The picker's "which Occurrence will this link pay" depends on the
    // current links, so the costs refetch on every reload (any save or
    // delete changes them). Failure is silent: the ledger still loads.
    fetchRecurringCosts(token)
      .then((data) => setRecurringCosts(data))
      .catch(() => {})
    // The incomes refetch for the same reason (issue #61).
    fetchRecurringIncomes(token)
      .then((data) => setRecurringIncomes(data))
      .catch(() => {})
    // The Drafts refetch on every reload too (ADR-0036): the Assistant
    // writes them from any tab, and a write anywhere bumps the clock.
    fetchDraftTransactions(token)
      .then((data) => setDrafts(data))
      .catch(() => {})
  }, [token, requestFilters, formatMessage])

  // Any filter change — or a write anywhere (dataVersion bump, ADR-0022) —
  // refetches with it applied and resets to the first page. A bump that
  // this screen's own explicit reload() already covered is skipped.
  useEffect(() => {
    if (dataVersion !== lastSeenVersion.current) {
      lastSeenVersion.current = dataVersion
      if (lastWriteReloadVersion.current === dataVersion) {
        return
      }
    }
    reload()
  }, [reload, dataVersion])

  const loadMore = () => {
    if (nextCursor === null || loadingMore) {
      return
    }
    const gen = generation.current
    setLoadingMore(true)
    fetchTransactions(token, requestFilters(), PAGE_LIMIT, nextCursor)
      .then((page) => {
        if (gen !== generation.current) {
          return
        }
        setTransactions((current) => {
          if (current === null) {
            return page.items
          }
          // The backend's keyset cursor never returns overlapping pages; the
          // id-set is a defensive guard (StrictMode double-effects, stale
          // responses).
          const seen = new Set(current.map((transaction) => transaction.id))
          return [
            ...current,
            ...page.items.filter((transaction) => !seen.has(transaction.id)),
          ]
        })
        setNextCursor(page.next_cursor)
      })
      .catch(() => {
        if (gen === generation.current) {
          setLoadError(formatMessage({ id: 'transactions.error.loadMore' }))
        }
      })
      .finally(() => setLoadingMore(false))
  }

  // The observer callback must see the latest loadMore without re-observing
  // on every render; the effect re-runs only when the page boundary changes
  // (a re-observe fires the initial callback again, which auto-fills when the
  // sentinel is still visible). A failed loadMore never auto-retries: the
  // sentinel only re-fires on a real intersection change.
  const loadMoreRef = useRef(loadMore)
  loadMoreRef.current = loadMore

  useEffect(() => {
    const node = sentinelRef.current
    if (node === null || nextCursor === null) {
      return
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          loadMoreRef.current()
        }
      },
      // Fetch before the sentinel reaches the viewport edge.
      { rootMargin: '300px 0px' },
    )
    observer.observe(node)
    return () => observer.disconnect()
  }, [nextCursor])

  const selectedWallet = wallets?.find((w) => w.id === filterWalletId)

  const frozenWalletLabel = formatMessage({ id: 'transactions.frozenSuffix' })
  const walletName = (walletId: number | null): string =>
    walletId === null
      ? frozenWalletLabel
      : (wallets?.find((w) => w.id === walletId)?.name ?? frozenWalletLabel)

  const categoryName = (categoryId: number | null): string | null => {
    if (categoryId === null) return null
    return categories?.find((c) => c.id === categoryId)?.name ?? null
  }

  // The filtered line's chips (issue #92): one per active panel filter —
  // wallet, category, the date range (From and To merge into one chip when
  // both are set), the recurring definition — in that order, with names
  // read from the already-loaded lists. A set filter whose entity the lists
  // do not know (still loading, or vanished) shows no chip: the panel
  // select remains the way back to it.
  const activeSegments: Array<{
    key: string
    label: string
    clear: () => void
  }> = []
  if (filterWalletId !== undefined) {
    const name = wallets?.find((w) => w.id === filterWalletId)?.name
    if (name !== undefined) {
      activeSegments.push({
        key: 'wallet',
        label: name,
        clear: () => setFilterWalletId(undefined),
      })
    }
  }
  if (filterType !== undefined) {
    // The Type chip (issue #136) needs no lookup: its label is copy.
    activeSegments.push({
      key: 'type',
      label: formatMessage({ id: LEDGER_TYPE_LABEL[filterType] }),
      clear: () => setFilterType(undefined),
    })
  }
  // The chosen Category, when the filter names one the loaded list knows:
  // the chip reads its name and the Type select its type.
  const filterCategory = categories?.find((c) => c.id === filterCategoryId)
  if (filterCategoryId !== ALL_CATEGORIES) {
    // Uncategorized is the Category chip too (issue #136), under the word
    // the dashboard pie uses for the same rows.
    const name =
      filterCategoryId === UNCATEGORIZED
        ? formatMessage({ id: 'transactions.filter.uncategorized' })
        : filterCategory?.name
    if (name !== undefined) {
      activeSegments.push({
        key: 'category',
        label: name,
        clear: () => setFilterCategoryId(ALL_CATEGORIES),
      })
    }
  }
  if (filterFromDate !== '' || filterToDate !== '') {
    const label =
      filterFromDate !== '' && filterToDate !== ''
        ? `${filterFromDate} – ${filterToDate}`
        : filterFromDate !== ''
          ? `${formatMessage({ id: 'transactions.filter.from' })} ${filterFromDate}`
          : `${formatMessage({ id: 'transactions.filter.to' })} ${filterToDate}`
    activeSegments.push({
      key: 'dates',
      label,
      // One chip, one ✕, one date-range filter: clearing it resets both
      // sides.
      clear: () => {
        setFilterFromDate('')
        setFilterToDate('')
      },
    })
  }
  if (filterRecurring !== undefined) {
    const definitions =
      filterRecurring.kind === 'cost' ? recurringCosts : recurringIncomes
    const name = definitions.find((d) => d.id === filterRecurring.id)?.name
    if (name !== undefined) {
      activeSegments.push({
        key: 'recurring',
        label: name,
        clear: () => setFilterRecurring(undefined),
      })
    }
  }

  // The two filters never contradict each other (issue #136; CONTEXT.md,
  // Rules). A chosen Category leaves only its own type selectable —
  // Uncategorized leaves Expense and Income — and a chosen type leaves only
  // its own Categories selectable. What is ruled out stays listed but
  // disabled: the way out of a constrained choice is clearing the other
  // filter first. A chosen Category the list does not know (still loading,
  // or vanished) rules out every type until it is known or cleared, so no
  // contradiction can be picked in the meantime.
  const typeSelectable = (type: TransactionType): boolean => {
    if (filterCategoryId === ALL_CATEGORIES) return true
    if (filterCategoryId === UNCATEGORIZED) return !takesNoCategory(type)
    return filterCategory?.type === type
  }
  const categorySelectable = (category: Category): boolean =>
    filterType === undefined || category.type === filterType

  // Frozen-Wallet Transactions are viewable but not editable/deletable
  // (ADR-0002). A Transfer is frozen when either leg is frozen — a Wallet can
  // freeze after the Transfer exists, so the check must cover both legs.
  const onFrozenWallet = (transaction: Transaction): boolean => {
    if (transaction.type === 'transfer') {
      const source = wallets?.find((w) => w.id === transaction.source_wallet_id)
      const destination = wallets?.find(
        (w) => w.id === transaction.destination_wallet_id,
      )
      return (
        source === undefined ||
        source.frozen ||
        destination === undefined ||
        destination.frozen
      )
    }
    const wallet = wallets?.find((w) => w.id === transaction.wallet_id)
    return wallet === undefined || wallet.frozen
  }

  // The list-append shared by both inline-creation hosts — the transaction
  // form and the import row editor (ADR-0013/0014): a created entity joins
  // the list state so every dropdown offers it again without a reload.
  const addWalletToList = (wallet: Wallet) => {
    setWallets((current) => (current === null ? [wallet] : [...current, wallet]))
  }
  const addCategoryToList = (category: Category) => {
    setCategories((current) => (current === null ? [category] : [...current, category]))
  }

  // The inner Category modal's save (ADR-0013): add the Category to the
  // list state (so the dropdown offers it again without a reload), close
  // only the inner modal, and report the new id to the open form so the
  // originating field selects it — the transaction form's Category field.
  // The form's draft is untouched.
  const handleCategoryCreated = (category: Category) => {
    addCategoryToList(category)
    setCategoryToSelect(category.id)
    setCategoryModalOpen(false)
  }

  // The inner Wallet modal's save (ADR-0013): add the Wallet to the list
  // state (so the dropdown offers it again without a reload), close only
  // the inner modal, and report the new id to the open form so the
  // originating field selects it — the transaction form's exact field whose
  // sentinel was picked. The form's draft is untouched.
  const handleWalletCreated = (wallet: Wallet) => {
    addWalletToList(wallet)
    if (walletModalTarget !== null) {
      setWalletToSelect({ id: wallet.id, target: walletModalTarget.target })
    }
    setWalletModalTarget(null)
  }

  // The inner Recurring Cost modal's save (ADR-0013): add the definition to
  // the list state (so the dropdown offers it again without a reload), close
  // only that modal, and report the new id to the open transaction form so
  // its Recurring Cost field selects it — which per the linking contract
  // immediately links the transaction and pays the new cost's oldest Unpaid
  // Occurrence. The form's draft is untouched.
  const handleRecurringCostCreated = (cost: RecurringCost) => {
    setRecurringCosts((current) => [...current, cost])
    setRecurringCostToSelect(cost.id)
    setRecurringCostModalOpen(false)
  }

  // The inner Recurring Income modal's save, the mirror of the cost one
  // (issue #61): same contract, reported back to the Recurring Income field.
  const handleRecurringIncomeCreated = (income: RecurringIncome) => {
    setRecurringIncomes((current) => [...current, income])
    setRecurringIncomeToSelect(income.id)
    setRecurringIncomeModalOpen(false)
  }

  // Closing the transaction form also clears the pending auto-selects: a
  // stale id must not be re-applied when the form opens again later — the
  // transaction form's fields and the stacked recurring modals' fields.
  const closeForm = () => {
    setForm(null)
    setCategoryToSelect(null)
    setWalletToSelect(null)
    setRecurringCostToSelect(null)
    setRecurringIncomeToSelect(null)
  }

  // What every save does, whatever it wrote — one Transaction or the
  // several of a Shared Expense: `warning` is the write's Cash indicator.
  const handleWritten = (warning: boolean) => {
    closeForm()
    // The dataVersion effect also reloads after this render (ADR-0022); the
    // banner must survive that background reload, so reload never clears it
    // — each write sets or clears it itself ("last write wins").
    reload()
    setSavedWarning(warning ? formatMessage({ id: 'transactions.warning.negativeCash' }) : null)
  }

  const handleSaved = (transaction: Transaction) => handleWritten(transaction.warning)

  // A Draft became a Transaction (ADR-0036): its row goes at once — the
  // reload's refetch would drop it too, but not before the ledger's own
  // round trip — and then everything a save does: close the form, reload
  // the ledger (which now shows the Transaction), show the write warning.
  const handleApproved = (draft: DraftTransaction, transaction: Transaction) => {
    setDrafts((current) => current.filter((d) => d.id !== draft.id))
    handleSaved(transaction)
  }

  // Approve (ADR-0036): one tap calls the atomic endpoint with the Draft as
  // it stands. A 422 is the rules rejecting it — a missing or frozen
  // Wallet, a Category of the wrong type, a paid pin — and opens the
  // Transaction form pre-filled from the Draft, the rule message in its
  // banner, so its Save can go back through Approve with the edited
  // payload. Any other failure (the Draft already approved from another
  // device, the network) leaves the row with a message and refetches, so
  // a Draft that is gone goes here too.
  const handleApproveDraft = (draft: DraftTransaction) => {
    setDraftError(null)
    if (draftIsChange(draft)) {
      handleApproveChange(draft)
      return
    }
    approveDraftTransaction(token, draft.id)
      .then((transaction) => handleApproved(draft, transaction))
      .catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 422) {
          // A mirrored Draft (issue #156) is said from the catalog: the
          // rule by its code, or what is left to do — pick the Wallet of
          // one's own, or for a Share (issue #157), which has none to
          // pick, the Category. A Draft of one's own Assistant says the
          // ledger's rule the same way when it names itself — a link that
          // cannot be made says which (ADR-0041) — and keeps the server's
          // message otherwise.
          setForm({
            kind: 'approve',
            draft,
            message: draftIsMirror(draft)
              ? ruleErrorMessage(
                  intl,
                  error,
                  formatMessage({
                    id:
                      draftOwnTransferLeg(draft) === null
                        ? 'drafts.mirror.pickCategory'
                        : 'drafts.mirror.pickWallet',
                  }),
                )
              : ruleErrorMessage(intl, error, error.message),
          })
          return
        }
        setDraftError(formatMessage({ id: 'drafts.error.approve' }))
        reload()
      })
  }

  // A replacement or a removal (issue #158) is Approved as it stands: it
  // changes or removes a Transaction I already have, so there is no form
  // to open. The row goes and the ledger reloads; a refusal (a frozen
  // Wallet) is said under the block, by its rule code when it has one,
  // and the refetch puts back whatever is still pending.
  const handleApproveChange = (draft: DraftTransaction) => {
    approveDraftChange(token, draft.id)
      .then((changed) => {
        setDrafts((current) => current.filter((d) => d.id !== draft.id))
        reload()
        setSavedWarning(
          changed.some((t) => t.warning)
            ? formatMessage({ id: 'transactions.warning.negativeCash' })
            : null,
        )
      })
      .catch((error: unknown) => {
        setDraftError(ruleErrorMessage(intl, error, formatMessage({ id: 'drafts.error.approve' })))
        reload()
      })
  }

  // Edit (ADR-0036): the same pre-filled form, opened directly — no round
  // trip first, no message; the Save goes through Approve all the same.
  const handleEditDraft = (draft: DraftTransaction) => {
    setDraftError(null)
    setForm({ kind: 'approve', draft, message: null })
  }

  const handleDeleted = (deleted: Transaction) => {
    closeForm()
    // The deleted Transaction enters the app-wide undo stack (ADR-0031,
    // ADR-0034); the ledger reloads without it.
    pushDeleted({ kind: 'transaction', entity: deleted })
    reload()
    setSavedWarning(null)
  }

  // Discard (ADR-0036): the row goes at once — a Draft has no history, so
  // there is nothing to undo and no reason to wait — and the api call
  // follows; the transport bumps the cache clock on success, so every
  // other mounted tab refetches (ADR-0022). A failure puts the row back
  // where it was, with a message.
  const handleDiscardDraft = (draft: DraftTransaction) => {
    setDraftError(null)
    setDrafts((current) => current.filter((d) => d.id !== draft.id))
    discardDraftTransaction(token, draft.id).catch(() => {
      setDrafts((current) =>
        current.some((d) => d.id === draft.id)
          ? current
          : [...current, draft].sort((a, b) => a.id - b.id),
      )
      setDraftError(formatMessage({ id: 'drafts.error.discard' }))
    })
  }

  // A Shared Expense the Assistant wrote (issue #161) is Approved whole
  // from its card: what it wrote is in the ledger after the same reload as
  // a Save. A 422 opens the Shared Expense form pre-filled from the lines
  // and the card's choices, the rule in its banner, its Save going back
  // through this Approve with the form's payload. Any other refusal stays
  // on the card (the promise rejects).
  const bundleLines = (key: string) =>
    drafts.filter((draft) => draftSharedExpenseKey(draft) === key)
  const handleBundleWritten = (key: string, result: SharedExpenseResult) => {
    setBundleForm(null)
    setDrafts((current) => current.filter((draft) => draftSharedExpenseKey(draft) !== key))
    handleWritten(result.warning)
  }
  const handleApproveBundle = async (key: string, choices: DraftBundleChoices) => {
    setDraftError(null)
    try {
      handleBundleWritten(key, await approveDraftBundle(token, key, choices))
    } catch (error) {
      if (error instanceof ApiError && error.status === 422) {
        setBundleForm({
          key,
          drafts: bundleLines(key),
          choices,
          message: ruleErrorMessage(intl, error, formatMessage({ id: 'drafts.bundle.complete' })),
        })
        return
      }
      throw error
    }
  }

  // Discard of a bundle: every line goes at once, as a row's Discard.
  const handleDiscardBundle = (key: string) => {
    setDraftError(null)
    const lines = bundleLines(key)
    setDrafts((current) => current.filter((draft) => draftSharedExpenseKey(draft) !== key))
    discardDraftBundle(token, key).catch(() => {
      setDrafts((current) =>
        [...current.filter((draft) => draftSharedExpenseKey(draft) !== key), ...lines].sort(
          (a, b) => a.id - b.id,
        ),
      )
      setDraftError(formatMessage({ id: 'drafts.error.discard' }))
    })
  }

  // An Undo brought a Transaction back (ADR-0031): the ledger reloads so
  // it shows under its original date. `reload` is read through a ref so
  // only a new restore — never a re-render — triggers the reload.
  const reloadRef = useRef(reload)
  reloadRef.current = reload
  useEffect(() => {
    if (restored?.kind === 'transaction') {
      reloadRef.current()
    }
  }, [restored])

  // Clear all filters (panel footer, issue #92): resets the panel filters
  // only — the Type among them since issue #136 — and the search box keeps
  // its text. The existing reload-on-filter-change machinery refetches the
  // first page.
  const clearPanelFilters = () => {
    setFilterWalletId(undefined)
    setFilterType(undefined)
    setFilterCategoryId(ALL_CATEGORIES)
    setFilterFromDate('')
    setFilterToDate('')
    setFilterRecurring(undefined)
  }

  // Clear all (filtered line, issue #92): the panel filters AND the
  // search — input and debounced needle together, so no late debounce can
  // resurrect the query — one tap back to a fully clean list.
  const clearFiltersAndSearch = () => {
    clearPanelFilters()
    setSearch('')
    setSearchNeedle('')
  }

  // Export (US 7.3): the ledger exactly as the filters show it — every
  // matching row, not just the visible page — downloads as the import
  // template's .xlsx under the server's dated filename. The browser anchor
  // trick is the standard no-navigation download; the object URL lives only
  // for the click and is revoked right after.
  const handleExport = async () => {
    setExportError(null)
    try {
      const { blob, filename } = await exportTransactions(token, requestFilters())
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = filename
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      URL.revokeObjectURL(url)
    } catch (error) {
      setExportError(
        error instanceof ApiError
          ? error.message
          : formatMessage({ id: 'transactions.error.export' }),
      )
    }
  }

  return (
    <>
      <div className="flex items-center justify-between">
        <h2 className="font-semibold text-slate-900">{formatMessage({ id: 'transactions.title' })}</h2>
        {importState.draft === null && (
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={importState.open}
              className="text-sm font-medium text-slate-600 hover:text-slate-900"
            >
              {formatMessage({ id: 'transactions.import' })}
            </button>
            <button
              type="button"
              onClick={() => setForm({ kind: 'create' })}
              disabled={wallets === null || categories === null}
              className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-60"
            >
              {formatMessage({ id: 'transactions.newTransaction' })}
            </button>
          </div>
        )}
      </div>

      {importState.draft !== null ? (
        <ImportScreen
          controller={importState}
          wallets={wallets}
          categories={categories}
          onWalletCreated={addWalletToList}
          onCategoryCreated={addCategoryToList}
          onDone={() => {
            importState.done()
            reload()
          }}
        />
      ) : (
        <>
          {loadError !== null && <FormError className="mt-2 text-sm text-red-600">{loadError}</FormError>}
          {exportError !== null && (
            <FormError className="mt-2 text-sm text-red-600">{exportError}</FormError>
          )}
          {savedWarning !== null && (
            <FormError className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
              {savedWarning}
            </FormError>
          )}

          {/* Toolbar row (issue #92): the search input takes the width and
              the Filters toggle sits on its right. A truly empty ledger
              hides the whole row — there is nothing to search or filter.
              The mt-3 gap under the header row matches the Categories tab's
              search bar, so the screens read alike. */}
          {!ledgerEmpty && (
            <div className="mt-3 flex items-center gap-3">
              <input
                aria-label={formatMessage({ id: 'transactions.searchLabel' })}
                type="search"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder={formatMessage({ id: 'transactions.searchPlaceholder' })}
                className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none"
              />
              <button
                type="button"
                aria-expanded={filtersOpen}
                onClick={() => setFiltersOpen((open) => !open)}
                className="shrink-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-600"
              >
                {formatMessage({ id: 'transactions.filters' })} {filtersOpen ? '▾' : '▸'}
              </button>
            </div>
          )}

          {/* Filtered line (issue #92): visible only when at least one of
              the panel filters is set — search text never lands here
              (the box shows it, with its own native ✕). A chip's ✕ removes
              just that filter; Clear all also clears the search. The chips
              never wrap: the strip is one line and scrolls sideways when
              they overflow — the scrollbar is hidden, and the edge fades
              show which side holds hidden chips. Export lives only inside
              the Filters panel below. */}
          {panelFiltersActive && (
            <div className="mt-3 flex items-center gap-x-4">
              <div className="relative min-w-0 flex-1">
                {stripFades.left && (
                  <div className="pointer-events-none absolute inset-y-0 left-0 z-10 w-6 bg-gradient-to-r from-slate-50 to-transparent" />
                )}
                <div
                  ref={stripRef}
                  onScroll={refreshStripFades}
                  className="flex items-center gap-2 overflow-x-auto py-0.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
                >
                  {activeSegments.map((segment) => (
                    <span
                      key={segment.key}
                      className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700"
                    >
                      <span className="max-w-[12rem] truncate">{segment.label}</span>
                      <button
                        type="button"
                        aria-label={formatMessage({ id: 'transactions.filter.removeFilter' }, { label: segment.label })}
                        onClick={segment.clear}
                        className="text-slate-400 hover:text-slate-700"
                      >
                        ✕
                      </button>
                    </span>
                  ))}
                </div>
                {stripFades.right && (
                  <div className="pointer-events-none absolute inset-y-0 right-0 z-10 w-6 bg-gradient-to-l from-slate-50 to-transparent" />
                )}
              </div>
              <button
                type="button"
                onClick={clearFiltersAndSearch}
                className="shrink-0 text-xs font-medium text-slate-600 hover:text-slate-900"
              >
                {formatMessage({ id: 'transactions.clearAll' })}
              </button>
            </div>
          )}

          {filtersOpen && (
            <div className="mt-3 space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
              <div>
                <label htmlFor="filters-wallet" className="block text-sm font-medium text-slate-700">
                  {formatMessage({ id: 'transactions.filter.wallet' })}
                </label>
                <select
                  id="filters-wallet"
                  value={filterWalletId ?? ''}
                  onChange={(event) =>
                    setFilterWalletId(
                      event.target.value === '' ? undefined : Number(event.target.value),
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:border-indigo-500 focus:outline-none"
                >
                  <option value="">{formatMessage({ id: 'transactions.filter.allWallets' })}</option>
                  {wallets?.map((wallet) => (
                    <option key={wallet.id} value={wallet.id}>
                      {wallet.name}
                      {wallet.frozen ? ` · ${formatMessage({ id: 'transactions.filter.frozen' })}` : ''} ({formatEuros(wallet.balance)})
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="filters-from" className="block text-sm font-medium text-slate-700">
                    {formatMessage({ id: 'transactions.filter.from' })}
                  </label>
                  <input
                    id="filters-from"
                    type="date"
                    value={filterFromDate}
                    onChange={(event) => setFilterFromDate(event.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-slate-900 focus:border-indigo-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label htmlFor="filters-to" className="block text-sm font-medium text-slate-700">
                    {formatMessage({ id: 'transactions.filter.to' })}
                  </label>
                  <input
                    id="filters-to"
                    type="date"
                    value={filterToDate}
                    onChange={(event) => setFilterToDate(event.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-slate-900 focus:border-indigo-500 focus:outline-none"
                  />
                </div>
              </div>

              <div>
                <label htmlFor="filters-recurring" className="block text-sm font-medium text-slate-700">
                  {formatMessage({ id: 'transactions.filter.recurring' })}
                </label>
                <select
                  id="filters-recurring"
                  value={
                    filterRecurring === undefined
                      ? ''
                      : `${filterRecurring.kind}:${filterRecurring.id}`
                  }
                  onChange={(event) => {
                    const value = event.target.value
                    if (value === '') {
                      setFilterRecurring(undefined)
                      return
                    }
                    const [kind, id] = value.split(':')
                    setFilterRecurring({ kind: kind as 'cost' | 'income', id: Number(id) })
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:border-indigo-500 focus:outline-none"
                >
                  <option value="">{formatMessage({ id: 'transactions.filter.allTransactions' })}</option>
                  <optgroup label={formatMessage({ id: 'transactions.filter.recurringCosts' })}>
                    {recurringCosts.map((cost) => (
                      <option key={cost.id} value={`cost:${cost.id}`}>
                        {cost.name}
                      </option>
                    ))}
                  </optgroup>
                  <optgroup label={formatMessage({ id: 'transactions.filter.recurringIncomes' })}>
                    {recurringIncomes.map((income) => (
                      <option key={income.id} value={`income:${income.id}`}>
                        {income.name}
                      </option>
                    ))}
                  </optgroup>
                </select>
              </div>

              {/* Type (issue #136): all four Transaction types; nothing
                  chosen is every type. A type a chosen Category rules out
                  stays listed, greyed. Transfer and Opening Balance carry
                  no Category, so choosing one resets the Category filter
                  and the select below disables. */}
              <div>
                <label htmlFor="filters-type" className="block text-sm font-medium text-slate-700">
                  {formatMessage({ id: 'transactions.filter.type' })}
                </label>
                <select
                  id="filters-type"
                  value={filterType ?? ''}
                  onChange={(event) => {
                    const next =
                      event.target.value === ''
                        ? undefined
                        : (event.target.value as TransactionType)
                    setFilterType(next)
                    if (takesNoCategory(next)) {
                      setFilterCategoryId(ALL_CATEGORIES)
                    }
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:border-indigo-500 focus:outline-none"
                >
                  <option value="">{formatMessage({ id: 'transactions.filter.allTypes' })}</option>
                  {LEDGER_TYPES.map((type) => (
                    <option key={type} value={type} disabled={!typeSelectable(type)}>
                      {formatMessage({ id: LEDGER_TYPE_LABEL[type] })}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label htmlFor="filters-category" className="block text-sm font-medium text-slate-700">
                  {formatMessage({ id: 'transactions.filter.category' })}
                </label>
                <select
                  id="filters-category"
                  value={filterCategoryId}
                  disabled={takesNoCategory(filterType)}
                  onChange={(event) => setFilterCategoryId(Number(event.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:border-indigo-500 focus:outline-none disabled:bg-slate-100 disabled:text-slate-400"
                >
                  <option value={ALL_CATEGORIES}>{formatMessage({ id: 'transactions.filter.allCategories' })}</option>
                  <option value={UNCATEGORIZED}>{formatMessage({ id: 'transactions.filter.uncategorized' })}</option>
                  {categories?.map((category) => (
                    <option
                      key={category.id}
                      value={category.id}
                      disabled={!categorySelectable(category)}
                    >
                      {category.icon !== null ? `${category.icon} ` : ''}
                      {category.name}
                    </option>
                  ))}
                </select>
              </div>

              {/* Panel footer (issue #92): Clear all filters — visible only
                  while at least one panel filter is set, and it clears
                  exactly those (search untouched) — with Export to Excel
                  always present while the panel is open (nothing set: the
                  full-ledger export path). */}
              <div className="flex items-center justify-between border-t border-slate-100 pt-3">
                {panelFilterCount > 0 && (
                  <button
                    type="button"
                    onClick={clearPanelFilters}
                    className="text-xs font-medium text-slate-600 hover:text-slate-900"
                  >
                    {formatMessage({ id: 'transactions.filter.clearAllFilters' })}
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleExport}
                  className="text-xs font-medium text-slate-600 hover:text-slate-900"
                >
                  {formatMessage({ id: 'transactions.filter.exportToExcel' })}
                </button>
              </div>
            </div>
          )}

          {selectedWallet?.frozen && (
            <p className="mt-3 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-500">
              {formatMessage({ id: 'transactions.frozenBanner' })}
            </p>
          )}

          {/* The pinned Drafts (ADR-0036): above the ledger, whatever the
              filters and search say — a Draft is not a Transaction and
              never filtered as one. Hidden when there is none, and held
              back until the Wallet and Category lists are loaded: a name
              lookup against an empty list would mark a resolved field as
              missing for a moment. */}
          {wallets !== null && categories !== null && (
            <DraftTransactionsBlock
              drafts={drafts}
              wallets={wallets}
              categories={categories}
              error={draftError}
              onApprove={handleApproveDraft}
              onEdit={handleEditDraft}
              onDiscard={handleDiscardDraft}
              onApproveBundle={handleApproveBundle}
              onDiscardBundle={handleDiscardBundle}
            />
          )}

          {wallets === null || categories === null || transactions === null ? (
            <p className="mt-3 text-sm text-slate-500">{formatMessage({ id: 'transactions.loading' })}</p>
          ) : transactions.length === 0 ? (
            <p className="mt-3 text-sm text-slate-500">
              {searchNeedle !== ''
                ? formatMessage({ id: 'transactions.empty.search' })
                : panelFiltersActive
                  ? formatMessage({ id: 'transactions.empty.filters' })
                  : formatMessage({ id: 'transactions.empty.noSearch' })}
            </p>
          ) : (
            <ul className="mt-2 space-y-2">
              {transactions.map((transaction) => {
                const editable =
                  transaction.type !== 'opening_balance' &&
                  !onFrozenWallet(transaction)
                const category = categoryName(transaction.category_id)
                // Every Recurring definition the Transaction pays, in the
                // order of its links (ADR-0041); the same one twice is
                // named twice — it paid two Occurrences.
                const linkedNames = transaction.links.flatMap((link) => {
                  const definitions = link.kind === 'cost' ? recurringCosts : recurringIncomes
                  const name = definitions.find((d) => d.id === link.definition_id)?.name
                  return name === undefined ? [] : [name]
                })
                const walletLabel =
                  transaction.type === 'transfer'
                    ? `${walletName(transaction.source_wallet_id)} → ${walletName(
                        transaction.destination_wallet_id,
                      )}`
                    : walletName(transaction.wallet_id)
                return (
                  <li key={transaction.id}>
                    <button
                      type="button"
                      disabled={!editable}
                      onClick={() => setForm({ kind: 'edit', transaction })}
                      className={`flex w-full items-center justify-between gap-2 rounded-2xl border border-slate-200 bg-white px-4 py-3 text-left shadow-sm ${
                        editable ? '' : 'opacity-70'
                      }`}
                    >
                      <span className="min-w-0">
                        <span className="block truncate text-sm font-medium text-slate-900">
                          {transactionTitle(transaction, category, intl)}
                        </span>
                        <span className="block truncate text-xs text-slate-500">
                          {formatLedgerDate(transaction.date)} · {walletLabel}
                          {locationSuffix(transaction)}
                        </span>
                        {linkedNames.length > 0 && (
                          <span className="block truncate text-xs text-slate-500">
                            {formatMessage(
                              { id: 'transactions.row.links' },
                              { names: linkedNames.join(', ') },
                            )}
                          </span>
                        )}
                        {/* The one fact of the other person's ledger I may
                        see (issue #156): whether their side of what I
                        recorded on their Contact Wallet is still a Draft
                        or was Approved; and, on their Approved mirror in
                        mine, that it is one. */}
                        {transaction.mirror_role === 'origin' &&
                          (transaction.mirror_state === 'pending' ||
                            transaction.mirror_state === 'approved') && (
                            <span className="block truncate text-xs text-indigo-700">
                              {formatMessage({
                                id: `transactions.mirror.${transaction.mirror_state}`,
                              })}
                            </span>
                          )}
                        {transaction.mirror_role === 'twin' && (
                          <span className="block truncate text-xs text-indigo-700">
                            {formatMessage({ id: 'transactions.mirror.twin' })}
                          </span>
                        )}
                        {/* On either half, a correction of mine the other
                        person has not Approved yet (issue #158). */}
                        {transaction.mirror_state === 'change_pending' && (
                          <span className="block truncate text-xs text-amber-700">
                            {formatMessage({ id: 'transactions.mirror.change_pending' })}
                          </span>
                        )}
                      </span>
                      <span className="shrink-0 text-sm font-semibold text-slate-900">
                        {signedAmount(transaction)}
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
          {nextCursor !== null && (
            <div
              ref={sentinelRef}
              className="flex items-center justify-center py-3 text-xs text-slate-500"
            >
              {loadingMore ? formatMessage({ id: 'transactions.loadingMore' }) : ''}
            </div>
          )}
        </>
      )}

      {form !== null && wallets !== null && categories !== null && (
        <TransactionModal
          // A Draft's form is keyed by the Draft (ADR-0036): opening
          // another Draft starts a fresh form from its values.
          key={form.kind === 'approve' ? `draft-${form.draft.id}` : form.kind}
          wallets={wallets}
          categories={categories}
          recurringCosts={recurringCosts}
          recurringIncomes={recurringIncomes}
          editing={form.kind === 'edit' ? form.transaction : null}
          // The Draft flow (ADR-0036, issues #124/#125): the form opens
          // pre-filled from the Draft as it stands, its Save goes through
          // Approve with the edited payload instead of the create call,
          // and the rule message a one-tap Approve got shows in the banner
          // from the start — the Field Errors then point at what is left.
          initialValues={form.kind === 'approve' ? form.draft : null}
          initialError={form.kind === 'approve' ? form.message : null}
          mirrorOwnLeg={form.kind === 'approve' ? draftOwnTransferLeg(form.draft) : null}
          fixedByMirror={form.kind === 'approve' && draftIsMirror(form.draft)}
          save={
            form.kind === 'approve'
              ? (input) => approveDraftTransaction(token, form.draft.id, input)
              : undefined
          }
          onSaved={
            form.kind === 'approve'
              ? (transaction) => handleApproved(form.draft, transaction)
              : handleSaved
          }
          // Shared Expense (issue #153, ADR-0040) is a way of entering a
          // new Transaction: the ordinary Transactions it wrote are in the
          // ledger after the same reload.
          onSharedExpenseSaved={
            form.kind === 'create' ? (result) => handleWritten(result.warning) : undefined
          }
          // Who the Shared Expense form suggests first: read from the
          // ledger rows the screen holds, so nothing extra is fetched.
          recentContactIds={
            form.kind === 'create'
              ? recentShareContacts(
                  transactions ?? [],
                  wallets.filter((wallet) => wallet.type === 'contact'),
                )
              : undefined
          }
          onDeleted={handleDeleted}
          onClose={closeForm}
          onAddCategory={(type) => {
            setCategoryModalType(type)
            setCategoryModalOpen(true)
          }}
          categoryToSelect={categoryToSelect}
          onAddWallet={(target, type) => {
            setWalletModalTarget({ target, type })
          }}
          walletToSelect={walletToSelect}
          onAddRecurringCost={() => setRecurringCostModalOpen(true)}
          recurringCostToSelect={recurringCostToSelect}
          onAddRecurringIncome={() => setRecurringIncomeModalOpen(true)}
          recurringIncomeToSelect={recurringIncomeToSelect}
        />
      )}

      {bundleForm !== null && wallets !== null && categories !== null && (
        <DraftBundleModal
          key={bundleForm.key}
          drafts={bundleForm.drafts}
          wallets={wallets}
          categories={categories}
          message={bundleForm.message}
          choices={bundleForm.choices}
          save={(input) => approveDraftBundle(token, bundleForm.key, { sharedExpense: input })}
          onSaved={(result) => handleBundleWritten(bundleForm.key, result)}
          onClose={() => setBundleForm(null)}
        />
      )}

      {recurringCostModalOpen && (
        <RecurringDefinitionModal
          side="costs"
          onSaved={handleRecurringCostCreated}
          onClose={() => setRecurringCostModalOpen(false)}
        />
      )}

      {recurringIncomeModalOpen && (
        <RecurringDefinitionModal
          side="incomes"
          onSaved={handleRecurringIncomeCreated}
          onClose={() => setRecurringIncomeModalOpen(false)}
        />
      )}

      {categoryModalOpen && (
        <CategoryModal
          lockedType={categoryModalType}
          onSaved={handleCategoryCreated}
          onClose={() => setCategoryModalOpen(false)}
        />
      )}

      {walletModalTarget !== null && (
        <WalletModal
          allowedTypes={
            walletModalTarget.target === 'wallet'
              ? // ADR-0017: an Expense may record consumption a Contact
                // paid for — all four types; an Income never may.
                walletModalTarget.type === 'expense'
                ? undefined
                : ['checking', 'credit_card', 'cash']
              : undefined
          }
          onSaved={handleWalletCreated}
          onClose={() => {
            // A cancelled wallet modal forgets where it was opened from: a
            // later pick from another form must not inherit the stale
            // routing.
            setWalletModalTarget(null)
          }}
        />
      )}
    </>
  )
}
