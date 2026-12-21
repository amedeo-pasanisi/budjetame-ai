/** Recurring definitions screen (issues #56, #60; ADR-0033): one screen for
 * both sides of the Recurring tab — the whole suite runs once per side,
 * against that side's mocked API calls, catalog strings and Ledger jump
 * kind. The list groups the definitions into one section per Due Month
 * (#134), each row showing name, amount, interval, and the date of its
 * oldest Unpaid Occurrence — the one that places it; the Backlog
 * badge (issues #58, #62) rides on the API's derived state.
 *
 * Row structure (ADR-0026): like the Wallets rows (issue #93), a row is a
 * main tap surface plus a sibling ✎ button — never nested. The tap surface
 * opens the Transactions ledger pre-filtered to that definition (the shell's
 * requestLedgerFilter, issue #90); ✎ Edit opens the edit modal, where the
 * per-Occurrence Skip/Un-skip controls live — the card Skip/Un-skip button
 * is gone (ADR-0026), and the badge stays the only Backlog signal
 * (ADR-0025). Create, edit, and freeze live in a modal on this screen. The
 * API client is mocked; the real display helpers (interval text, euro
 * formatting) stay live.
 *
 * A frozen definition's modal offers Delete below Unfreeze (ADR-0034): one
 * tap deletes, the app-wide Undo toast is the confirmation, a refusal
 * shows the backend's message inline. The delete cases render the screen
 * inside the undo provider, as the shell does, since the toasts live
 * there. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'
import type { LedgerFilterRequest } from './App'
import { RecurringDefinitionsScreen } from './RecurringDefinitionsScreen'
import { UndoProvider } from './UndoProvider'
import type { RecurringDefinition } from './api'
import type { RecurringSide } from './recurringSide'

vi.mock('./api', async () => {
  const { formatEuros, formatSignedEuros } = await import('./api/format')
  class ApiError extends Error {
    status: number

    constructor(message: string, status: number) {
      super(message)
      this.status = status
    }
  }
  return {
    TOKEN_KEY: 'budjetame.token',
    ApiError,
    apiErrorMessage: (error: unknown, conflict: string, fallback: string) =>
      error instanceof ApiError
        ? error.status === 409
          ? conflict
          : fallback
        : fallback,
    formatEuros,
    formatSignedEuros,
    fetchRecurringCosts: vi.fn(),
    createRecurringCost: vi.fn(),
    updateRecurringCost: vi.fn(),
    freezeRecurringCost: vi.fn(),
    unfreezeRecurringCost: vi.fn(),
    deleteRecurringCost: vi.fn(),
    undoRecurringCostDelete: vi.fn(),
    fetchRecurringCostOccurrences: vi.fn(),
    setRecurringCostOccurrenceSkipped: vi.fn(),
    fetchRecurringIncomes: vi.fn(),
    createRecurringIncome: vi.fn(),
    updateRecurringIncome: vi.fn(),
    freezeRecurringIncome: vi.fn(),
    unfreezeRecurringIncome: vi.fn(),
    deleteRecurringIncome: vi.fn(),
    undoRecurringIncomeDelete: vi.fn(),
    fetchRecurringIncomeOccurrences: vi.fn(),
    setRecurringIncomeOccurrenceSkipped: vi.fn(),
    undoTransaction: vi.fn(),
    undoWalletDelete: vi.fn(),
  }
})

import {
  ApiError,
  createRecurringCost,
  createRecurringIncome,
  deleteRecurringCost,
  deleteRecurringIncome,
  fetchRecurringCostOccurrences,
  fetchRecurringCosts,
  fetchRecurringIncomeOccurrences,
  fetchRecurringIncomes,
  freezeRecurringCost,
  freezeRecurringIncome,
  undoRecurringCostDelete,
  undoRecurringIncomeDelete,
  updateRecurringCost,
  updateRecurringIncome,
} from './api'

const createdAt = '2026-08-19T10:00:00Z'

// Deliberately unsorted: the screen's one order is the oldest Unpaid
// Occurrence's date ascending, grouped into Due Month sections (#134).
const template = {
  frozen: false as const,
  created_at: createdAt,
}

const definitions: RecurringDefinition[] = [
  {
    ...template,
    id: 1,
    name: 'Rent',
    amount: '850.00',
    interval_value: 1,
    interval_unit: 'months',
    start_date: '2026-09-01',
    next_due_date: '2026-09-01',
    next_unpaid_occurrence_date: '2026-09-01',
    backlog_count: 0,
    freeze_date: null,
  },
  {
    ...template,
    id: 2,
    name: 'Coffee',
    amount: '2.50',
    interval_value: 5,
    interval_unit: 'days',
    start_date: '2026-09-01',
    next_due_date: '2026-08-20',
    next_unpaid_occurrence_date: '2026-08-20',
    backlog_count: 3,
    freeze_date: null,
  },
  {
    ...template,
    id: 3,
    name: 'Insurance',
    amount: '1200.00',
    interval_value: 1,
    interval_unit: 'years',
    start_date: '2026-09-01',
    next_due_date: '2026-12-01',
    next_unpaid_occurrence_date: '2026-12-01',
    backlog_count: 0,
    freeze_date: null,
  },
]

// The edit modal's Occurrences section rows (ADR-0026): the section loads
// its own per-definition read when an existing definition opens for editing.
const occurrences = [
  { date: '2026-08-24', skipped: false },
  { date: '2026-08-20', skipped: true },
  { date: '2026-08-19', skipped: false },
]

/** A freshly created definition, as the mocked create returns it. */
const created: RecurringDefinition = {
  id: 9,
  name: 'Gym',
  amount: '45.00',
  interval_value: 1,
  interval_unit: 'weeks',
  start_date: '2026-09-01',
  next_due_date: '2026-08-24',
  next_unpaid_occurrence_date: '2026-08-24',
  backlog_count: 1,
  freeze_date: null,
  frozen: false,
  created_at: createdAt,
}

