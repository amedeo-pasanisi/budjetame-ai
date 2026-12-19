/** Tests for the UndoToastStack component (ADR-0031; every deletable kind
 * since ADR-0034).
 *
 * Uses fake timers for the countdown and display helpers (queryByText,
 * getByRole) to assert what the user sees. The component seam is the
 * props: stack, onUndo, onDismiss — no API mocking needed.
 *
 * The last block drives the toast through the provider that owns the stack
 * (issue #170): there the Undo button reaches the api, so the barrel is
 * mocked for it — the four undo calls the provider knows. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, screen, waitFor } from "@testing-library/react"
import { renderWithIntl } from "./test/renderWithIntl"
import { ApiError, undoTransaction } from './api'
import type { RecurringDefinition, RecurringLink, Transaction, Wallet } from './api'
import { useUndo } from './undoContext'
import { UndoProvider } from './UndoProvider'
import { entryKey } from './undoStack'
import { UndoToastStack, type UndoEntry } from './UndoToastStack'

vi.mock('./api', () => {
  class ApiError extends Error {
    status: number
    detail: unknown
    code?: string
    params?: Record<string, string>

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
  return {
    ApiError,
    TOKEN_KEY: 'budjetame.token',
    undoTransaction: vi.fn(),
    undoWalletDelete: vi.fn(),
    undoRecurringCostDelete: vi.fn(),
    undoRecurringIncomeDelete: vi.fn(),
  }
})

const undoTransactionMock = vi.mocked(undoTransaction)

const baseTransaction: Transaction = {
  id: 1,
  type: 'expense',
  amount: '10.00',
  date: '2026-08-01',
  wallet_id: 1,
  source_wallet_id: null,
  destination_wallet_id: null,
  category_id: null,
  links: [],
  description: 'Test',
  latitude: null,
  longitude: null,
  place_name: null,
  place_id: null,
  warning: false,
  created_at: '2026-08-01T10:00:00Z',
}

const wallet: Wallet = {
  id: 1,
  name: 'Revolut',
  type: 'checking',
  balance: '0.00',
  frozen: true,
  created_at: '2026-08-01T10:00:00Z',
}

const definition: RecurringDefinition = {
  id: 1,
  name: 'Rent',
  amount: '850.00',
  interval_value: 1,
  interval_unit: 'months',
  start_date: '2026-09-01',
  next_due_date: null,
  next_unpaid_occurrence_date: null,
  backlog_count: 0,
  frozen: true,
  freeze_date: '2026-11-01',
  created_at: '2026-08-01T10:00:00Z',
}

const t1 = { ...baseTransaction, id: 1, description: 'Coffee' }
const t2 = { ...baseTransaction, id: 2, description: 'Lunch' }
const t3 = { ...baseTransaction, id: 3, description: 'Dinner' }

const entry = (transaction: Transaction, createdAt: number): UndoEntry => ({
  kind: 'transaction',
  entity: transaction,
  label: transaction.description,
  createdAt,
})

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('UndoToastStack', () => {
  it('renders nothing when the stack is empty', () => {
    renderWithIntl(
      <UndoToastStack
        stack={[]}
        onUndo={vi.fn()}
        onDismiss={vi.fn()}
      />,
    )

    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('renders a toast for each entry, newest first', () => {
    const stack: UndoEntry[] = [entry(t2, Date.now() + 10000), entry(t1, Date.now())]
    renderWithIntl(
      <UndoToastStack
        stack={stack}
        onUndo={vi.fn()}
        onDismiss={vi.fn()}
      />,
    )

    const statuses = screen.getAllByRole('status')
    expect(statuses).toHaveLength(2)
    // Newest first in the DOM (flex-col-reverse in the container)
    expect(statuses[1]).toHaveTextContent(/Coffee/)
    expect(statuses[0]).toHaveTextContent(/Lunch/)
  })

  it('shows the transaction description in the toast', () => {
    renderWithIntl(
      <UndoToastStack
        stack={[entry(t1, Date.now())]}
        onUndo={vi.fn()}
        onDismiss={vi.fn()}
      />,
    )

    expect(screen.getByRole('status')).toHaveTextContent('Transaction deleted · Coffee')
  })

  it('names the kind and the name on Wallet and Recurring toasts (ADR-0034)', () => {
    const now = Date.now()
    const stack: UndoEntry[] = [
      { kind: 'recurring-income', entity: definition, label: 'Rent', createdAt: now },
      { kind: 'recurring-cost', entity: definition, label: 'Rent', createdAt: now },
      { kind: 'wallet', entity: wallet, label: 'Revolut', createdAt: now },
    ]
    renderWithIntl(
      <UndoToastStack stack={stack} onUndo={vi.fn()} onDismiss={vi.fn()} />,
    )

    const statuses = screen.getAllByRole('status')
    expect(statuses[0]).toHaveTextContent('Recurring income deleted · Rent')
    expect(statuses[1]).toHaveTextContent('Recurring cost deleted · Rent')
    expect(statuses[2]).toHaveTextContent('Wallet deleted · Revolut')
  })

  it('reads the headlines in Italian', () => {
    const now = Date.now()
    const stack: UndoEntry[] = [
      { kind: 'recurring-cost', entity: definition, label: 'Affitto', createdAt: now },
      { kind: 'wallet', entity: wallet, label: 'Revolut', createdAt: now },
      entry({ ...t1, description: 'Caffè' }, now),
    ]
    renderWithIntl(
      <UndoToastStack stack={stack} onUndo={vi.fn()} onDismiss={vi.fn()} />,
      { locale: 'it' },
    )

    const statuses = screen.getAllByRole('status')
    expect(statuses[0]).toHaveTextContent('Uscita ricorrente eliminata · Affitto')
    expect(statuses[1]).toHaveTextContent('Portafoglio eliminato · Revolut')
    expect(statuses[2]).toHaveTextContent('Transazione eliminata · Caffè')
    expect(screen.getAllByRole('button', { name: 'Annulla' })).toHaveLength(3)
  })

  it('shows a 10-second countdown that decreases over time', () => {
    renderWithIntl(
      <UndoToastStack
        stack={[entry(t1, Date.now())]}
        onUndo={vi.fn()}
        onDismiss={vi.fn()}
      />,
    )

    // Initial countdown: 10s
    expect(screen.getByText('10s')).toBeInTheDocument()

    // Advance 3 seconds
    act(() => { vi.advanceTimersByTime(3000) })
    expect(screen.getByText('7s')).toBeInTheDocument()

    // Advance another 4 seconds
    act(() => { vi.advanceTimersByTime(4000) })
    expect(screen.getByText('3s')).toBeInTheDocument()
  })

  it('calls onDismiss with the entry key when the countdown reaches 0', () => {
    const onDismiss = vi.fn()
    const stack = [entry(t1, Date.now())]
    renderWithIntl(
      <UndoToastStack
        stack={stack}
        onUndo={vi.fn()}
        onDismiss={onDismiss}
      />,
    )

    // Advance 10 seconds past the window
    act(() => { vi.advanceTimersByTime(11000) })

    expect(onDismiss).toHaveBeenCalledWith(entryKey(stack[0]))
  })

  it('calls onUndo when the Undo button is tapped', () => {
    const onUndo = vi.fn()
    const stack = [entry(t1, Date.now())]
    renderWithIntl(
      <UndoToastStack
        stack={stack}
        onUndo={onUndo}
        onDismiss={vi.fn()}
      />,
    )

    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))

    expect(onUndo).toHaveBeenCalledWith(stack[0])
  })

  it('calls onDismiss with the entry key when the ✕ button is tapped', () => {
    const onDismiss = vi.fn()
    const stack = [entry(t1, Date.now())]
    renderWithIntl(
      <UndoToastStack
        stack={stack}
        onUndo={vi.fn()}
        onDismiss={onDismiss}
      />,
    )

    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }))

    expect(onDismiss).toHaveBeenCalledWith('transaction:1')
  })

  it('renders up to 3 toasts (newest first)', () => {
    const now = Date.now()
    const stack: UndoEntry[] = [entry(t3, now + 30000), entry(t2, now + 20000), entry(t1, now)]
    renderWithIntl(
      <UndoToastStack
        stack={stack}
        onUndo={vi.fn()}
        onDismiss={vi.fn()}
      />,
    )

    const statuses = screen.getAllByRole('status')
    expect(statuses).toHaveLength(3)
  })

  it('shows the last undo failure above the toasts until dismissed, even with an empty stack', () => {
    const onDismissError = vi.fn()
    renderWithIntl(
      <UndoToastStack
        stack={[]}
        onUndo={vi.fn()}
        onDismiss={vi.fn()}
        error="Undo failed: a Wallet with this name now exists"
        onDismissError={onDismissError}
      />,
    )

    expect(screen.getByRole('alert')).toHaveTextContent(
      'Undo failed: a Wallet with this name now exists',
    )
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss undo error' }))
    expect(onDismissError).toHaveBeenCalled()
  })
})

describe('Undo of a Transaction that paid several Occurrences (issue #170)', () => {
  // One Transfer from a contact that settled two bills, one of them for
  // two months: three links, two definitions.
  const links: RecurringLink[] = [
    { id: 31, kind: 'income', definition_id: 4, occurrence_date: '2026-07-01' },
    { id: 32, kind: 'income', definition_id: 9, occurrence_date: '2026-07-15' },
    { id: 33, kind: 'income', definition_id: 4, occurrence_date: '2026-08-01' },
  ]
  const paid: Transaction = { ...baseTransaction, id: 7, description: 'Chiara', links }

  /** A screen as the provider sees one: it reports a delete, and shows what
   * an Undo gave it back. */
  function Ledger() {
    const { pushDeleted, restored } = useUndo()
    return (
      <>
        <button onClick={() => pushDeleted({ kind: 'transaction', entity: paid })}>
          Delete
        </button>
        {restored?.kind === 'transaction' && (
          <p>
            Back:{' '}
            {restored.entity.links
              .map((link) => `${link.definition_id}@${link.occurrence_date}`)
              .join(' ')}
          </p>
        )}
      </>
    )
  }

  const deleteThenUndo = async (locale: 'en' | 'it', undo: string) => {
    renderWithIntl(
      <UndoProvider>
        <Ledger />
      </UndoProvider>,
      { locale },
    )
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    fireEvent.click(await screen.findByRole('button', { name: undo }))
  }

  beforeEach(() => {
    undoTransactionMock.mockReset()
  })

  it('Undo sends the Transaction back with every link, and the screen gets them all back', async () => {
    // The server answers with new link ids on the same Occurrences.
    undoTransactionMock.mockResolvedValue({
      ...paid,
      links: links.map((link) => ({ ...link, id: link.id + 100 })),
    })

    await deleteThenUndo('en', 'Undo')

    await waitFor(() => expect(undoTransactionMock).toHaveBeenCalledTimes(1))
    expect(undoTransactionMock.mock.calls[0][1].links).toEqual(links)
    expect(await screen.findByText('Back: 4@2026-07-01 9@2026-07-15 4@2026-08-01')).toBeInTheDocument()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('says in the Language which Occurrence was paid meanwhile, and brings nothing back', async () => {
    undoTransactionMock.mockRejectedValue(
      new ApiError(
        'The Occurrence of 2026-07-15 of the recurring cost "Gas" was already paid',
        422,
        'The Occurrence of 2026-07-15 of the recurring cost "Gas" was already paid',
        'transaction.occurrence_paid',
        { name: 'Gas', date: '2026-07-15' },
      ),
    )

    await deleteThenUndo('it', 'Annulla')

    expect(await screen.findByRole('alert')).toHaveTextContent(
      "L'occorrenza del 2026-07-15 di «Gas» è già stata pagata da un'altra transazione.",
    )
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(screen.queryByText(/Back:/)).not.toBeInTheDocument()
  })

  it('still shows the message of a refusal that names no rule', async () => {
    undoTransactionMock.mockRejectedValue(new ApiError('Could not undo transaction', 500))

    await deleteThenUndo('en', 'Undo')

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not undo transaction')
  })
})

