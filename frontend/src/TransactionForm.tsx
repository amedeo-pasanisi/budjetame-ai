import { useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { useIntl } from 'react-intl'

import { FormError } from './FormError'
import {
  ApiError,
  TOKEN_KEY,
  apiErrorMessage,
  createTransaction,
  deleteTransaction,
  updateTransaction,
  type Category,
  type DraftLink,
  type RecurringCost,
  type RecurringIncome,
  type RecurringLink,
  type RecurringLinkInput,
  type SharedExpenseResult,
  type Transaction,
  type TransactionInput,
  type Wallet,
} from './api'
import { SharedExpenseForm } from './SharedExpenseForm'
import {
  CategoryField,
  RecurringLinksField,
  SplitSwitch,
  TransferBalancePreview,
  TransferWalletFields,
  TypeSelector,
  WalletBalancePreview,
  WalletField,
  type LinkRow,
  type TransactionFormType,
  type WalletTarget,
} from './transactionFields'
import { MapPicker } from './MapPicker'
import { projectBalance, projectTransfer } from './balanceProjection'
import {
  formatLocation,
  getGpsPosition,
  latLngFromWire,
  latLngToWire,
  mapLink,
  placeFromWire,
  placeToWire,
  type LatLng,
  type Place,
} from './location'
import { NON_CONTACT_WALLET_TYPES, todayInRome } from './transactions'
import { FieldError } from './FieldError'
import { fieldErrorProps, parseAmount, type FieldErrors } from './validation'
import { LINK_RULES, ruleErrorMessage } from './ruleErrors'
import { SIDES } from './recurringSide'

/** The fields the form can start from: the Transaction's own, minus what
 * the server assigns (id, warning, timestamp). */
type InitialField = Exclude<keyof Transaction, 'id' | 'warning' | 'created_at'>

/** The partial initial values the form starts from when it is neither
 * empty nor editing (issue #124, ADR-0036): the Transaction's field names,
 * each possibly missing — absent or null — so a Draft Transaction, which
 * carries the same fields each nullable, passes as it stands, and a
 * Transaction does too. What they carry is rendered as is. What they miss
 * stays empty where the field can show empty (amount, date), so Save
 * reveals the Field Error on it, and takes the create form's default where
 * it cannot: a missing type is an Expense, and a Wallet the pickers cannot
 * offer — missing, frozen (ADR-0002) or unknown — gives way to the first
 * active one, the way a new Transaction starts.
 *
 * Recurring links (ADR-0041): `links` seed one new row each, in order —
 * the definitions, never the pins: the Save pays what is oldest then. A
 * Transaction's links and the definitions a Draft Transaction lists
 * (issue #167) both pass: only the kind and the definition are read, and
 * the entries of the kind the form opens with become rows. */
export type TransactionInitialValues = {
  [K in Exclude<InitialField, 'links'>]?: Transaction[K] | null
} & {
  links?: readonly (RecurringLink | DraftLink)[] | null
}

/** The kind of Recurring definition a Transaction's links name (ADR-0027,
 * ADR-0041), picked by its type and, for a Transfer, its direction: money
 * going out pays Recurring Costs, money coming in Recurring Incomes. Null
 * for a Transfer that is not between one own Wallet and one Contact
 * Wallet: it carries no link. */
function linkKindOf(
  type: TransactionFormType,
  source: Wallet | undefined,
  destination: Wallet | undefined,
): 'cost' | 'income' | null {
  if (type === 'expense') return 'cost'
  if (type === 'income') return 'income'
  const sourceIsContact = source?.type === 'contact'
  const destinationIsContact = destination?.type === 'contact'
  if (source === undefined || destination === undefined) return null
  if (sourceIsContact === destinationIsContact) return null
  return destinationIsContact ? 'cost' : 'income'
}

type TransactionFormProps = {
  wallets: Wallet[]
  categories: Category[]
  recurringCosts: RecurringCost[]
  recurringIncomes: RecurringIncome[]
  editing: Transaction | null
  /** Partial initial values for a form that is not editing (issue #124,
   * ADR-0036): a Draft Transaction opens pre-filled from them. Ignored
   * while `editing` is set, which seeds the form from the Transaction
   * itself. */
  initialValues?: TransactionInitialValues | null
  /** The caller-supplied save (issue #124, ADR-0036): given the validated
   * payload, persists it and returns the Transaction that resulted. When
   * set, the form never calls the create or update endpoint itself — a
   * Draft Transaction's Save goes through Approve this way. Validation,
   * the error banner and `onSaved` work exactly as for the form's own
   * save. */
  save?: (input: TransactionInput) => Promise<Transaction>
  /** The message the error banner shows from the start (issue #125,
   * ADR-0036): the rule a one-tap Approve of a Draft Transaction broke —
   * a frozen Wallet, a Category of the wrong type — which the pre-filled
   * fields alone cannot show. Cleared by the next Save attempt like any
   * banner message. */
  initialError?: string | null
  /** Set when the form completes a Draft that mirrors a Transaction a
   * linked person recorded (issue #156, ADR-0039): the type, amount, date
   * and their Contact Wallet are what that person entered and cannot be
   * changed here; this names the one Transfer leg that stays open — the
   * Wallet of one's own. The Description stays the Account's to set. */
  mirrorOwnLeg?: 'source' | 'destination' | null
  /** Set when the form completes any Draft that mirrors a Transaction a
   * linked person recorded (issues #156, #157): its type, amount, date and
   * Wallets are fixed, except the Transfer leg `mirrorOwnLeg` names. A
   * Share — an Expense on one's Contact Wallet for that person — has no
   * leg open: only its Category, Recurring link and Description are the
   * Account's to set. */
  fixedByMirror?: boolean
  onSaved: (transaction: Transaction) => void
  /** Called with what the Shared Expense form wrote (issue #153,
   * ADR-0040). An Expense's "Split with others" switch is offered only
   * when this is set and the form enters a new Transaction from nothing —
   * never while editing one or completing a Draft. */
  onSharedExpenseSaved?: (result: SharedExpenseResult) => void
  /** The Contact Wallets the user shared with lately, the latest first:
   * the Shared Expense form suggests them before anything is typed. */
  recentContactIds?: number[]
  /** Called with the full Transaction after a successful single-tap delete
   * (ADR-0031). The screen uses it to populate the undo buffer. */
  onDeleted: (deleted: Transaction) => void
  onCancel: () => void
  /** Inline entity creation (ADR-0013): opens the Category create modal
   * hosted by the screen, locked to the transaction's current type —
   * Expense for an Expense, Income for an Income. The Transfer form has no
   * Category field, so it never calls this. */
  onAddCategory: (type: 'expense' | 'income') => void
  /** The freshly created Category the screen reports back: the field selects
   * it, leaving the rest of the draft untouched. */
  categoryToSelect: number | null
  /** Inline entity creation (ADR-0013): opens the Wallet create modal
   * hosted by the screen — all four types (including Contact) for an
   * Expense's Wallet field and a Transfer's From/To, Checking/Credit
   * Card/Cash only for an Income's Wallet field (ADR-0017). The form
   * reports its current type so the screen can restrict the modal
   * accordingly. */
  onAddWallet: (target: WalletTarget, type: TransactionFormType) => void
  /** The freshly created Wallet the screen reports back, with the field
   * whose sentinel was picked: that exact field selects it, leaving the
   * rest of the draft untouched. */
  walletToSelect: { id: number; target: WalletTarget } | null
  /** Inline entity creation (ADR-0013): opens the Recurring Cost create
   * modal hosted by the screen, stacked on top of this one — the Recurring
   * Cost field's sentinel (an Expense, or a Transfer to a Contact Wallet,
   * ADR-0027). */
  onAddRecurringCost: () => void
  /** The freshly created Recurring Cost the screen reports back: the field
   * selects it — which per the linking contract immediately pays the new
   * definition's oldest Unpaid Occurrence — leaving the rest of the draft
   * untouched. */
  recurringCostToSelect: number | null
  /** Inline entity creation (ADR-0013): opens the Recurring Income create
   * modal hosted by the screen, stacked on top of this one — the Recurring
   * Income field's sentinel (an Income, or a Transfer from a Contact
   * Wallet, ADR-0027). */
  onAddRecurringIncome: () => void
  /** The freshly created Recurring Income the screen reports back, mirror
   * of the cost contract: the field selects it, paying the new
   * definition's oldest Unpaid Occurrence. */
  recurringIncomeToSelect: number | null
}

/** The Transaction form's draft, as submit-and-validate (ADR-0029) sees
 * it: everything that can be wrong, in one flat record, so the pure
 * `validate()` below can judge it without touching React. */
type TransactionDraft = {
  type: TransactionFormType
  amount: string
  date: string
  walletId: number | undefined
  /** The type of the selected Wallet — 'contact' for an Income is the one
   * rule the deleted silent reset used to paper over. */
  selectedWalletType: Wallet['type'] | undefined
  sourceWalletId: number | undefined
  destinationWalletId: number | undefined
}

/** Submit-and-validate (ADR-0029): the Transaction form's pure validation.
 * Returns one Field Error per wrong field — keyed by the error keys the
 * fields render under and carrying the message id (issue #117, catalogs.ts)
 * — and nothing for a valid form. Runs on every Save click before any API
 * call; a form with errors submits nothing. The caller formats the ids
 * through react-intl so the field text follows the Account Locale. Reuses
 * the shared tolerant amount parser from the validation layer (issue
 * #102), never re-implementing it: an empty Amount is its own message, an
 * unparseable one (letters, signs, malformed groupings) another, and a
 * parseable-but-non-positive one a third. */
function validate(draft: TransactionDraft): FieldErrors {
  const errors: FieldErrors = {}
  const trimmedAmount = draft.amount.trim()
  if (trimmedAmount === '') {
    errors.amount = 'txForm.validation.amountEmpty'
  } else if (parseAmount(trimmedAmount) === null) {
    // parseAmount reads a finite positive number, or null for everything
    // else. Split the nulls the way users experience them: text that is
    // not an amount at all, vs a number that just is not positive.
    errors.amount = /^-?\d+([.,]\d+)?$/.test(trimmedAmount)
      ? 'txForm.validation.amountNotPositive'
      : 'txForm.validation.amountInvalid'
  }
  if (draft.date.trim() === '') {
    errors.date = 'txForm.validation.dateEmpty'
  }
  if (draft.type === 'transfer') {
    if (draft.sourceWalletId === undefined) {
      errors.source = 'txForm.validation.sourceRequired'
    }
    if (draft.destinationWalletId === undefined) {
      errors.destination = 'txForm.validation.destinationRequired'
    }
    if (
      draft.sourceWalletId !== undefined &&
      draft.sourceWalletId === draft.destinationWalletId
    ) {
      // Both legs are equally wrong: the same message rides under each.
      errors.source = 'txForm.validation.sameWallet'
      errors.destination = 'txForm.validation.sameWallet'
    }
  } else {
    if (draft.walletId === undefined) {
      errors.wallet = 'txForm.validation.walletRequired'
    } else if (draft.type === 'income' && draft.selectedWalletType === 'contact') {
      errors.wallet = 'txForm.validation.incomeNoContact'
    }
  }
  return errors
}

/** The form type a stored type opens as: an Opening Balance (never edited
 * here) and a missing type both fall back to the create default, Expense. */
function formTypeOf(type: Transaction['type'] | null | undefined): TransactionFormType {
  return type === 'transfer' ? 'transfer' : type === 'income' ? 'income' : 'expense'
}

/** The create/edit/delete form for a Transaction (Expense, Income, or
 * Transfer), hosted in the modal shell (TransactionModal) by the
 * Transactions tab. Cancel — like the shell's backdrop and Escape —
 * abandons the draft without saving. */
export function TransactionForm({
  wallets,
  categories,
  recurringCosts,
  recurringIncomes,
  editing,
  initialValues = null,
  save,
  initialError = null,
  mirrorOwnLeg = null,
  fixedByMirror: mirrored = false,
  onSaved,
  onSharedExpenseSaved,
  recentContactIds = [],
  onDeleted,
  onCancel,
  onAddCategory,
  categoryToSelect,
  onAddWallet,
  walletToSelect,
  onAddRecurringCost,
  recurringCostToSelect,
  onAddRecurringIncome,
  recurringIncomeToSelect,
}: TransactionFormProps) {
  const intl = useIntl()
  const { formatMessage } = intl
  // Shared Expense (issue #153, ADR-0040) is an Expense's "Split with
  // others" switch, for a new Transaction entered from nothing. Turning it
  // on swaps this form's fields for the Shared Expense form's; the amount,
  // date and Description typed so far are one draft across both.
  const offerSharedExpense =
    onSharedExpenseSaved !== undefined &&
    editing === null &&
    initialValues === null &&
    save === undefined
  const [sharedExpense, setSharedExpense] = useState(false)
  // What the form starts from (issue #124): the Transaction being edited,
  // else the partial initial values, else nothing — a new Transaction with
  // the create defaults.
  const seed: TransactionInitialValues | null = editing ?? initialValues
  const [type, setType] = useState<TransactionFormType>(formTypeOf(seed?.type))
  const [amount, setAmount] = useState(seed?.amount ?? '')
  // Initial values without a date leave the field empty for Save to point
  // at; only a form starting from nothing takes today.
  const [date, setDate] = useState(seed === null ? todayInRome() : (seed.date ?? ''))
  // Frozen Wallets are read-only (ADR-0002): they can never receive a new
  // Transaction, so the form only offers active Wallets in its pickers and
  // seeds its defaults from them. The screen passes the full list
  // (include_frozen) because the ledger filter needs it.
  const assignableWallets = wallets.filter((wallet) => !wallet.frozen)
  // The default Wallet for an Expense/Income: the first spendable one. A
  // Contact Wallet never defaults — an Expense on one is a deliberate pick
  // (ADR-0017), and Incomes cannot use one at all. Feeding the initial
  // seed only.
  const spendableWallets = useMemo(
    () => assignableWallets.filter((w) => NON_CONTACT_WALLET_TYPES.includes(w.type)),
    [assignableWallets],
  )
  const firstSpendableWalletId = spendableWallets[0]?.id
  // The create defaults for the three Wallet fields: the first spendable
  // Wallet for an Expense/Income, the first two active ones for a
  // Transfer's legs.
  const defaultWalletIds = {
    wallet: firstSpendableWalletId,
    source: assignableWallets[0]?.id,
    destination: assignableWallets[1]?.id ?? assignableWallets[0]?.id,
  }
  // An initial Wallet counts only when the pickers can offer it (issue
  // #124): a frozen or unknown one would sit invisibly behind a select
  // showing its first row, so it gives way to the create default instead.
  const offeredWalletId = (id: number | null | undefined): number | undefined =>
    id !== null && id !== undefined && assignableWallets.some((wallet) => wallet.id === id)
      ? id
      : undefined
  // The Wallet fields a form starts with: while editing, the Transaction's
  // own for its type and the defaults for the fields its type never shows
  // (the type is locked, so they never surface); otherwise the initial
  // values where the pickers can offer them, the defaults everywhere else.
  const initialWalletIds =
    editing !== null
      ? editing.type === 'transfer'
        ? {
            wallet: undefined,
            source: editing.source_wallet_id ?? undefined,
            destination: editing.destination_wallet_id ?? undefined,
          }
        : {
            wallet: editing.wallet_id ?? defaultWalletIds.wallet,
            source: defaultWalletIds.source,
            destination: defaultWalletIds.destination,
          }
      : {
          wallet: offeredWalletId(initialValues?.wallet_id) ?? defaultWalletIds.wallet,
          source: offeredWalletId(initialValues?.source_wallet_id) ?? defaultWalletIds.source,
          destination:
            offeredWalletId(initialValues?.destination_wallet_id) ??
            defaultWalletIds.destination,
        }
  const [walletId, setWalletId] = useState<number | undefined>(initialWalletIds.wallet)
  // The Wallet picker's allowed types depend on the form type (ADR-0017):
  // Expenses may record consumption a Contact paid for, Incomes may not.
  // There is no silent reset anymore (ADR-0029): switching an Expense that
  // picked a Contact Wallet to Income keeps the selection, and Save blocks
  // it with the "Incomes can't be recorded on contact wallets." Field
  // Error instead of swapping the Wallet behind the user's back.
  const [sourceWalletId, setSourceWalletId] = useState<number | undefined>(
    initialWalletIds.source,
  )
  const [destinationWalletId, setDestinationWalletId] = useState<number | undefined>(
    initialWalletIds.destination,
  )
  const [categoryId, setCategoryId] = useState<number | null>(seed?.category_id ?? null)

  // Inline entity creation (ADR-0013): when the screen's inner Category
  // modal saves, it reports the new Category's id here so this field
  // selects it — the only field that changes, the rest of the draft stays.
  useEffect(() => {
    if (categoryToSelect !== null) {
      setCategoryId(categoryToSelect)
    }
  }, [categoryToSelect])
  // The Wallet field's inline creation, same contract — but a Transfer has
  // two Wallet fields, so the screen reports the target too: the new
  // Wallet's id lands in exactly the field whose sentinel was picked
  // ('wallet' for an Expense/Income, 'source' or 'destination' for a
  // Transfer), and nothing else in the draft moves.
  useEffect(() => {
    if (walletToSelect === null) return
    if (walletToSelect.target === 'source') {
      setSourceWalletId(walletToSelect.id)
    } else if (walletToSelect.target === 'destination') {
      setDestinationWalletId(walletToSelect.id)
    } else {
      setWalletId(walletToSelect.id)
    }
  }, [walletToSelect])
  // The Recurring links (ADR-0041, issue #165), as rows: a saved link of
  // the edited Transaction is a row locked on its definition, kept by its
  // id — so an untouched link is never re-pinned — and a picked definition
  // is a row the Save turns into a new link. An empty row is the field at
  // rest, like the single select it replaces; it is never sent.
  const nextRowKey = useRef(0)
  const newRow = (definitionId: number | null = null): LinkRow => ({
    key: nextRowKey.current++,
    linkId: null,
    definitionId,
    occurrenceDate: null,
  })
  const initialLinkKind = linkKindOf(
    formTypeOf(seed?.type),
    wallets.find((w) => w.id === initialWalletIds.source),
    wallets.find((w) => w.id === initialWalletIds.destination),
  )
  const [linkRows, setLinkRows] = useState<LinkRow[]>(() => {
    if (editing !== null) {
      const saved = editing.links.map((link) => ({
        key: nextRowKey.current++,
        linkId: link.id,
        definitionId: link.definition_id,
        occurrenceDate: link.occurrence_date,
      }))
      return saved.length > 0 ? saved : [newRow()]
    }
    const seeded = (initialValues?.links ?? [])
      .filter((link) => link.kind === initialLinkKind)
      .map((link) => link.definition_id)
    return seeded.length > 0 ? seeded.map((id) => newRow(id)) : [newRow()]
  })
  // Inline entity creation (ADR-0013): a row's sentinel opens the screen's
  // create modal for the kind, and the new definition the screen reports
  // back lands in that row — or, if it is gone, in the first empty one —
  // which per the linking contract pays the new definition's oldest Unpaid
  // Occurrence. The only field that changes, the rest of the draft stays.
  // Each kind reports through its own prop and is heard on its own: the
  // screen keeps the last Recurring Cost it reported while the form, now
  // an Income, creates a Recurring Income — and the two kinds number their
  // definitions apart, so the ids alone could not tell a new one.
  const rowAwaitingDefinition = useRef<number | null>(null)
  const selectCreatedDefinition = (definitionId: number | null) => {
    if (definitionId === null) return
    setLinkRows((rows) => {
      const target =
        rows.find((row) => row.key === rowAwaitingDefinition.current && row.linkId === null) ??
        rows.find((row) => row.linkId === null && row.definitionId === null)
      if (target === undefined) {
        return [...rows, newRow(definitionId)]
      }
      return rows.map((row) => (row === target ? { ...row, definitionId } : row))
    })
    setLinksRemovedByFlip(0)
    rowAwaitingDefinition.current = null
  }
  useEffect(() => {
    selectCreatedDefinition(recurringCostToSelect)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs when the screen reports a new Recurring Cost
  }, [recurringCostToSelect])
  useEffect(() => {
    selectCreatedDefinition(recurringIncomeToSelect)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs when the screen reports a new Recurring Income
  }, [recurringIncomeToSelect])
  const [description, setDescription] = useState(seed?.description ?? '')
  const descriptionField = useRef<HTMLTextAreaElement | null>(null)
  // Auto-grow (issue #53): rows follow the explicit line count so the field
  // always holds every line; the measured-height effect below absorbs soft
  // wraps (one long line folding over the field width), which line counts
  // cannot see and jsdom cannot lay out.
  const descriptionRows = Math.max(2, description.split('\n').length)
  useLayoutEffect(() => {
    const el = descriptionField.current
    if (el === null) return
    el.style.height = 'auto'
    const contentHeight = el.scrollHeight
    if (contentHeight > 0) {
      el.style.height = `${contentHeight}px`
    }
  }, [description])
  const [location, setLocation] = useState<LatLng | null>(() =>
    latLngFromWire(seed?.latitude ?? null, seed?.longitude ?? null),
  )
  // The optional Place reference (ADR-0005): set by a pick that carries one
  // (search pick, Google-map tap), cleared by a coordinates-only pick
  // (Leaflet tap, GPS), or Remove. It always accompanies coordinates — never
  // the reverse.
  const [place, setPlace] = useState<Place | null>(() =>
    placeFromWire(seed?.place_name ?? null, seed?.place_id ?? null),
  )
  const [showingPicker, setShowingPicker] = useState(false)
  // GPS feedback (issue #35): true while the "Use my location" lookup runs,
  // so the button can disable and show "Locating…" instead of failing silently.
  const [locating, setLocating] = useState(false)
  // Place-name lookup on a map-tap (issue #34): true while the Places API
  // fetch runs, so the save button is disabled during the "Looking up…"
  // overlay — the user is still "searching for a location".
  // Inline failure message for the GPS lookup (denied, timeout, unavailable),
  // cleared by a successful GPS pick, a map pick, or a Remove.
  const [gpsError, setGpsError] = useState<string | null>(null)
  // True while the Google map's Places API looks up a tapped POI's name,
  // propagated from GoogleMapPicker via MapPicker's onLookingUpChange.
  const [lookingUpForPlace, setLookingUpForPlace] = useState(false)
  const [error, setError] = useState<string | null>(initialError)
  // Field Errors (ADR-0029): revealed by a Save attempt, they persist
  // while the user types and refresh only on the next Save click — never
  // live, never on blur.
  const [errors, setErrors] = useState<FieldErrors>({})
  const [submitting, setSubmitting] = useState(false)

  const isEditing = editing !== null
  // A mirrored Draft (issue #156) keeps its type, amount, date and the
  // other person's Contact Wallet; a Share (issue #157) also its one Wallet.
  const fixedByMirror = mirrored || mirrorOwnLeg !== null
  const isTransfer = type === 'transfer'

  const sourceWallet = wallets.find((w) => w.id === sourceWalletId)
  const destinationWallet = wallets.find((w) => w.id === destinationWalletId)
  // The kind of the links (ADR-0027/0041): the field below renders the
  // rows of that kind, and none for a Transfer that carries no link. Type
  // and Wallets are fixed while editing, so the kind only changes on a new
  // Transaction: its rows were picked for the other kind and are cleared,
  // so a link of the wrong kind never reaches the API. Nothing is asked:
  // a notice under the field says how many links went and why (issue
  // #166), until a row is picked again.
  const linkKind = linkKindOf(type, sourceWallet, destinationWallet)
  // Everything that differs between the two kinds of link, read once:
  // the definitions a row offers, the create modal its sentinel opens,
  // and the side's API (`recurringSide.ts`, ADR-0033).
  const linkSide =
    linkKind === null
      ? null
      : linkKind === 'cost'
        ? { definitions: recurringCosts, onAdd: onAddRecurringCost, api: SIDES.costs.api }
        : { definitions: recurringIncomes, onAdd: onAddRecurringIncome, api: SIDES.incomes.api }
  const previousLinkKind = useRef(initialLinkKind)
  const [linksRemovedByFlip, setLinksRemovedByFlip] = useState(0)
  useEffect(() => {
    if (previousLinkKind.current === linkKind) return
    previousLinkKind.current = linkKind
    if (!isEditing) {
      const picked = linkRows.filter((row) => row.definitionId !== null).length
      if (picked > 0) {
        setLinksRemovedByFlip(picked)
      }
      setLinkRows([newRow()])
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs on a kind flip only: it reads the rows of that render, and newRow only reads a ref
  }, [linkKind, isEditing])
  // The Occurrence each new row will pay (ADR-0041, issue #166). The
  // Save resolves the new links of one definition in row order, after
  // freeing the saved links the edit removed. One new row of a definition
  // with nothing freed pays what the list already says
  // (`next_unpaid_occurrence_date`); a repeat, or a freed link of that
  // definition, is the server's to say: the rules are asked, not copied.
  // Answers are kept per definition and freed links, with the count
  // asked for, so removing a row needs no new question.
  const [nextUnpaid, setNextUnpaid] = useState<
    Record<string, { asked: number; dates: string[] }>
  >({})
  const newRowsByDefinition = new Map<number, LinkRow[]>()
  for (const row of linkRows) {
    if (row.linkId === null && row.definitionId !== null) {
      newRowsByDefinition.set(row.definitionId, [
        ...(newRowsByDefinition.get(row.definitionId) ?? []),
        row,
      ])
    }
  }
  const freedLinks = (editing?.links ?? []).filter(
    (link) => !linkRows.some((row) => row.linkId === link.id),
  )
  const paying: Record<number, string | null> = {}
  const toAsk: { key: string; definitionId: number; count: number; freed: number[] }[] = []
  for (const [definitionId, rows] of newRowsByDefinition) {
    const freed = freedLinks
      .filter((link) => link.definition_id === definitionId)
      .map((link) => link.id)
    const key = `${linkKind}:${definitionId}:${freed.join(',')}`
    const answer = nextUnpaid[key]
    const listed = linkSide?.definitions.find(
      (definition) => definition.id === definitionId,
    )?.next_unpaid_occurrence_date
    const dates = answer?.dates ?? (freed.length === 0 && listed ? [listed] : [])
    rows.forEach((row, index) => {
      paying[row.key] = dates[index] ?? null
    })
    if ((rows.length > 1 || freed.length > 0) && (answer?.asked ?? 0) < rows.length) {
      toAsk.push({ key, definitionId, count: rows.length, freed })
    }
  }
  const asking = toAsk.map((question) => `${question.key}:${question.count}`).join('|')
  useEffect(() => {
    const token = localStorage.getItem(TOKEN_KEY) ?? ''
    for (const { key, definitionId, count, freed } of toAsk) {
      if (linkSide === null) continue
      linkSide.api
        .fetchNextUnpaidOccurrences(token, definitionId, count, freed)
        .then((dates) =>
          setNextUnpaid((answers) =>
            (answers[key]?.asked ?? 0) < count
              ? { ...answers, [key]: { asked: count, dates } }
              : answers,
          ),
        )
        // The row then names no date; the Save still pays the right one.
        .catch(() => {})
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `asking` is the questions as a value
  }, [asking])
  const selectedWallet = wallets.find((w) => w.id === walletId)
  // The tolerant Amount Input parser (ADR-0029) is the only amount reader
  // here — Number.parseFloat would read a typed "1.000,45" as 1. The
  // balance previews and the Submit payload both derive from this one
  // parsed value (0 pre-validation, so an empty field has no preview).
  const amountValue = parseAmount(amount) ?? 0
  const hasAmount = amountValue > 0
  // The Wallet's current Balance includes the Transaction being edited, so the
  // projection removes its old contribution before adding the new amount
  // (issue #24); null when creating. Safe because Wallet and type are locked
  // while editing.
  const editedAmount = isEditing && editing !== null ? editing.amount : null

  const singleWalletProjection = useMemo(() => {
    if (type === 'transfer' || selectedWallet === undefined || !hasAmount) return null
    return projectBalance({
      currentBalance: selectedWallet.balance,
      type,
      newAmount: amountValue,
      editedAmount,
    })
  }, [type, selectedWallet, hasAmount, amountValue, editedAmount])

  const transferProjection = useMemo(() => {
    if (
      type !== 'transfer' ||
      sourceWallet === undefined ||
      destinationWallet === undefined ||
      !hasAmount
    ) {
      return null
    }
    return projectTransfer({
      sourceBalance: sourceWallet.balance,
      destinationBalance: destinationWallet.balance,
      newAmount: amountValue,
      editedAmount,
    })
  }, [type, sourceWallet, destinationWallet, hasAmount, amountValue, editedAmount])

  const cashAfter = isTransfer
    ? (transferProjection?.source.after ?? null)
    : (singleWalletProjection?.after ?? null)
  const willWarn =
    (isTransfer ? sourceWallet?.type === 'cash' : selectedWallet?.type === 'cash') &&
    cashAfter !== null &&
    cashAfter < 0



  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    // Submit-and-validate (ADR-0029): judge the draft first. Any Field
    // Error reveals inline under its field, and the submit ends here —
    // nothing reaches the API. A valid draft clears the errors (they
    // refresh only on this next Save attempt) and proceeds exactly as
    // before.
    // The pure validator returns message ids (issue #117); translate them
    // here so the Field Errors render in the Account Locale.
    const fieldErrorsRaw = validate({
      type,
      amount,
      date,
      walletId,
      selectedWalletType: selectedWallet?.type,
      sourceWalletId,
      destinationWalletId,
    })
    const fieldErrors = Object.fromEntries(
      Object.entries(fieldErrorsRaw).map(([field, id]) => [
        field,
        formatMessage({ id }),
      ]),
    )
    if (Object.keys(fieldErrors).length > 0) {
      setErrors(fieldErrors)
      return
    }
    setErrors({})
    setSubmitting(true)
    setError(null)
    try {
      const token = localStorage.getItem(TOKEN_KEY) ?? ''
      const finalLocation = location
      // The tolerant Amount Input (ADR-0029) sends the canonical cents
      // value — "17,5" and "1.000,45" reach the API as "17.50" and
      // "1000.45" — the backend's Decimal would reject the comma or the
      // groups.
      const canonicalAmount = amountValue.toFixed(2)
      // The complete list the Transaction should end with (ADR-0041): a
      // saved link by its id — its pin is kept — a picked definition as a
      // new link, in row order. Empty rows are not links.
      const links: RecurringLinkInput[] =
        linkKind === null
          ? []
          : linkRows.flatMap((row): RecurringLinkInput[] =>
              row.linkId !== null
                ? [{ linkId: row.linkId }]
                : row.definitionId !== null
                  ? [{ definitionId: row.definitionId }]
                  : [],
            )
      const input: TransactionInput = isTransfer
        ? {
            type: 'transfer',
            amount: canonicalAmount,
            date,
            sourceWalletId: sourceWalletId as number,
            destinationWalletId: destinationWalletId as number,
            links,
            description,
            ...latLngToWire(finalLocation),
            ...placeToWire(place),
          }
        : {
            type,
            amount: canonicalAmount,
            date,
            walletId: walletId as number,
            categoryId,
            links,
            description,
            ...latLngToWire(finalLocation),
            ...placeToWire(place),
          }
      // The caller-supplied save (issue #124, ADR-0036) takes the
      // validated payload in place of both endpoints — a Draft
      // Transaction's Save goes through Approve this way.
      const saved =
        save !== undefined
          ? await save(input)
          : isEditing && editing !== null
          ? await updateTransaction(token, editing.id, {
              amount: canonicalAmount,
              date,
              description,
              ...(isTransfer ? {} : { categoryId }),
              // The links ride the PATCH only when the list changed — a
              // new link, or a saved one removed: absent means "keep the
              // stored links and their pins", so a date-only edit never
              // moves a paid Occurrence (ADR-0041).
              ...(links.some((link) => 'definitionId' in link) ||
              links.length !== editing.links.length
                ? { links }
                : {}),
              ...latLngToWire(location),
              // The Place follows the location: values set it, null clears it
              // (ADR-0005), so a re-pick by tap or GPS reaches the API.
              ...placeToWire(place),
            })
          : await createTransaction(token, input)
      onSaved(saved)
    } catch (err) {
      // A link the server refuses (ADR-0041) is said at the link rows, in
      // the user's Language (ADR-0029); nothing was saved in part.
      const code = (err as { code?: unknown } | null)?.code
      if (typeof code === 'string' && LINK_RULES.has(code)) {
        setErrors({
          links: ruleErrorMessage(intl, err, formatMessage({ id: 'txForm.links.refused' })),
        })
        return
      }
      setError(
        err instanceof ApiError
          ? apiErrorMessage(
              err,
              formatMessage({ id: 'txForm.error.conflict' }),
              isEditing
                ? formatMessage({ id: 'txForm.error.save' })
                : formatMessage({ id: 'txForm.error.create' }),
            )
          : formatMessage({ id: 'txForm.error.generic' }),
      )
    } finally {
      setSubmitting(false)
    }
  }

  const handleDelete = async () => {
    if (editing === null) {
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      const token = localStorage.getItem(TOKEN_KEY) ?? ''
      await deleteTransaction(token, editing.id)
      onDeleted(editing)
    } catch (err) {
      setError(
        err instanceof ApiError
          ? apiErrorMessage(
              err,
              formatMessage({ id: 'txForm.error.conflict' }),
              formatMessage({ id: 'txForm.error.delete' }),
            )
          : formatMessage({ id: 'txForm.error.generic' }),
      )
      setSubmitting(false)
    }
  }

  const pickFromGps = async () => {
    setGpsError(null)
    setLocating(true)
    try {
      const position = await getGpsPosition()
      if (position !== null) {
        setLocation(position)
        // A GPS pick is coordinates-only and clears any stored Place
        // (ADR-0005): the name must always match the coordinates.
        setPlace(null)
        setShowingPicker(false)
      } else {
        // Denied, timed out, or unavailable: say so instead of failing
        // silently, with the map picker still one tap away (issue #35).
        setGpsError(formatMessage({ id: 'txForm.location.gpsError' }))
      }
    } finally {
      setLocating(false)
    }
  }

  const typeSelector = (
    <>
      <TypeSelector
        active={type}
        disabled={isEditing || fixedByMirror}
        onSelect={(picked) => {
          // Only an Expense is split: another type ends the split.
          if (picked !== 'expense') setSharedExpense(false)
          setType(picked)
        }}
      />
      {offerSharedExpense && type === 'expense' && (
        <SplitSwitch checked={sharedExpense} onChange={setSharedExpense} />
      )}
    </>
  )

  if (sharedExpense && onSharedExpenseSaved !== undefined) {
    return (
      <SharedExpenseForm
        typeSelector={typeSelector}
        wallets={wallets}
        categories={categories}
        amount={amount}
        onAmountChange={setAmount}
        date={date}
        onDateChange={setDate}
        description={description}
        onDescriptionChange={setDescription}
        defaultWalletId={walletId}
        recentContactIds={recentContactIds}
        onSaved={onSharedExpenseSaved}
        onCancel={onCancel}
      />
    )
  }

  return (
    // noValidate (ADR-0029): the browser's native bubbles never appear;
    // the Field Errors are the only validation voice.
    <form
      onSubmit={handleSubmit}
      noValidate
      className="mt-3 space-y-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"
    >
      <h3 className="font-medium text-slate-900">
        {formatMessage({ id: isEditing ? 'txForm.title.edit' : 'txForm.title.new' })}
      </h3>

      {typeSelector}

      <div className="grid grid-cols-2 gap-3">
        <div>
          <label htmlFor="tx-amount" className="block text-sm font-medium text-slate-700">
            {formatMessage({ id: 'txForm.amount' })}
          </label>
          {/* The browser-owned type="number" is what swallowed "17.5" in
          comma-locales (ADR-0029): parsing is ours now — a tolerant text
          field read by parseAmount, with the Error's aria wiring. */}
          <input
            id="tx-amount"
            type="text"
            inputMode="decimal"
            required
            disabled={fixedByMirror}
            value={amount}
            onChange={(event) => setAmount(event.target.value)}
            placeholder={formatMessage({ id: 'txForm.amountPlaceholder' })}
            {...fieldErrorProps('amount', errors)}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none"
          />
          <FieldError field="amount" errors={errors} />
        </div>
        <div>
          <label htmlFor="tx-date" className="block text-sm font-medium text-slate-700">
            {formatMessage({ id: 'txForm.date' })}
          </label>
          <input
            id="tx-date"
            type="date"
            required
            disabled={fixedByMirror}
            value={date}
            onChange={(event) => setDate(event.target.value)}
            {...fieldErrorProps('date', errors)}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-slate-900 focus:border-indigo-500 focus:outline-none"
          />
          <FieldError field="date" errors={errors} />
        </div>
      </div>

      {isTransfer ? (
        <TransferWalletFields
          wallets={assignableWallets}
          sourceWalletId={sourceWalletId}
          destinationWalletId={destinationWalletId}
          disabled={isEditing || fixedByMirror}
          openLeg={isEditing ? null : mirrorOwnLeg}
          onSourceChange={setSourceWalletId}
          onDestinationChange={setDestinationWalletId}
          onAdd={(target) => onAddWallet(target, type)}
          errors={errors}
        />
      ) : (
        <WalletField
          wallets={assignableWallets}
          type={type}
          value={walletId}
          disabled={isEditing || fixedByMirror}
          onChange={setWalletId}
          onAdd={() => onAddWallet('wallet', type)}
          errors={errors}
        />
      )}

      {isTransfer ? (
        sourceWallet !== undefined &&
        destinationWallet !== undefined &&
        transferProjection !== null ? (
          <TransferBalancePreview
            source={sourceWallet}
            destination={destinationWallet}
            projection={transferProjection}
            willWarn={willWarn}
          />
        ) : null
      ) : selectedWallet !== undefined && singleWalletProjection !== null ? (
        <WalletBalancePreview
          wallet={selectedWallet}
          before={singleWalletProjection.before}
          after={singleWalletProjection.after}
          willWarn={willWarn}
        />
      ) : null}

      {isTransfer ? (
        <p className="text-xs text-slate-500">{formatMessage({ id: 'txForm.transferNoCategory' })}</p>
      ) : (
        <CategoryField
          categories={categories}
          type={type}
          value={categoryId}
          onChange={setCategoryId}
          onAdd={() => onAddCategory(type)}
        />
      )}

      {/* The Recurring links (ADR-0041): an Expense's and an Income's
      rows, and a Transfer's while its pair qualifies (ADR-0027) — money
      out to a Contact Wallet pays Recurring Costs, money in from one
      receives Recurring Incomes. */}
      {linkKind !== null && linkSide !== null && (
        <RecurringLinksField
          kind={linkKind}
          definitions={linkSide.definitions}
          rows={linkRows}
          paying={paying}
          onPick={(key, definitionId) => {
            setLinkRows((rows) =>
              rows.map((row) => (row.key === key ? { ...row, definitionId } : row)),
            )
            if (definitionId !== null) {
              setLinksRemovedByFlip(0)
            }
          }}
          onRemove={(key) =>
            setLinkRows((rows) => {
              const left = rows.filter((row) => row.key !== key)
              return left.length > 0 ? left : [newRow()]
            })
          }
          onAddRow={() => setLinkRows((rows) => [...rows, newRow()])}
          onAddDefinition={(key) => {
            rowAwaitingDefinition.current = key
            linkSide.onAdd()
          }}
          errors={errors}
        />
      )}
      {/* Shown where the rows were even when the Transfer now carries
      no link at all. */}
      {linksRemovedByFlip > 0 && (
        <p role="status" className="text-sm text-amber-700">
          {formatMessage({ id: 'txForm.links.removedByKind' }, { count: linksRemovedByFlip })}
        </p>
      )}

      <div>
        <label htmlFor="tx-description" className="block text-sm font-medium text-slate-700">
          {formatMessage({ id: 'txForm.description' })}
        </label>
        <textarea
          ref={descriptionField}
          id="tx-description"
          rows={descriptionRows}
          maxLength={500}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          placeholder={formatMessage({ id: 'txForm.descriptionPlaceholder' })}
          className="mt-1 w-full resize-none rounded-lg border border-slate-300 px-3 py-2 text-slate-900 placeholder-slate-400 focus:border-indigo-500 focus:outline-none"
        />
      </div>

      <div>
        <span className="block text-sm font-medium text-slate-700">{formatMessage({ id: 'txForm.location' })}</span>
        {location !== null ? (
          <div className="mt-1 flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 px-3 py-2">
            <span className="text-sm text-slate-700">
              📍 {place !== null ? place.name : formatLocation(location)}
            </span>
            <a
              href={mapLink(location, place)}
              target="_blank"
              rel="noreferrer"
              className="text-sm font-medium text-indigo-600"
            >
              {formatMessage({ id: 'txForm.location.openMaps' })}
            </a>
            <button
              type="button"
              onClick={() => {
                setLocation(null)
                // Removing the location removes its Place with it (ADR-0005):
                // a Place never survives without coordinates.
                setPlace(null)
                setGpsError(null)
                setShowingPicker(false)
              }}
              className="rounded px-2 py-1 text-sm font-medium text-red-600 hover:bg-red-50 hover:text-red-700 active:bg-red-100"
            >
              {formatMessage({ id: 'txForm.location.remove' })}
            </button>
          </div>
        ) : (
          <p className="mt-1 text-xs text-slate-500">{formatMessage({ id: 'txForm.location.none' })}</p>
        )}
        {showingPicker ? (
          <div className="mt-2 space-y-2">
            <MapPicker
              position={location}
              onPick={(picked, pickedPlace) => {
                setLocation(picked)
                // A pick that carries a Place sets it; a coordinates-only
                // pick (bare-map/Leaflet tap, GPS, failed lookup) clears it.
                setPlace(pickedPlace ?? null)
                setShowingPicker(false)
                setGpsError(null)
              }}
              onLookingUpChange={setLookingUpForPlace}
            />
            <button
              type="button"
              onClick={() => setShowingPicker(false)}
              className="w-full rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100 active:bg-slate-200"
            >
              {formatMessage({ id: 'txForm.location.cancel' })}
            </button>
          </div>
        ) : (
          <>
            <div className="mt-2 flex gap-3">
              <button
                type="button"
                onClick={() => setShowingPicker(true)}
                className="flex-1 rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100 active:bg-slate-200"
              >
                {formatMessage({ id: location !== null ? 'txForm.location.change' : 'txForm.location.add' })}
              </button>
              <button
                type="button"
                onClick={pickFromGps}
                disabled={locating}
                className="flex-1 rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100 active:bg-slate-200 disabled:opacity-60"
              >
                {locating ? (
                  <span className="inline-flex items-center gap-2">
                    <span
                      aria-hidden="true"
                      className="h-3 w-3 animate-spin rounded-full border-2 border-slate-500 border-t-transparent"
                    />
                    {formatMessage({ id: 'txForm.location.locating' })}
                  </span>
                ) : (
                  formatMessage({ id: 'txForm.location.useGps' })
                )}
              </button>
            </div>
            {gpsError !== null && <FormError className="mt-2 text-xs text-red-600">{gpsError}</FormError>}
          </>
        )}
      </div>

      {error !== null && <FormError>{error}</FormError>}

      <div className="flex gap-3">
        {/* Submit-and-validate (ADR-0029): disabled only while work is
        actually in flight (saving, GPS locating, Place lookup) — never
        because the draft is invalid. An invalid draft reveals Field
        Errors instead of a dead button. */}
        <button
          type="submit"
          disabled={submitting || locating || lookingUpForPlace}
          className="flex-1 rounded-lg bg-indigo-600 px-4 py-2 font-medium text-white disabled:opacity-60"
        >
          {submitting
            ? formatMessage({ id: 'txForm.saving' })
            : isEditing
              ? formatMessage({ id: 'txForm.save' })
              : formatMessage({ id: 'txForm.saveTransaction' })}
        </button>
        <button
          type="button"
          onClick={onCancel}
          disabled={submitting}
          className="rounded-lg border border-slate-300 px-4 py-2 font-medium text-slate-600"
        >
          {formatMessage({ id: 'txForm.cancel' })}
        </button>
      </div>

      {isEditing && (
        <button
          type="button"
          onClick={handleDelete}
          disabled={submitting}
          className="w-full rounded-lg border border-red-200 px-4 py-2 text-sm font-medium text-red-600 hover:border-red-300 hover:bg-red-50"
        >
          {submitting
            ? formatMessage({ id: 'txForm.deleting' })
            : formatMessage({ id: 'txForm.delete' })}
        </button>
      )}
    </form>
  )
}