/** The two sides of the Recurring tab as the suite sees them: the side the
 * screen takes, the noun its catalog strings carry, the Ledger jump kind
 * its rows send, and that side's mocked API calls. */
const SIDES = [
  {
    side: 'costs' as RecurringSide,
    noun: 'recurring cost',
    jumpKind: 'recurring-cost',
    fetchAll: vi.mocked(fetchRecurringCosts),
    create: vi.mocked(createRecurringCost),
    update: vi.mocked(updateRecurringCost),
    freeze: vi.mocked(freezeRecurringCost),
    remove: vi.mocked(deleteRecurringCost),
    undoRemove: vi.mocked(undoRecurringCostDelete),
    fetchOccurrences: vi.mocked(fetchRecurringCostOccurrences),
  },
  {
    side: 'incomes' as RecurringSide,
    noun: 'recurring income',
    jumpKind: 'recurring-income',
    fetchAll: vi.mocked(fetchRecurringIncomes),
    create: vi.mocked(createRecurringIncome),
    update: vi.mocked(updateRecurringIncome),
    freeze: vi.mocked(freezeRecurringIncome),
    remove: vi.mocked(deleteRecurringIncome),
    undoRemove: vi.mocked(undoRecurringIncomeDelete),
    fetchOccurrences: vi.mocked(fetchRecurringIncomeOccurrences),
  },
]

/** A row's main tap surface — the card's content button, told apart from
 * the ✎ sibling by its missing `Edit …` aria-label. */
function mainSurface(name: string): HTMLElement {
  const button = screen
    .getAllByRole('button')
    .find(
      (candidate) =>
        !(candidate.getAttribute('aria-label') ?? '').startsWith('Edit ') &&
        candidate.textContent?.includes(name),
    )
  expect(button, `main surface for ${name}`).toBeDefined()
  return button as HTMLElement
}