describe('Undo toast timing and announcements (WCAG 2.2.1, 4.1.3)', () => {
  /** A screen as the provider sees one: it reports a delete. */
  function Ledger() {
    const { pushDeleted } = useUndo()
    return (
      <button onClick={() => pushDeleted({ kind: 'transaction', entity: t1 })}>Delete</button>
    )
  }

  const deleteOne = async () => {
    renderWithIntl(
      <UndoProvider>
        <Ledger />
      </UndoProvider>,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    return await screen.findByRole('status')
  }

  it('keeps the countdown out of the live region and names the stack as a region', async () => {
    const toast = await deleteOne()

    expect(screen.getByText('10s')).toHaveAttribute('aria-hidden', 'true')
    expect(screen.getByRole('region', { name: 'Undo opportunities' })).toContainElement(toast)
  })

  it('does not expire while the pointer is over the toast, and resumes with the time it had left', async () => {
    const toast = await deleteOne()
    act(() => { vi.advanceTimersByTime(3000) })
    expect(screen.getByText('7s')).toBeInTheDocument()

    fireEvent.mouseEnter(toast)
    act(() => { vi.advanceTimersByTime(30000) })

    expect(screen.getByRole('status')).toHaveTextContent('Transaction deleted · Coffee')
    expect(screen.getByText('7s')).toBeInTheDocument()

    fireEvent.mouseLeave(toast)
    act(() => { vi.advanceTimersByTime(5000) })
    expect(screen.getByText('2s')).toBeInTheDocument()

    act(() => { vi.advanceTimersByTime(4000) })
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('does not expire while the focus is inside the toast, moving between its buttons included', async () => {
    await deleteOne()
    const undo = screen.getByRole('button', { name: 'Undo' })
    const dismiss = screen.getByRole('button', { name: 'Dismiss' })

    act(() => undo.focus())
    act(() => { vi.advanceTimersByTime(20000) })
    act(() => dismiss.focus())
    act(() => { vi.advanceTimersByTime(20000) })

    expect(screen.getByRole('status')).toBeInTheDocument()
    expect(screen.getByText('10s')).toBeInTheDocument()

    act(() => dismiss.blur())
    act(() => { vi.advanceTimersByTime(12000) })
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('stays paused under the pointer after the focus leaves', async () => {
    const toast = await deleteOne()
    const undo = screen.getByRole('button', { name: 'Undo' })

    fireEvent.mouseEnter(toast)
    act(() => undo.focus())
    act(() => undo.blur())
    act(() => { vi.advanceTimersByTime(30000) })

    expect(screen.getByRole('status')).toBeInTheDocument()
  })
})
