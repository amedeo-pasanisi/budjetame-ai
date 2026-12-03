import { useEffect, useMemo, useState } from 'react'
import { useIntl } from 'react-intl'

import type { LedgerFilterRequest } from './App'
import {
  TOKEN_KEY,
  fetchWallets,
  formatSignedEuros,
  unfreezeWallet,
  type Wallet,
  type WalletType,
} from './api'
import { bumpDataVersion, useDataVersion } from './api/dataVersion'
import { GroupScreen } from './GroupScreen'
import { GroupsSection } from './GroupsSection'
import { useUndo } from './undoContext'
import { WalletModal } from './WalletModal'

/** The message ids for each Wallet type (issue #117): the row subtitle keeps
 * the singular label, the section header the plural. */
const TYPE_MESSAGE_IDS: Record<WalletType, string> = {
  checking: 'wallets.type.checking',
  credit_card: 'wallets.type.creditCard',
  cash: 'wallets.type.cash',
  contact: 'wallets.type.contact',
}

// Section headers are plural, like the Categories tab's Expenses/Incomes;
// "Cash" has no English plural. Row subtitles keep the singular labels above.
const SECTION_MESSAGE_IDS: Record<WalletType, string> = {
  contact: 'wallets.section.contacts',
  checking: 'wallets.section.checking',
  credit_card: 'wallets.section.creditCards',
  cash: 'wallets.section.cash',
}

// Fixed order: Contacts first, so who owes me / whom do I owe is answered the
// moment the tab opens (issue #47).
const SECTION_TYPES: WalletType[] = ['contact', 'checking', 'credit_card', 'cash']

/** The tail of a row's subtitle naming the Groups the Wallet's person is
 * in (issue #140, ADR-0038: a Member is a Contact Wallet) — " · Sardinia,
 * Flat", or nothing for a Wallet that is nobody's Member. Group names are
 * the users' own words: nothing here is translated. */
function groupsSuffix(wallet: Wallet): string {
  const groups = wallet.groups ?? []
  return groups.length === 0 ? '' : ` · ${groups.map((group) => group.name).join(', ')}`
}

/** The modal's draft: create (no Wallet) or edit (a Wallet). Null means the
 * modal is closed. Create and edit share the one modal, like the
 * Categories tab (issue #49). */
type ModalDraft = { kind: 'create' } | { kind: 'edit'; wallet: Wallet }

/** The Wallets tab: the list is four sections — Contacts, Checking Accounts,
 * Credit Cards, Cash — each sorted A→Z case-insensitively, plus a collapsed
 * Frozen Wallets list. Creating and editing (rename, freeze) happen in a
 * modal (issue #49); the New wallet button lives in the page header row
 * like the Transactions tab.
 *
 * Row structure (issue #93): a row is a main tap surface with sibling
 * trailing buttons inside one card — nested buttons are illegal. The tap
 * surface (content + balance, on active AND frozen rows) sends the ledger
 * jump (issue #90): the shell opens the Transactions tab pre-filtered to
 * that Wallet, and a frozen Wallet arrives with the read-only banner
 * already showing. The trailing buttons are the row's actions: ✎ Edit
 * opens the edit modal (rename/freeze — renaming works on frozen rows
 * too), and frozen rows add one-tap Unfreeze; the old whole-row edit and
 * whole-row unfreeze semantics moved here.
 *
 * Groups (issue #139) are a section of this screen, below the Wallets they
 * are made of, and a Group opens into its own page — rendered here in
 * place of the list, not as a tab. The Wallets stay loaded behind it, so
 * coming back is instant. */