describe.each(SIDES)(
  'RecurringDefinitionsScreen · $side',
  ({ side, noun, jumpKind, fetchAll, create, update, freeze, remove, undoRemove, fetchOccurrences }) => {
    const newLabel = `New ${noun}`
    const editLabel = `Edit ${noun}`
    const createLabel = `Create ${noun}`

    const renderScreen = (requestLedgerFilter?: (request: LedgerFilterRequest) => void) =>
      renderWithIntl(
        <RecurringDefinitionsScreen side={side} requestLedgerFilter={requestLedgerFilter} />,
      )

    beforeEach(() => {
      fetchAll.mockResolvedValue(definitions)
      fetchOccurrences.mockResolvedValue(occurrences)
    })

    afterEach(() => {
      vi.clearAllMocks()
    })

    describe('rows', () => {
      it('renders every definition in order with name, amount, interval, and due date', async () => {
        renderScreen()
        await screen.findByText('Coffee')

        const rows = ['Coffee', 'Rent', 'Insurance'].map(mainSurface)
        // Each row shows the amount and the interval with the due date.
        const texts = rows.map((row) => row.textContent ?? '')
        expect(texts[0]).toContain('€2.50')
        expect(texts[0]).toContain('Every 5 days · due 2026-08-20')
        expect(texts[1]).toContain('€850.00')
        expect(texts[1]).toContain('Every month · due 2026-09-01')
        // Thousands are grouped on both sides: the live euro formatter.
        expect(texts[2]).toContain('€1,200.00')
        expect(texts[2]).toContain('Every year · due 2026-12-01')
      })

      it('groups the definitions into one section per Due Month, oldest first (#134)', async () => {
        renderScreen()
        await screen.findByText('Coffee')

        const headings = screen.getAllByRole('heading', { level: 3 })
        expect(headings.map((heading) => heading.textContent)).toEqual([
          'August 2026',
          'September 2026',
          'December 2026',
        ])
        const september = screen.getByRole('region', { name: 'September 2026' })
        expect(within(september).getByText('Rent')).toBeInTheDocument()
        expect(within(september).queryByText('Coffee')).not.toBeInTheDocument()
      })

      it('places a definition by its oldest Unpaid Occurrence, not its next due date (#134)', async () => {
        fetchAll.mockResolvedValue([
          ...definitions,
          // Paid ahead: September is covered, October is the first owed.
          {
            ...definitions[0],
            id: 5,
            name: 'Phone',
            next_due_date: '2026-09-10',
            next_unpaid_occurrence_date: '2026-10-10',
          },
          // Two months late: it sits once, under its oldest unpaid month.
          {
            ...definitions[0],
            id: 6,
            name: 'Gym',
            next_due_date: '2026-09-05',
            next_unpaid_occurrence_date: '2026-07-05',
            backlog_count: 2,
          },
        ])
        renderScreen()
        await screen.findByText('Coffee')

        expect(
          screen.getAllByRole('heading', { level: 3 }).map((heading) => heading.textContent),
        ).toEqual(['July 2026', 'August 2026', 'September 2026', 'October 2026', 'December 2026'])
        const july = screen.getByRole('region', { name: 'July 2026' })
        expect(within(july).getByText('Gym')).toBeInTheDocument()
        expect(screen.getAllByText('Gym')).toHaveLength(1)
        // The card shows the date that places it, and keeps its badge.
        expect(mainSurface('Gym').textContent).toContain('Every month · due 2026-07-05')
        expect(mainSurface('Gym').textContent).toContain('2 unpaid')
        const october = screen.getByRole('region', { name: 'October 2026' })
        expect(within(october).getByText('Phone')).toBeInTheDocument()
        expect(mainSurface('Phone').textContent).toContain('Every month · due 2026-10-10')
      })

      it('orders the rows inside a section by date, then by name (#134)', async () => {
        fetchAll.mockResolvedValue([
          { ...definitions[0], id: 7, name: 'Water', next_unpaid_occurrence_date: '2026-09-01' },
          { ...definitions[0], id: 8, name: 'Internet', next_unpaid_occurrence_date: '2026-09-20' },
          { ...definitions[0], id: 5, name: 'Phone', next_due_date: '2026-08-10', next_unpaid_occurrence_date: '2026-09-10' },
          ...definitions,
        ])
        renderScreen()
        await screen.findByText('Coffee')

        const september = screen.getByRole('region', { name: 'September 2026' })
        expect(
          within(september)
            .getAllByRole('listitem')
            .map((item) => item.textContent?.match(/^(Rent|Water|Phone|Internet)/)?.[0]),
        ).toEqual(['Rent', 'Water', 'Phone', 'Internet'])
      })

      it('names the sections and the due date in Italian under the it locale (#134)', async () => {
        renderWithIntl(<RecurringDefinitionsScreen side={side} />, { locale: 'it' })
        await screen.findByText('Coffee')

        expect(
          screen.getAllByRole('heading', { level: 3 }).map((heading) => heading.textContent),
        ).toEqual(['Agosto 2026', 'Settembre 2026', 'Dicembre 2026'])
        expect(screen.getByText(/· scadenza 2026-09-01$/)).toBeInTheDocument()
      })

      it('fetches the frozen definitions too, for the collapsed Frozen Recurring section', async () => {
        renderScreen()
        await screen.findByText('Coffee')

        expect(fetchAll).toHaveBeenCalledWith('', true)
      })

      it('keeps the empty state when there are no definitions', async () => {
        fetchAll.mockResolvedValue([])
        renderScreen()

        expect(
          await screen.findByText(`No ${noun}s yet. Add your first one to track what's due.`),
        ).toBeInTheDocument()
      })

      it('shows the load error when the list cannot be fetched', async () => {
        fetchAll.mockRejectedValue(new Error('down'))
        renderScreen()

        expect(await screen.findByText(`Could not load your ${noun}s.`)).toHaveAttribute('role', 'alert')
      })
    })

    describe('row actions (ADR-0026)', () => {
      it('a main-surface tap requests the ledger jump for that definition and opens no modal', async () => {
        const requestLedgerFilter = vi.fn()
        renderScreen(requestLedgerFilter)
        await screen.findByText('Coffee')

        fireEvent.click(mainSurface('Rent'))

        expect(requestLedgerFilter).toHaveBeenCalledTimes(1)
        expect(requestLedgerFilter).toHaveBeenCalledWith({ kind: jumpKind, id: 1 })
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
      })

      it('the ✎ button opens the edit modal for exactly that definition', async () => {
        renderScreen()
        await screen.findByText('Coffee')

        fireEvent.click(screen.getByRole('button', { name: 'Edit Rent' }))
        const dialog = await screen.findByRole('dialog', { name: editLabel })
        expect(within(dialog).getByLabelText('Name')).toHaveValue('Rent')
      })

      it('the card Skip/Un-skip button is gone: no Skip action on the rows', async () => {
        renderScreen()
        await screen.findByText('Coffee')

        expect(screen.queryByRole('button', { name: 'Skip' })).not.toBeInTheDocument()
        expect(screen.queryByRole('button', { name: 'Un-skip' })).not.toBeInTheDocument()
      })
    })

    describe('create flow', () => {
      it('creates a definition from the modal and lands it at its sorted position', async () => {
        create.mockResolvedValue(created)
        renderScreen()
        await screen.findByText('Coffee')

        fireEvent.click(screen.getByRole('button', { name: newLabel }))
        const dialog = await screen.findByRole('dialog', { name: newLabel })
        fireEvent.change(within(dialog).getByLabelText('Name'), { target: { value: 'Gym' } })
        fireEvent.change(within(dialog).getByLabelText('Amount'), { target: { value: '45.00' } })
        fireEvent.change(within(dialog).getByLabelText('Interval unit'), {
          target: { value: 'weeks' },
        })
        fireEvent.click(within(dialog).getByRole('button', { name: createLabel }))

        await waitFor(() =>
          expect(create).toHaveBeenCalledWith('', {
            name: 'Gym',
            amount: '45.00',
            intervalValue: 1,
            intervalUnit: 'weeks',
            startDate: null,
          }),
        )
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
        // Gym's oldest Unpaid Occurrence (2026-08-24) sorts it after Coffee
        // (2026-08-20), in the same August section, and before Rent
        // (2026-09-01).
        expect(
          within(screen.getByRole('region', { name: 'August 2026' })).getByText('Gym'),
        ).toBeInTheDocument()
        expect(
          mainSurface('Gym').compareDocumentPosition(mainSurface('Rent')),
        ).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
        expect(
          mainSurface('Coffee').compareDocumentPosition(mainSurface('Gym')),
        ).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
      })

      it('shows the validation error when the API rejects the create', async () => {
        create.mockRejectedValue(new ApiError('Conflict', 409))
        renderScreen()
        await screen.findByText('Coffee')

        fireEvent.click(screen.getByRole('button', { name: newLabel }))
        const dialog = await screen.findByRole('dialog', { name: newLabel })
        fireEvent.change(within(dialog).getByLabelText('Name'), { target: { value: 'Rent' } })
        fireEvent.change(within(dialog).getByLabelText('Amount'), { target: { value: '45.00' } })
        fireEvent.click(within(dialog).getByRole('button', { name: createLabel }))

        expect(
          await within(dialog).findByText(`A ${noun} with this name already exists.`),
        ).toHaveAttribute('role', 'alert')
        // The modal stays open with the draft intact.
        expect(within(dialog).getByLabelText('Name')).toHaveValue('Rent')
      })
    })

    describe('edit and freeze flows', () => {
      it('edits a definition from its ✎ button and keeps it in the sorted list', async () => {
        update.mockResolvedValue({
          ...definitions[0],
          amount: '900.00',
          next_due_date: '2026-09-01',
          next_unpaid_occurrence_date: '2026-09-01',
        })
        renderScreen()
        await screen.findByText('Coffee')

        fireEvent.click(screen.getByRole('button', { name: 'Edit Rent' }))
        const dialog = await screen.findByRole('dialog', { name: editLabel })
        expect(within(dialog).getByLabelText('Name')).toHaveValue('Rent')
        expect(within(dialog).getByLabelText('Amount')).toHaveValue('850.00')

        fireEvent.change(within(dialog).getByLabelText('Amount'), { target: { value: '900.00' } })
        fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

        await waitFor(() =>
          expect(update).toHaveBeenCalledWith(
            '',
            1,
            expect.objectContaining({ name: 'Rent', amount: '900.00' }),
          ),
        )
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
        expect(mainSurface('Rent').textContent).toContain('€900.00')
      })

      it('loads the Occurrences section into the edit modal (ADR-0026)', async () => {
        renderScreen()
        await screen.findByText('Coffee')

        fireEvent.click(screen.getByRole('button', { name: 'Edit Rent' }))
        const dialog = await screen.findByRole('dialog', { name: editLabel })

        await waitFor(() => expect(fetchOccurrences).toHaveBeenCalledWith('', 1))
        expect(within(dialog).getByRole('heading', { name: 'Occurrences' })).toBeInTheDocument()
        for (const row of occurrences) {
          expect(within(dialog).getByText(row.date)).toBeInTheDocument()
        }
      })

      it('freezes a definition with the tap-again confirmation and moves it to the Frozen section', async () => {
        freeze.mockResolvedValue({
          ...definitions[1],
          frozen: true,
          next_due_date: null,
          next_unpaid_occurrence_date: null,
          backlog_count: 0,
          freeze_date: null,
        })
        renderScreen()
        await screen.findByText('Coffee')

        fireEvent.click(screen.getByRole('button', { name: 'Edit Coffee' }))
        const dialog = await screen.findByRole('dialog', { name: editLabel })

        fireEvent.click(within(dialog).getByRole('button', { name: `Freeze ${noun}` }))
        fireEvent.click(
          within(dialog).getByRole('button', { name: 'Tap again to confirm freeze' }),
        )

        await waitFor(() => expect(freeze).toHaveBeenCalledWith('', 2))
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
        // The frozen definition leaves the active list for the collapsed
        // Frozen Recurring section (ADR-0028), read-only and badge-less.
        const header = screen.getByRole('button', { name: `Frozen ${noun}s (1)` })
        expect(header).toHaveAttribute('aria-expanded', 'false')
        expect(screen.queryByText('Coffee')).not.toBeInTheDocument()
        fireEvent.click(header)
        expect(mainSurface('Coffee').textContent).toContain('Every 5 days · Frozen')
        expect(mainSurface('Coffee').textContent).not.toContain('unpaid')
      })

      it('backdrop tap, Escape, and Cancel all close the create modal without creating', async () => {
        renderScreen()
        await screen.findByText('Coffee')

        fireEvent.click(screen.getByRole('button', { name: newLabel }))
        const dialog = await screen.findByRole('dialog', { name: newLabel })
        fireEvent.click(dialog.previousElementSibling as Element)
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

        fireEvent.click(screen.getByRole('button', { name: newLabel }))
        await screen.findByRole('dialog', { name: newLabel })
        fireEvent.keyDown(window, { key: 'Escape' })
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

        fireEvent.click(screen.getByRole('button', { name: newLabel }))
        const third = await screen.findByRole('dialog', { name: newLabel })
        fireEvent.click(within(third).getByRole('button', { name: 'Cancel' }))
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

        expect(create).not.toHaveBeenCalled()
      })
    })

    describe('backlog badge', () => {
      it('renders the badge only on a definition with a Backlog', async () => {
        renderScreen()
        await screen.findByText('Coffee')

        expect(mainSurface('Coffee').textContent).toContain('3 unpaid')
        // Rent and Insurance have no Backlog: no badge.
        expect(mainSurface('Rent').textContent).not.toContain('unpaid')
      })

      it('updates the badge after a definition edit', async () => {
        // The edited definition comes back with the fresh derived state: a
        // changed start date pushed two Occurrences behind it.
        update.mockResolvedValue({
          ...definitions[0],
          amount: '900.00',
          backlog_count: 2,
          freeze_date: null,
        })
        renderScreen()
        await screen.findByText('Coffee')

        fireEvent.click(screen.getByRole('button', { name: 'Edit Rent' }))
        const dialog = await screen.findByRole('dialog', { name: editLabel })
        fireEvent.change(within(dialog).getByLabelText('Amount'), { target: { value: '900.00' } })
        fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
        expect(mainSurface('Rent').textContent).toContain('2 unpaid')
      })

      it('shows the badge on a freshly created definition', async () => {
        create.mockResolvedValue(created)
        renderScreen()
        await screen.findByText('Coffee')

        fireEvent.click(screen.getByRole('button', { name: newLabel }))
        const dialog = await screen.findByRole('dialog', { name: newLabel })
        fireEvent.change(within(dialog).getByLabelText('Name'), { target: { value: 'Gym' } })
        fireEvent.change(within(dialog).getByLabelText('Amount'), { target: { value: '45.00' } })
        fireEvent.click(within(dialog).getByRole('button', { name: createLabel }))

        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
        expect(mainSurface('Gym').textContent).toContain('1 unpaid')
      })
    })
    describe('delete with Undo (ADR-0034)', () => {
      /** A frozen definition, as the freeze left it: badge-less, no next
       * due date, a freeze date. */
      const frozenDefinition: RecurringDefinition = {
        ...definitions[2],
        id: 4,
        name: 'Old Gym',
        frozen: true,
        freeze_date: '2026-11-01',
        next_due_date: null,
        next_unpaid_occurrence_date: null,
        backlog_count: 0,
      }
      const deletedHeadline = `${noun[0].toUpperCase()}${noun.slice(1)} deleted`

      // The screen inside the app-wide undo provider, as the shell renders
      // it: the toast stack belongs to the provider.
      const renderInProvider = () =>
        renderWithIntl(
          <UndoProvider>
            <RecurringDefinitionsScreen side={side} />
          </UndoProvider>,
        )

      const openFrozenModal = async () => {
        await screen.findByText('Coffee')
        fireEvent.click(screen.getByRole('button', { name: `Frozen ${noun}s (1)` }))
        fireEvent.click(screen.getByRole('button', { name: 'Edit Old Gym' }))
        return screen.findByRole('dialog', { name: editLabel })
      }

      beforeEach(() => {
        fetchAll.mockResolvedValue([...definitions, frozenDefinition])
      })

      it("a frozen definition's modal shows Delete below Unfreeze; an active one's does not", async () => {
        renderInProvider()
        const dialog = await openFrozenModal()

        const unfreeze = within(dialog).getByRole('button', { name: `Unfreeze ${noun}` })
        const remove = within(dialog).getByRole('button', { name: `Delete ${noun}` })
        expect(remove).toBeEnabled()
        expect(
          unfreeze.compareDocumentPosition(remove) & Node.DOCUMENT_POSITION_FOLLOWING,
        ).toBeTruthy()
        expect(within(dialog).queryByRole('button', { name: `Freeze ${noun}` })).not.toBeInTheDocument()

        fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

        fireEvent.click(screen.getByRole('button', { name: 'Edit Rent' }))
        const active = await screen.findByRole('dialog', { name: editLabel })
        expect(within(active).getByRole('button', { name: `Freeze ${noun}` })).toBeInTheDocument()
        expect(within(active).queryByRole('button', { name: `Delete ${noun}` })).not.toBeInTheDocument()
      })

      it('one tap deletes: the row leaves the Frozen section, the section collapses away, and a toast names the kind and the name', async () => {
        remove.mockResolvedValue(frozenDefinition)
        renderInProvider()
        const dialog = await openFrozenModal()

        fireEvent.click(within(dialog).getByRole('button', { name: `Delete ${noun}` }))

        await waitFor(() => expect(remove).toHaveBeenCalledWith('', 4))
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
        expect(screen.queryByText('Old Gym')).not.toBeInTheDocument()
        expect(screen.queryByRole('button', { name: /^Frozen / })).not.toBeInTheDocument()
        expect(screen.getByRole('status')).toHaveTextContent(`${deletedHeadline} · Old Gym`)
        // The active list is untouched.
        expect(mainSurface('Rent')).toBeInTheDocument()
      })

      it("Undo on the toast calls the kind's undo api and the row reappears in the Frozen section", async () => {
        remove.mockResolvedValue(frozenDefinition)
        undoRemove.mockResolvedValue(frozenDefinition)
        renderInProvider()
        const dialog = await openFrozenModal()
        fireEvent.click(within(dialog).getByRole('button', { name: `Delete ${noun}` }))
        await screen.findByRole('status')

        fireEvent.click(screen.getByRole('button', { name: 'Undo' }))

        await waitFor(() => expect(undoRemove).toHaveBeenCalledWith('', frozenDefinition))
        await waitFor(() => expect(screen.queryByRole('status')).not.toBeInTheDocument())
        // The section was expanded before the delete; a restored row shows
        // at once, still frozen.
        const header = await screen.findByRole('button', { name: `Frozen ${noun}s (1)` })
        if (header.getAttribute('aria-expanded') === 'false') fireEvent.click(header)
        expect(mainSurface('Old Gym').textContent).toContain('Every year · Frozen')
      })

      it("a rule error from the delete api renders inline in the modal with the backend's message", async () => {
        const refusal = `3 transactions are linked to this ${noun} — unlink them first`
        remove.mockRejectedValue(new ApiError(refusal, 422))
        renderInProvider()
        const dialog = await openFrozenModal()

        fireEvent.click(within(dialog).getByRole('button', { name: `Delete ${noun}` }))

        expect(await within(dialog).findByText(refusal)).toBeInTheDocument()
        expect(screen.getByRole('dialog', { name: editLabel })).toBeInTheDocument()
        expect(within(dialog).getByRole('button', { name: `Delete ${noun}` })).toBeEnabled()
        expect(screen.queryByRole('status')).not.toBeInTheDocument()
        expect(screen.getByRole('button', { name: `Frozen ${noun}s (1)` })).toBeInTheDocument()
      })
    })
  },
)