export function WalletsScreen({
  requestLedgerFilter,
  initialGroupId = null,
}: {
  /** The Group whose page the screen opens on (issue #140): the one just
   * joined through an invitation link. Read once, at mount. */
  initialGroupId?: number | null
  /** Send a ledger jump (issue #90): open the Transactions tab with the
   * ledger pre-filtered to one Wallet. Fired by the whole-row tap surface
   * (issue #93). */
  requestLedgerFilter?: (request: LedgerFilterRequest) => void
}) {
  const { formatMessage } = useIntl()
  const token = localStorage.getItem(TOKEN_KEY) ?? ''
  const [wallets, setWallets] = useState<Wallet[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [modal, setModal] = useState<ModalDraft | null>(null)
  const [frozenExpanded, setFrozenExpanded] = useState(false)
  const [unfreezeError, setUnfreezeError] = useState<string | null>(null)
  // The Group whose page is showing in place of the list (issue #139).
  const [openGroupId, setOpenGroupId] = useState<number | null>(initialGroupId)
  // The cache clock (ADR-0022): a write anywhere re-fetches this list in
  // the background, so the tab is never stale when switched back to.
  const dataVersion = useDataVersion()
  // The app-wide undo stack (ADR-0034): a deleted frozen Wallet goes in,
  // and the one an Undo brings back comes out, to reappear in the Frozen
  // Wallets list — same id, still frozen.
  const { pushDeleted, restored } = useUndo()

  useEffect(() => {
    let cancelled = false
    // Frozen Wallets come along for the collapsed Frozen Wallets list (#48).
    fetchWallets(token, true)
      .then((data) => {
        if (!cancelled) setWallets(data)
      })
      .catch(() => {
        if (!cancelled) setLoadError(formatMessage({ id: 'wallets.loadError' }))
      })
    return () => {
      cancelled = true
    }
  }, [token, dataVersion, formatMessage])

  // Create and edit share one save path: upsert the saved Wallet and close
  // the modal.
  const handleSaved = (wallet: Wallet) => {
    setWallets((current) => {
      if (current === null) {
        return [wallet]
      }
      return current.some((existing) => existing.id === wallet.id)
        ? current.map((existing) => (existing.id === wallet.id ? wallet : existing))
        : [...current, wallet]
    })
    setModal(null)
  }

  const handleFrozen = (walletId: number) => {
    // The Wallet stays in state, flipping to frozen: it moves from its type
    // section into the Frozen Wallets list (issue #48).
    setWallets((current) =>
      current === null
        ? current
        : current.map((existing) =>
            existing.id === walletId ? { ...existing, frozen: true } : existing,
          ),
    )
    setModal(null)
  }

  const handleUnfrozen = async (wallet: Wallet) => {
    setUnfreezeError(null)
    try {
      const token = localStorage.getItem(TOKEN_KEY) ?? ''
      const unfrozen = await unfreezeWallet(token, wallet.id)
      setWallets((current) =>
        current === null
          ? current
          : current.map((existing) => (existing.id === unfrozen.id ? unfrozen : existing)),
      )
      setModal(null)
    } catch {
      setUnfreezeError(formatMessage({ id: 'wallets.unfreezeError' }))
    }
  }

  const handleUnfrozenFromModal = (wallet: Wallet) => {
    handleUnfrozen(wallet)
  }

  /** Delete (ADR-0034): the row leaves the list — the Frozen Wallets list
   * collapses away when it was the last — and the deleted row enters the
   * undo stack; its toast is the confirmation. */
  const handleDeleted = (deleted: Wallet) => {
    setWallets((current) =>
      current === null ? current : current.filter((existing) => existing.id !== deleted.id),
    )
    setModal(null)
    pushDeleted({ kind: 'wallet', entity: deleted })
  }

  // An Undo restored a Wallet (ADR-0034): upsert it, still frozen, so it
  // reappears in the Frozen Wallets list.
  useEffect(() => {
    if (restored?.kind !== 'wallet') return
    const wallet = restored.entity
    setWallets((current) => {
      if (current === null) return [wallet]
      return current.some((existing) => existing.id === wallet.id)
        ? current.map((existing) => (existing.id === wallet.id ? wallet : existing))
        : [...current, wallet]
    })
  }, [restored])

  // The sections are derived at render time: group by type in the fixed
  // order and sort A→Z case-insensitively, so a new or renamed Wallet lands
  // at the sorted position of its section (issue #47). Frozen Wallets live in
  // the separate Frozen Wallets list, never in the type sections (#48).
  const sections = useMemo(() => {
    if (wallets === null) {
      return null
    }
    return SECTION_TYPES.map((type) => ({
      type,
      label: formatMessage({ id: SECTION_MESSAGE_IDS[type] }),
      items: wallets
        .filter((wallet) => wallet.type === type && !wallet.frozen)
        .sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })),
    }))
  }, [wallets, formatMessage])

  // One flat A→Z list across types, matching the active sections' sort (#48).
  const frozenWallets = useMemo(() => {
    if (wallets === null) {
      return []
    }
    return wallets
      .filter((wallet) => wallet.frozen)
      .sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base' }))
  }, [wallets])

  if (openGroupId !== null) {
    return (
      <GroupScreen
        groupId={openGroupId}
        onBack={() => {
          setOpenGroupId(null)
          // Opening a Group can have given the Account Contact Wallets for
          // Members others added (issue #140) — a read that writes, so the
          // transport did not tick the cache clock (ADR-0022). Tick it
          // here: the list behind, and every mounted tab, re-fetch.
          bumpDataVersion()
        }}
      />
    )
  }

  return (
    <>
      <div className="flex items-center justify-between">
        <h2 className="font-semibold text-slate-900">{formatMessage({ id: 'wallets.title' })}</h2>
        <button
          type="button"
          onClick={() => setModal({ kind: 'create' })}
          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white"
        >
          {formatMessage({ id: 'wallets.newWallet' })}
        </button>
      </div>

      {loadError !== null && <p className="mb-4 mt-2 text-sm text-red-600">{loadError}</p>}

      {wallets === null ? (
        <p className="mt-3 text-sm text-slate-500">{formatMessage({ id: 'wallets.loading' })}</p>
      ) : wallets.length === 0 ? (
        <p className="mt-3 text-sm text-slate-500">
          {formatMessage({ id: 'wallets.empty' })}
        </p>
      ) : (
        sections
          ?.filter((section) => section.items.length > 0)
          .map((section) => (
            <section
              key={section.type}
              aria-labelledby={`wallets-${section.type}`}
              className="mt-5"
            >
              <h3
                id={`wallets-${section.type}`}
                className="text-sm font-medium text-slate-700"
              >
                {section.label}
              </h3>
              <ul className="mt-2 space-y-3">
                {section.items.map((wallet) => (
                  <li key={wallet.id}>
                    {/* A row is a tap surface plus sibling trailing buttons
                        (issue #93): the card holds the surface and the ✎
                        side by side — nested buttons are illegal. The whole
                        surface (content + balance) is the ledger jump. */}
                    <div className="flex items-center rounded-2xl border border-slate-200 bg-white shadow-sm">
                      <button
                        type="button"
                        onClick={() =>
                          requestLedgerFilter?.({ kind: 'wallet', id: wallet.id })
                        }
                        className="flex min-w-0 flex-1 items-center justify-between gap-3 py-3 pl-4 pr-2 text-left"
                      >
                        <span className="min-w-0">
                          <span className="block truncate font-medium text-slate-900">
                            {wallet.name}
                          </span>
                          <span className="block truncate text-xs text-slate-500">
                            {formatMessage({ id: TYPE_MESSAGE_IDS[wallet.type] })}
                            {groupsSuffix(wallet)}
                          </span>
                        </span>
                        <span className="shrink-0 font-semibold text-slate-900">
                          {formatSignedEuros(wallet.balance)}
                        </span>
                      </button>
                      <button
                        type="button"
                        aria-label={formatMessage({ id: 'wallets.editLabel' }, { name: wallet.name })}
                        onClick={() => setModal({ kind: 'edit', wallet })}
                        className="mr-1.5 grid h-9 w-9 shrink-0 place-items-center rounded-full text-lg text-slate-400 hover:text-slate-700"
                      >
                        ✎
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ))
      )}

      <GroupsSection onOpen={setOpenGroupId} />

      {frozenWallets.length > 0 && (
        <div className="mt-5">
          <button
            type="button"
            aria-expanded={frozenExpanded}
            onClick={() => setFrozenExpanded((open) => !open)}
            className="w-full rounded-2xl border border-dashed border-slate-300 bg-white px-4 py-3 text-sm font-medium text-slate-600"
          >
            {formatMessage({ id: 'wallets.frozen.header' }, { count: frozenWallets.length })}
          </button>
          {frozenExpanded && (
            <ul className="mt-2 space-y-3">
              {frozenWallets.map((wallet) => (
                <li key={wallet.id}>
                  {/* A frozen row is the same tap surface + trailing buttons
                      (issue #93): the surface jumps to the read-only ledger,
                      Unfreeze and ✎ Edit are its sibling actions. */}
                  <div className="flex items-center rounded-2xl border border-slate-200 bg-white shadow-sm">
                    <button
                      type="button"
                      onClick={() =>
                        requestLedgerFilter?.({ kind: 'wallet', id: wallet.id })
                      }
                      className="flex min-w-0 flex-1 items-center justify-between gap-3 py-3 pl-4 pr-2 text-left"
                    >
                      <span className="min-w-0">
                        <span className="block truncate font-medium text-slate-900">
                          {wallet.name}
                        </span>
                        <span className="block truncate text-xs text-slate-500">
                          {formatMessage({ id: TYPE_MESSAGE_IDS[wallet.type] })} ·{' '}
                          {formatMessage({ id: 'wallets.frozen.suffix' })}
                          {groupsSuffix(wallet)}
                        </span>
                      </span>
                      <span className="shrink-0 font-semibold text-slate-900">
                        {formatSignedEuros(wallet.balance)}
                      </span>
                    </button>
                    <button
                      type="button"
                      aria-label={formatMessage({ id: 'wallets.editLabel' }, { name: wallet.name })}
                      onClick={() => setModal({ kind: 'edit', wallet })}
                      className="mr-1.5 grid h-9 w-9 shrink-0 place-items-center rounded-full text-lg text-slate-400 hover:text-slate-700"
                    >
                      ✎
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
          {unfreezeError !== null && (
            <p className="mt-2 text-sm text-red-600">{unfreezeError}</p>
          )}
        </div>
      )}

      {modal !== null && (
        <WalletModal
          wallet={modal.kind === 'edit' ? modal.wallet : undefined}
          onSaved={handleSaved}
          onFrozen={handleFrozen}
          onUnfrozen={handleUnfrozenFromModal}
          onDeleted={handleDeleted}
          onClose={() => setModal(null)}
        />
      )}
    </>
  )
}
