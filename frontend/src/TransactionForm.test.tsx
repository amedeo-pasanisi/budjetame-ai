/** The Place reference end-to-end in the form (issue #34): a search pick
 * stores name + place_id with the Transaction; the form shows "📍 {name}"
 * instead of raw coordinates when a Place is present; and a tap re-pick, a
 * GPS pick, or Remove clears the Place. The API client and the map picker are
 * mocked; the location module is real except for getGpsPosition (device GPS
 * does not exist in jsdom). */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'

import { TransactionForm } from './TransactionForm'
import type { Category, RecurringCost, RecurringIncome, Transaction, Wallet } from './api'
import type { LatLng, Place } from './location'

vi.mock('./api', () => ({
  ApiError: class ApiError extends Error {},
  TOKEN_KEY: 'budjetame.token',
  apiErrorMessage: () => 'Could not save the transaction.',
  formatEuros: (value: string) => `€${value}`,
  createTransaction: vi.fn(),
  updateTransaction: vi.fn(),
  deleteTransaction: vi.fn(),
  fetchRecurringCostNextUnpaidOccurrences: vi.fn(),
  fetchRecurringIncomeNextUnpaidOccurrences: vi.fn(),
}))

// The map picker is a separate seam (issue #27); its onPick is captured so a
// test can simulate a tap or a search pick from the map.
const picker = vi.hoisted(() => ({
  onPick: null as null | ((position: LatLng, place?: Place) => void),
}))

vi.mock('./MapPicker', () => ({
  MapPicker: ({ onPick }: { onPick: (position: LatLng, place?: Place) => void }) => {
    picker.onPick = onPick
    return <div data-testid="map-picker" />
  },
}))

// Device GPS does not exist in jsdom; the mocked lookup resolves per test.
vi.mock('./location', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./location')>()
  return { ...actual, getGpsPosition: vi.fn() }
})

import {
  createTransaction,
  updateTransaction,
  fetchRecurringCostNextUnpaidOccurrences,
  fetchRecurringIncomeNextUnpaidOccurrences,
  ApiError,
} from './api'
import { getGpsPosition } from './location'

const createTransactionMock = vi.mocked(createTransaction)
const updateTransactionMock = vi.mocked(updateTransaction)
const nextUnpaidCostsMock = vi.mocked(fetchRecurringCostNextUnpaidOccurrences)
const nextUnpaidIncomesMock = vi.mocked(fetchRecurringIncomeNextUnpaidOccurrences)

/** The server's answer to "the next `count` Occurrences a write would
 * pay" (issue #166) for a monthly definition whose Unpaid ones are
 * `dates`, oldest first. */
const monthsFrom = (...dates: string[]) =>
  (_token: string, _id: number, count: number) => Promise.resolve(dates.slice(0, count))
const getGpsPositionMock = vi.mocked(getGpsPosition)

const wallet: Wallet = {
  id: 1,
  name: 'Cash',
  type: 'cash',
  balance: '100.00',
  frozen: false,
  created_at: '2026-01-01T00:00:00Z',
}

const frozenWallet: Wallet = {
  id: 2,
  name: 'Old Card',
  type: 'checking',
  balance: '0.00',
  frozen: true,
  created_at: '2026-01-01T00:00:00Z',
}

const contactWallet: Wallet = {
  id: 3,
  name: 'Chiara',
  type: 'contact',
  balance: '0.00',
  frozen: false,
  created_at: '2026-01-01T00:00:00Z',
}

const otherContactWallet: Wallet = {
  id: 4,
  name: 'Marco',
  type: 'contact',
  balance: '0.00',
  frozen: false,
  created_at: '2026-01-01T00:00:00Z',
}

const checkingWallet: Wallet = {
  id: 5,
  name: 'Checking',
  type: 'checking',
  balance: '200.00',
  frozen: false,
  created_at: '2026-01-01T00:00:00Z',
}

const categories: Category[] = []

const recurringCosts: RecurringCost[] = [
  {
    id: 1,
    name: 'Rent',
    amount: '850.00',
    interval_value: 1,
    interval_unit: 'months',
    start_date: '2030-03-01',
    next_due_date: '2030-03-01',
    next_unpaid_occurrence_date: '2030-03-01',
    backlog_count: 0,
    freeze_date: null,
    frozen: false,
    created_at: '2026-08-01T10:00:00Z'
  },
  {
    id: 2,
    name: 'Insurance',
    amount: '120.00',
    interval_value: 1,
    interval_unit: 'years',
    start_date: '2030-06-01',
    next_due_date: '2030-06-01',
    next_unpaid_occurrence_date: '2030-06-01',
    backlog_count: 0,
    freeze_date: null,
    frozen: false,
    created_at: '2026-08-01T10:00:00Z'
  },
]

const recurringIncomes: RecurringIncome[] = [
  {
    id: 1,
    name: 'Salary',
    amount: '2100.00',
    interval_value: 1,
    interval_unit: 'months',
    start_date: '2030-03-01',
    next_due_date: '2030-03-01',
    next_unpaid_occurrence_date: '2030-03-01',
    backlog_count: 0,
    freeze_date: null,
    frozen: false,
    created_at: '2026-08-01T10:00:00Z'
  },
  {
    id: 2,
    name: 'Rent from tenant',
    amount: '600.00',
    interval_value: 1,
    interval_unit: 'months',
    start_date: '2030-06-01',
    next_due_date: '2030-06-01',
    next_unpaid_occurrence_date: '2030-06-01',
    backlog_count: 0,
    freeze_date: null,
    frozen: false,
    created_at: '2026-08-01T10:00:00Z'
  },
]

const baseTransaction: Transaction = {
  id: 7,
  type: 'expense',
  amount: '4.50',
  date: '2026-08-01',
  wallet_id: 1,
  source_wallet_id: null,
  destination_wallet_id: null,
  category_id: null,
  links: [],
  description: null,
  latitude: '41.9028',
  longitude: '12.4964',
  place_name: 'Esselunga',
  place_id: 'ChIJN1t_tDeuEmsRUsoyG83frY4',
  warning: false,
  created_at: '2026-08-01T10:00:00Z',
}

beforeEach(() => {
  picker.onPick = null
  getGpsPositionMock.mockReset()
  getGpsPositionMock.mockResolvedValue(null)
  createTransactionMock.mockReset()
  createTransactionMock.mockResolvedValue({ ...baseTransaction })
  updateTransactionMock.mockReset()
  updateTransactionMock.mockResolvedValue({ ...baseTransaction })
  nextUnpaidCostsMock.mockReset()
  nextUnpaidCostsMock.mockResolvedValue([])
  nextUnpaidIncomesMock.mockReset()
  nextUnpaidIncomesMock.mockResolvedValue([])
})

function renderForm(
  editing: Transaction | null,
  costs: RecurringCost[] = recurringCosts,
  incomes: RecurringIncome[] = recurringIncomes,
  wallets: Wallet[] = [wallet],
) {
  return renderWithIntl(
    <TransactionForm
      wallets={wallets}
      categories={categories}
      recurringCosts={costs}
      recurringIncomes={incomes}
      editing={editing}
      onSaved={() => {}}
      onDeleted={() => {}}
      onCancel={() => {}}
      onAddCategory={() => {}}
      categoryToSelect={null}
      onAddWallet={() => {}}
      walletToSelect={null}
      onAddRecurringCost={() => {}}
      recurringCostToSelect={null}
      onAddRecurringIncome={() => {}}
      recurringIncomeToSelect={null}
    />,
  )
}

describe('TransactionForm place display (issue #34)', () => {
  it('shows the place name instead of coordinates when a Place is present', () => {
    renderForm(baseTransaction)

    expect(screen.getByText('📍 Esselunga')).toBeInTheDocument()
    expect(screen.queryByText('📍 41.9028, 12.4964')).not.toBeInTheDocument()
    // The link is Google's place-with-pin search URL (coordinates as the
    // query, place_id as query_place_id): the mobile Maps apps run it as a
    // search, so an unresolvable place_id still lands a pin on the spot.
    expect(screen.getByRole('link', { name: /Open in Google Maps/ })).toHaveAttribute(
      'href',
      'https://www.google.com/maps/search/?api=1&query=41.9028,12.4964&query_place_id=ChIJN1t_tDeuEmsRUsoyG83frY4',
    )
  })

  it('shows coordinates when no Place was picked (tap or GPS)', () => {
    renderForm({ ...baseTransaction, place_name: null, place_id: null })

    expect(screen.getByText('📍 41.9028, 12.4964')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Open in Google Maps/ })).toHaveAttribute(
      'href',
      'https://www.google.com/maps/search/?api=1&query=41.9028,12.4964',
    )
  })

  it('a search pick stores name + place_id and saves them with the Transaction', async () => {
    renderForm(null)

    fireEvent.click(screen.getByRole('button', { name: 'Add location' }))
    await screen.findByTestId('map-picker')
    act(() => {
      picker.onPick!({ lat: 45.4642, lng: 9.19 }, { name: 'Duomo', placeId: 'ChIJduomo' })
    })

    expect(screen.getByText('📍 Duomo')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '5.00' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({
        latitude: '45.4642',
        longitude: '9.19',
        place_name: 'Duomo',
        place_id: 'ChIJduomo',
      }),
    )
  })
})

describe('TransactionForm place clearing (issue #34)', () => {
  it('a tap re-pick clears the Place and saves coordinates only', async () => {
    renderForm(baseTransaction)

    fireEvent.click(screen.getByRole('button', { name: 'Change location' }))
    await screen.findByTestId('map-picker')
    // A tap reports a position with no Place.
    act(() => {
      picker.onPick!({ lat: 45, lng: 9 })
    })

    expect(screen.getByText('📍 45, 9')).toBeInTheDocument()
    expect(screen.queryByText('📍 Esselunga')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.objectContaining({
        latitude: '45',
        longitude: '9',
        place_name: null,
        place_id: null,
      }),
    )
  })

  it('a GPS pick clears the Place', async () => {
    getGpsPositionMock.mockResolvedValue({ lat: 44, lng: 7 })
    renderForm(baseTransaction)

    fireEvent.click(screen.getByRole('button', { name: 'Use my location' }))

    expect(await screen.findByText('📍 44, 7')).toBeInTheDocument()
    expect(screen.queryByText('📍 Esselunga')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.objectContaining({ place_name: null, place_id: null }),
    )
  })

  it('Remove clears the location and the Place', async () => {
    renderForm(baseTransaction)

    fireEvent.click(screen.getByRole('button', { name: 'Remove' }))

    expect(screen.getByText('No location attached.')).toBeInTheDocument()
    expect(screen.queryByText('📍 Esselunga')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.objectContaining({
        latitude: null,
        longitude: null,
        place_name: null,
        place_id: null,
      }),
    )
  })
})

describe('TransactionForm GPS feedback (issue #35)', () => {
  it('disables the button with a "Locating…" label while the lookup runs, then restores', async () => {
    let resolveGps!: (position: LatLng | null) => void
    getGpsPositionMock.mockReturnValue(
      new Promise<LatLng | null>((resolve) => {
        resolveGps = resolve
      }),
    )
    renderForm(null)

    fireEvent.click(screen.getByRole('button', { name: 'Use my location' }))

    const locatingButton = screen.getByRole('button', { name: 'Locating…' })
    expect(locatingButton).toBeDisabled()

    await act(async () => {
      resolveGps({ lat: 44, lng: 7 })
    })

    // Success attaches the position as before and restores the button.
    expect(await screen.findByText('📍 44, 7')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Use my location' })).toBeEnabled()
  })

  it('failure shows the inline message and keeps the map picker available', async () => {
    getGpsPositionMock.mockResolvedValue(null)
    renderForm(null)

    fireEvent.click(screen.getByRole('button', { name: 'Use my location' }))

    expect(
      await screen.findByText(
        "Couldn't get your location — check permissions or pick it on the map.",
      ),
    ).toBeInTheDocument()
    // The button restores so the lookup can be retried…
    expect(screen.getByRole('button', { name: 'Use my location' })).toBeEnabled()
    // …and the map picker buttons remain available after the failure.
    fireEvent.click(screen.getByRole('button', { name: 'Add location' }))
    expect(await screen.findByTestId('map-picker')).toBeInTheDocument()
  })

  it('a successful retry clears the failure message', async () => {
    getGpsPositionMock
      .mockResolvedValueOnce(null)
      .mockResolvedValueOnce({ lat: 44, lng: 7 })
    renderForm(null)

    fireEvent.click(screen.getByRole('button', { name: 'Use my location' }))
    await screen.findByText(
      "Couldn't get your location — check permissions or pick it on the map.",
    )

    fireEvent.click(screen.getByRole('button', { name: 'Use my location' }))

    expect(await screen.findByText('📍 44, 7')).toBeInTheDocument()
    expect(
      screen.queryByText(
        "Couldn't get your location — check permissions or pick it on the map.",
      ),
    ).not.toBeInTheDocument()
  })
})

describe('TransactionForm recurring-cost link (issue #57)', () => {
  const linkedTransaction: Transaction = {
    ...baseTransaction,
    links: [{ id: 91, kind: 'cost', definition_id: 1, occurrence_date: '2030-02-15' }],
  }

  it('shows the picker in expense mode only, listing the Account costs', () => {
    renderForm(null)

    // Expense is the default type: the picker is visible with every cost,
    // plus the inline create sentinel (ADR-0013) last.
    const picker = screen.getByLabelText('Recurring Cost')
    expect(
      Array.from(picker.querySelectorAll('option')).map((option) => option.textContent),
    ).toEqual(['None', 'Rent', 'Insurance', '＋ Add recurring cost…'])

    // Income never carries it; a Transfer shows it only when the chosen
    // pair qualifies (ADR-0027) — with only an own Wallet here, it hides.
    fireEvent.click(screen.getByRole('button', { name: 'Income' }))
    expect(screen.queryByLabelText('Recurring Cost')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))
    expect(screen.queryByLabelText('Recurring Cost')).not.toBeInTheDocument()
  })

  it('picking a cost shows the Occurrence the link will pay', () => {
    renderForm(null)

    fireEvent.change(screen.getByLabelText('Recurring Cost'), {
      target: { value: '1' },
    })

    expect(screen.getByText('Pays the occurrence of 2030-03-01.')).toBeInTheDocument()
  })

  it('create submits the chosen link', async () => {
    renderForm(null)

    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '5.00' } })
    fireEvent.change(screen.getByLabelText('Recurring Cost'), {
      target: { value: '1' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({ links: [{ definitionId: 1 }] }),
    )
  })

  it('editing a linked Expense shows its pinned Occurrence, not the fresher next unpaid', () => {
    // The API's next unpaid for Rent is 2030-03-01; the Transaction pinned
    // 2030-02-15 at link time. The form shows the pin: a later edit must
    // never reassign the paid Occurrence (issue #57).
    renderForm(linkedTransaction)

    expect(screen.getByLabelText('Recurring Cost')).toHaveValue('1')
    expect(screen.getByText('Pays the occurrence of 2030-02-15.')).toBeInTheDocument()
    expect(screen.queryByText('Pays the occurrence of 2030-03-01.')).not.toBeInTheDocument()
  })

  it('an edit that keeps the link leaves it out of the PATCH, so the pin stays', async () => {
    renderForm(linkedTransaction)

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.not.objectContaining({ links: expect.anything() }),
    )
  })

  it('unlinking on edit sends no links, freeing the Occurrence', async () => {
    renderForm(linkedTransaction)

    fireEvent.click(screen.getByRole('button', { name: 'Remove Recurring Cost' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.objectContaining({ links: [] }),
    )
  })

  it('changing the link on edit sends the new cost id', async () => {
    renderForm(linkedTransaction)

    // A saved link's row is fixed on its definition: remove it, add another.
    expect(screen.getByLabelText('Recurring Cost')).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Remove Recurring Cost' }))
    fireEvent.change(screen.getByLabelText('Recurring Cost'), {
      target: { value: '2' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.objectContaining({ links: [{ definitionId: 2 }] }),
    )
  })
})

describe('TransactionForm recurring-income link (issue #61)', () => {
  const linkedIncomeTransaction: Transaction = {
    ...baseTransaction,
    type: 'income',
    links: [{ id: 92, kind: 'income', definition_id: 1, occurrence_date: '2030-02-15' }],
  }

  it('shows the picker in income mode only, listing the Account incomes', () => {
    renderForm(null)

    // Expense is the default type: the income picker is hidden.
    expect(screen.queryByLabelText('Recurring Income')).not.toBeInTheDocument()

    // Income mode shows the picker with every income; a Transfer shows it
    // only when the pair qualifies (ADR-0027) — with only an own Wallet
    // here, it hides. Expense never carries it either.
    fireEvent.click(screen.getByRole('button', { name: 'Income' }))
    const picker = screen.getByLabelText('Recurring Income')
    expect(
      Array.from(picker.querySelectorAll('option')).map((option) => option.textContent),
    ).toEqual(['None', 'Salary', 'Rent from tenant', '＋ Add recurring income…'])

    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))
    expect(screen.queryByLabelText('Recurring Income')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Expense' }))
    expect(screen.queryByLabelText('Recurring Income')).not.toBeInTheDocument()
  })

  it('picking an income shows the Occurrence the link will pay', () => {
    renderForm(null)

    fireEvent.click(screen.getByRole('button', { name: 'Income' }))
    fireEvent.change(screen.getByLabelText('Recurring Income'), {
      target: { value: '1' },
    })

    expect(screen.getByText('Pays the occurrence of 2030-03-01.')).toBeInTheDocument()
  })

  it('create submits the chosen link', async () => {
    renderForm(null)

    fireEvent.click(screen.getByRole('button', { name: 'Income' }))
    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '5.00' } })
    fireEvent.change(screen.getByLabelText('Recurring Income'), {
      target: { value: '1' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({ links: [{ definitionId: 1 }] }),
    )
  })

  it('editing a linked Income shows its pinned Occurrence, not the fresher next unpaid', () => {
    // The API's next unpaid for Salary is 2030-03-01; the Transaction pinned
    // 2030-02-15 at link time. The form shows the pin: a later edit must
    // never reassign the paid Occurrence (issue #61).
    renderForm(linkedIncomeTransaction)

    expect(screen.getByLabelText('Recurring Income')).toHaveValue('1')
    expect(screen.getByText('Pays the occurrence of 2030-02-15.')).toBeInTheDocument()
    expect(screen.queryByText('Pays the occurrence of 2030-03-01.')).not.toBeInTheDocument()
  })

  it('an edit that keeps the link leaves it out of the PATCH, so the pin stays', async () => {
    renderForm(linkedIncomeTransaction)

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.not.objectContaining({ links: expect.anything() }),
    )
  })

  it('unlinking on edit sends no links, freeing the Occurrence', async () => {
    renderForm(linkedIncomeTransaction)

    fireEvent.click(screen.getByRole('button', { name: 'Remove Recurring Income' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.objectContaining({ links: [] }),
    )
  })

  it('changing the link on edit sends the new income id', async () => {
    renderForm(linkedIncomeTransaction)

    // A saved link's row is fixed on its definition: remove it, add another.
    expect(screen.getByLabelText('Recurring Income')).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Remove Recurring Income' }))
    fireEvent.change(screen.getByLabelText('Recurring Income'), {
      target: { value: '2' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.objectContaining({ links: [{ definitionId: 2 }] }),
    )
  })
})

describe('TransactionForm transfer recurring link (ADR-0027)', () => {
  const linkedCostTransfer: Transaction = {
    ...baseTransaction,
    type: 'transfer',
    wallet_id: null,
    category_id: null,
    source_wallet_id: 1,
    destination_wallet_id: 3,
    links: [{ id: 91, kind: 'cost', definition_id: 1, occurrence_date: '2030-02-15' }],
  }

  it('money out to a Contact Wallet offers Recurring Costs; money in from one offers Recurring Incomes', () => {
    renderForm(null, undefined, undefined, [wallet, contactWallet])

    // The default pair is Cash → Chiara: a Transfer to a Contact Wallet
    // qualifies for the Recurring Cost link (ADR-0027).
    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))
    const costPicker = screen.getByLabelText('Recurring Cost')
    expect(
      Array.from(costPicker.querySelectorAll('option')).map((option) => option.textContent),
    ).toEqual(['None', 'Rent', 'Insurance', '＋ Add recurring cost…'])
    expect(screen.queryByLabelText('Recurring Income')).not.toBeInTheDocument()

    // Flipping the pair to Chiara → Cash (money in from a Contact Wallet)
    // swaps the offered kind: Recurring Income replaces Recurring Cost.
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '3' } })
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '1' } })
    const incomePicker = screen.getByLabelText('Recurring Income')
    expect(
      Array.from(incomePicker.querySelectorAll('option')).map((option) => option.textContent),
    ).toEqual(['None', 'Salary', 'Rent from tenant', '＋ Add recurring income…'])
    expect(screen.queryByLabelText('Recurring Cost')).not.toBeInTheDocument()
  })

  it('Own↔own and Contact↔Contact pairs never offer a picker', () => {
    const first = renderForm(null, undefined, undefined, [wallet, checkingWallet])
    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))
    expect(screen.queryByLabelText('Recurring Cost')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Recurring Income')).not.toBeInTheDocument()
    first.unmount()

    const second = renderForm(null, undefined, undefined, [
      contactWallet,
      otherContactWallet,
    ])
    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))
    expect(screen.queryByLabelText('Recurring Cost')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Recurring Income')).not.toBeInTheDocument()
    second.unmount()
  })

  it('create submits the cost link on a Transfer to the Contact Wallet', async () => {
    renderForm(null, undefined, undefined, [wallet, contactWallet])

    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))
    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '300.00' } })
    fireEvent.change(screen.getByLabelText('Recurring Cost'), {
      target: { value: '1' },
    })
    expect(screen.getByText('Pays the occurrence of 2030-03-01.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({
        type: 'transfer',
        links: [{ definitionId: 1 }],
      }),
    )
  })

  it('create submits the income link on a Transfer from the Contact Wallet', async () => {
    renderForm(null, undefined, undefined, [contactWallet, wallet])

    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))
    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '300.00' } })
    fireEvent.change(screen.getByLabelText('Recurring Income'), {
      target: { value: '1' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({
        type: 'transfer',
        links: [{ definitionId: 1 }],
      }),
    )
  })

  it('a link picked for a pair that no longer qualifies is never sent', async () => {
    renderForm(null, undefined, undefined, [
      wallet,
      checkingWallet,
      frozenWallet,
      contactWallet,
    ])

    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))
    // Chiara → Cash is money in from a Contact Wallet: the Recurring
    // Income picker appears and takes a draft.
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '3' } })
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '1' } })
    fireEvent.change(screen.getByLabelText('Recurring Income'), {
      target: { value: '2' },
    })
    // Flipping the legs to an Own↔own pair (Cash → Checking) hides the
    // picker: the stale draft must not ride along to the API, where the
    // backend would reject the write.
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '1' } })
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '5' } })
    expect(screen.queryByLabelText('Recurring Income')).not.toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '5.00' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({
        type: 'transfer',
        links: [],
      }),
    )
  })

  it('editing a linked Transfer shows its pinned Occurrence and keeps untouched links off the PATCH', async () => {
    renderForm(linkedCostTransfer, undefined, undefined, [wallet, frozenWallet, contactWallet])

    expect(screen.getByLabelText('Recurring Cost')).toHaveValue('1')
    expect(screen.getByText('Pays the occurrence of 2030-02-15.')).toBeInTheDocument()
    expect(screen.queryByText('Pays the occurrence of 2030-03-01.')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.not.objectContaining({ links: expect.anything() }),
    )
  })

  it('unlinking a Transfer on edit sends no links, freeing the Occurrence', async () => {
    renderForm(linkedCostTransfer, undefined, undefined, [wallet, frozenWallet, contactWallet])

    fireEvent.click(screen.getByRole('button', { name: 'Remove Recurring Cost' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.objectContaining({ links: [] }),
    )
  })
})

describe('TransactionForm frozen wallets (ADR-0002)', () => {
  it('does not offer Frozen Wallets in the Wallet select for an Expense or Income', () => {
    renderForm(null, undefined, undefined, [frozenWallet, wallet])

    const select = screen.getByLabelText('Wallet')
    const options = Array.from(select.querySelectorAll('option')).map(
      (option) => option.textContent,
    )
    // The inline-create sentinel (ADR-0013) rides alongside the active
    // Wallets; Frozen ones stay out.
    expect(options).toEqual(['Cash (€100.00)', '＋ Add wallet…'])
  })

  it('does not offer Frozen Wallets in the From/To selects for a Transfer', () => {
    renderForm(null, undefined, undefined, [frozenWallet, wallet])

    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))

    for (const label of ['From', 'To']) {
      const select = screen.getByLabelText(label)
      expect(
        Array.from(select.querySelectorAll('option')).map((option) => option.textContent),
      ).toEqual(['Cash (€100.00)', '＋ Add wallet…'])
    }
  })

  it('defaults to the first active Wallet when a Frozen one is first in the list', () => {
    renderForm(null, undefined, undefined, [frozenWallet, wallet])

    // Expense is the default type: the initial selection skips the Frozen
    // Wallet and lands on the first active one.
    expect(screen.getByLabelText('Wallet')).toHaveValue('1')

    // Transfer mode seeds both legs from the active Wallets too.
    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))
    expect(screen.getByLabelText('From')).toHaveValue('1')
    expect(screen.getByLabelText('To')).toHaveValue('1')
  })
})

describe('TransactionForm readable description (issue #53)', () => {
  const longDescription = [
    'Groceries at the market',
    'Fresh bread, cheese, and a bottle of wine',
    'Dinner with friends on Saturday night',
  ].join('\n')

  it('shows the full Description, sized to its lines, when the modal opens', () => {
    renderForm({ ...baseTransaction, description: longDescription })

    const field = screen.getByLabelText('Description')
    expect(field).toHaveValue(longDescription)
    // The field is a multi-line box that grows to hold every line.
    expect(field).toHaveAttribute('rows', '3')
  })

  it('grows as the user types more lines, and stays put for a single line', () => {
    renderForm(null)

    const field = screen.getByLabelText('Description')
    expect(field).toHaveAttribute('rows', '2')

    fireEvent.change(field, { target: { value: 'one line' } })
    expect(field).toHaveAttribute('rows', '2')

    fireEvent.change(field, { target: { value: 'one\ntwo\nthree\nfour' } })
    expect(field).toHaveAttribute('rows', '4')
  })

  it('keeps the 500-character cap', () => {
    renderForm(null)

    expect(screen.getByLabelText('Description')).toHaveAttribute('maxlength', '500')
  })

  it('save submits the complete Description', async () => {
    renderForm(null)

    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '5.00' } })
    fireEvent.change(screen.getByLabelText('Description'), {
      target: { value: longDescription },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({ description: longDescription }),
    )
  })

  it('save on edit keeps the complete Description', async () => {
    renderForm({ ...baseTransaction, description: longDescription })

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.objectContaining({ description: longDescription }),
    )
  })
})

describe('TransactionForm submit-and-validate (ADR-0029, issue #103)', () => {
  const saveButton = () => screen.getByRole('button', { name: 'Save transaction' })
  const clearDate = () =>
    fireEvent.change(screen.getByLabelText('Date'), { target: { value: '' } })

  it('leaves Save clickable on an invalid draft, reveals every Field Error at once, and calls no API', () => {
    // No Wallets at all: the Expense Wallet field has nothing to select, so
    // the draft is wrong in three ways at once.
    renderForm(null, undefined, undefined, [])
    clearDate()

    // Save is never disabled for validation (ADR-0029): an invalid draft
    // stays clickable so its errors can be discovered.
    expect(saveButton()).toBeEnabled()

    fireEvent.click(saveButton())

    // One Field Error per wrong field, all at once.
    expect(screen.getByText('Enter an amount')).toBeInTheDocument()
    expect(screen.getByText('Choose a date')).toBeInTheDocument()
    expect(screen.getByText('Choose a wallet.')).toBeInTheDocument()
    // The invalid submit reached the API never.
    expect(createTransactionMock).not.toHaveBeenCalled()
    // The browser's own validation voice is off: Field Errors are the only
    // ones.
    expect(document.querySelector('form')).toHaveAttribute('novalidate')
  })

  it('reveals the Amount messages by kind: empty, unparseable, non-positive', () => {
    renderForm(null)

    fireEvent.click(saveButton())
    expect(screen.getByText('Enter an amount')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: 'abc' } })
    fireEvent.click(saveButton())
    expect(
      screen.getByText(
        "That doesn't look like an amount — use digits and one . or , for decimals",
      ),
    ).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '0' } })
    fireEvent.click(saveButton())
    expect(screen.getByText('Amount must be a positive number')).toBeInTheDocument()
    expect(createTransactionMock).not.toHaveBeenCalled()
  })

  it('keeps every Field Error while the user types the fix, clearing only on the next Save', async () => {
    renderForm(null)
    clearDate()
    fireEvent.click(saveButton())
    expect(screen.getByText('Enter an amount')).toBeInTheDocument()
    expect(screen.getByText('Choose a date')).toBeInTheDocument()

    // Fixing the fields changes nothing on screen (ADR-0029): errors
    // refresh only on the next Save attempt.
    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '5.00' } })
    fireEvent.change(screen.getByLabelText('Date'), { target: { value: '2026-08-02' } })
    expect(screen.getByText('Enter an amount')).toBeInTheDocument()
    expect(screen.getByText('Choose a date')).toBeInTheDocument()

    // The next Save attempt clears them and proceeds exactly as before.
    fireEvent.click(saveButton())
    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({ amount: '5.00' }),
    )
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('a tolerant Amount Input reaches the balance preview and the API canonicalized', async () => {
    renderForm(null)

    // 1.000,45 on Cash (€100.00): the shared parser reads 1000.45, so the
    // preview projects the Expense into the red — the parse-through-the-UI
    // case proving the parser is wired end to end.
    fireEvent.change(screen.getByLabelText('Amount (€)'), {
      target: { value: '1.000,45' },
    })
    // The after-value of the Cash balance preview reflects the parsed 1000.45.
    expect(screen.getByText('€-900.45')).toBeInTheDocument()

    fireEvent.click(saveButton())
    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    // The backend speaks Decimal: the comma'd input rides as US cents.
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({ amount: '1000.45' }),
    )
  })

  it('a Transfer with identical From and To reveals the pair error under both legs, and one fix saves', async () => {
    renderForm(null, undefined, undefined, [wallet, checkingWallet])

    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))
    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '5.00' } })
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    // Both legs are equally wrong: the same message rides under each.
    expect(
      screen.getAllByText('Source and destination must be different wallets.'),
    ).toHaveLength(2)
    expect(createTransactionMock).not.toHaveBeenCalled()

    // Changing one leg fixes the pair.
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '5' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))
    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({
        type: 'transfer',
        sourceWalletId: 1,
        destinationWalletId: 5,
      }),
    )
  })

  it('a Transfer with no Wallets to choose from reveals the missing-leg errors', () => {
    renderForm(null, undefined, undefined, [])

    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    expect(screen.getByText('Choose the source wallet.')).toBeInTheDocument()
    expect(screen.getByText('Choose the destination wallet.')).toBeInTheDocument()
    expect(createTransactionMock).not.toHaveBeenCalled()
  })

  it('switching an Expense on a Contact Wallet to Income keeps the Wallet and blocks Save with a Field Error', async () => {
    renderForm(null, undefined, undefined, [wallet, contactWallet])
    const walletSelect = screen.getByLabelText('Wallet')

    fireEvent.change(walletSelect, { target: { value: '3' } })
    expect(walletSelect).toHaveValue('3')
    fireEvent.click(screen.getByRole('button', { name: 'Income' }))
    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '5.00' } })

    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    // No silent reset (ADR-0029): the draft still carries Chiara, and Save
    // explains why instead of swapping the Wallet or shipping a 422 to the
    // backend — the error rides the field's own aria wiring.
    expect(screen.getByRole('alert')).toHaveTextContent(
      "Incomes can't be recorded on contact wallets.",
    )
    expect(walletSelect).toHaveAttribute('aria-invalid', 'true')
    expect(createTransactionMock).not.toHaveBeenCalled()

    // Choosing a spendable Wallet fixes it.
    fireEvent.change(walletSelect, { target: { value: '1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))
    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({ type: 'income', walletId: 1 }),
    )
  })

  it('server rejections keep the form-level banner and never become Field Errors', async () => {
    createTransactionMock.mockRejectedValueOnce(new ApiError('conflict', 409))
    renderForm(null)
    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '5.00' } })

    fireEvent.click(saveButton())

    // The existing banner stays the only home for server-side facts.
    expect(await screen.findByText('Could not save the transaction.')).toHaveAttribute('role', 'alert')
    expect(screen.getAllByRole('alert')).toHaveLength(1)
    expect(document.querySelector('[aria-invalid]')).toBeNull()
    expect(screen.queryByText('Enter an amount')).not.toBeInTheDocument()
  })
})

// --- Several Recurring links (ADR-0041, issue #165) -------------------

describe('TransactionForm link rows (ADR-0041, issue #165)', () => {
  const twoLinks: Transaction = {
    ...baseTransaction,
    links: [
      { id: 91, kind: 'cost', definition_id: 1, occurrence_date: '2030-02-01' },
      { id: 92, kind: 'cost', definition_id: 2, occurrence_date: '2030-06-01' },
    ],
  }
  const addAnother = () => screen.getByRole('button', { name: '＋ Add another recurring cost' })
  const pick = (label: string, value: string) =>
    fireEvent.change(screen.getByLabelText(label), { target: { value } })

  it('adds a row per link and sends them in row order, the same definition twice', async () => {
    renderForm(null)

    // The field at rest is one empty row: nothing to add to yet.
    expect(
      screen.queryByRole('button', { name: '＋ Add another recurring cost' }),
    ).not.toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '200' } })
    pick('Recurring Cost', '1')
    fireEvent.click(addAnother())
    pick('Recurring Cost 2', '2')
    fireEvent.click(addAnother())
    pick('Recurring Cost 3', '1')
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({
        links: [{ definitionId: 1 }, { definitionId: 2 }, { definitionId: 1 }],
      }),
    )
  })

  it('removes one row and leaves the others', async () => {
    renderForm(null)

    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '200' } })
    pick('Recurring Cost', '1')
    fireEvent.click(addAnother())
    pick('Recurring Cost 2', '2')
    fireEvent.click(screen.getByRole('button', { name: 'Remove Recurring Cost' }))

    expect(screen.getByLabelText('Recurring Cost')).toHaveValue('2')
    expect(screen.queryByLabelText('Recurring Cost 2')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))
    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({ links: [{ definitionId: 2 }] }),
    )
  })

  it('an empty row is not a link', async () => {
    renderForm(null)

    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '200' } })
    pick('Recurring Cost', '1')
    fireEvent.click(addAnother())
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    await waitFor(() => expect(createTransactionMock).toHaveBeenCalled())
    expect(createTransactionMock).toHaveBeenCalledWith(
      '',
      expect.objectContaining({ links: [{ definitionId: 1 }] }),
    )
  })

  it('leaves frozen definitions out of a new row', () => {
    renderForm(null, [
      recurringCosts[0],
      { ...recurringCosts[1], frozen: true, freeze_date: '2030-01-01' },
    ])

    expect(
      Array.from(screen.getByLabelText('Recurring Cost').querySelectorAll('option')).map(
        (option) => option.textContent,
      ),
    ).toEqual(['None', 'Rent', '＋ Add recurring cost…'])
  })

  it('clears the rows when the type changes the kind of link', () => {
    renderForm(null)

    pick('Recurring Cost', '1')
    fireEvent.click(screen.getByRole('button', { name: 'Income' }))
    expect(screen.getByLabelText('Recurring Income')).toHaveValue('')
    fireEvent.click(screen.getByRole('button', { name: 'Expense' }))

    expect(screen.getByLabelText('Recurring Cost')).toHaveValue('')
  })

  it('editing shows every saved link fixed on its definition, with its pin', () => {
    renderForm(twoLinks)

    expect(screen.getByLabelText('Recurring Cost')).toHaveValue('1')
    expect(screen.getByLabelText('Recurring Cost')).toBeDisabled()
    expect(screen.getByLabelText('Recurring Cost 2')).toHaveValue('2')
    expect(screen.getByLabelText('Recurring Cost 2')).toBeDisabled()
    expect(screen.getByText('Pays the occurrence of 2030-02-01.')).toBeInTheDocument()
    expect(screen.getByText('Pays the occurrence of 2030-06-01.')).toBeInTheDocument()
  })

  it('a saved link to a frozen definition still shows, and cannot be picked anew', () => {
    renderForm(twoLinks, [
      { ...recurringCosts[0], frozen: true, freeze_date: '2030-02-10' },
      recurringCosts[1],
    ])

    expect(screen.getByLabelText('Recurring Cost')).toHaveDisplayValue('Rent')
    fireEvent.click(addAnother())
    expect(
      Array.from(screen.getByLabelText('Recurring Cost 3').querySelectorAll('option')).map(
        (option) => option.textContent,
      ),
    ).toEqual(['None', 'Insurance', '＋ Add recurring cost…'])
  })

  it('an edit names kept links by their id and new ones by their definition', async () => {
    renderForm(twoLinks)

    // Drop the Rent link, keep Insurance, add Rent again as a new link.
    fireEvent.click(screen.getByRole('button', { name: 'Remove Recurring Cost' }))
    fireEvent.click(addAnother())
    pick('Recurring Cost 2', '1')
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.objectContaining({ links: [{ linkId: 92 }, { definitionId: 1 }] }),
    )
  })

  it('an edit that only removes a link sends the links it keeps', async () => {
    renderForm(twoLinks)

    fireEvent.click(screen.getByRole('button', { name: 'Remove Recurring Cost 2' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateTransactionMock).toHaveBeenCalled())
    expect(updateTransactionMock).toHaveBeenCalledWith(
      '',
      7,
      expect.objectContaining({ links: [{ linkId: 91 }] }),
    )
  })

  it('a link the server refuses is said under the rows, naming it, and the form stays', async () => {
    createTransactionMock.mockRejectedValue(
      Object.assign(new Error('The recurring cost "Rent" is frozen'), {
        status: 422,
        code: 'transaction.frozen_recurring_cost',
        params: { name: 'Rent' },
      }),
    )
    renderForm(null)

    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '200' } })
    pick('Recurring Cost', '1')
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    expect(
      await screen.findByText(
        '“Rent” is frozen: a frozen recurring cost cannot be paid by a new transaction.',
      ),
    ).toHaveAttribute('role', 'alert')
    expect(screen.getByLabelText('Recurring Cost')).toHaveValue('1')
    expect(screen.getByRole('button', { name: 'Save transaction' })).toBeEnabled()
  })

  it('a definition that is gone is said under the rows too, not in the banner', async () => {
    // Still a 403 (ADR-0003), and a rule the server names.
    createTransactionMock.mockRejectedValue(
      Object.assign(new Error('Recurring Cost not found'), {
        status: 403,
        code: 'transaction.recurring_cost_not_found',
        params: {},
      }),
    )
    renderForm(null)

    fireEvent.change(screen.getByLabelText('Amount (€)'), { target: { value: '200' } })
    pick('Recurring Cost', '1')
    fireEvent.click(screen.getByRole('button', { name: 'Save transaction' }))

    expect(
      await screen.findByText(
        'One of these recurring costs no longer exists: remove its row and pick another.',
      ),
    ).toHaveAttribute('role', 'alert')
    expect(screen.queryByText('Could not save the transaction.')).not.toBeInTheDocument()
  })

  it('an Occurrence paid meanwhile is said with the definition and the date', async () => {
    updateTransactionMock.mockRejectedValue(
      Object.assign(new Error('already paid'), {
        status: 422,
        code: 'transaction.occurrence_paid',
        params: { name: 'Insurance', date: '2030-06-01' },
      }),
    )
    renderForm(twoLinks)

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    expect(
      await screen.findByText(
        'The occurrence of 2030-06-01 of “Insurance” was already paid by another transaction.',
      ),
    ).toHaveAttribute('role', 'alert')
  })
})

// --- The Occurrence each link row pays, and the kind flip (issue #166) ----

describe('TransactionForm link row dates and the kind-flip notice (issue #166)', () => {
  const addAnother = () => screen.getByRole('button', { name: '＋ Add another recurring cost' })
  const pick = (label: string, value: string) =>
    fireEvent.change(screen.getByLabelText(label), { target: { value } })
  const pays = (date: string) => screen.queryAllByText(`Pays the occurrence of ${date}.`)

  it('the same definition in several rows shows consecutive Unpaid Occurrences', async () => {
    // April is Skipped: the server steps over it.
    nextUnpaidCostsMock.mockImplementation(monthsFrom('2030-03-01', '2030-05-01', '2030-06-01'))
    renderForm(null)

    pick('Recurring Cost', '1')
    // One row of a definition pays what its list entry says: nothing to ask.
    expect(pays('2030-03-01')).toHaveLength(1)
    expect(nextUnpaidCostsMock).not.toHaveBeenCalled()
    fireEvent.click(addAnother())
    pick('Recurring Cost 2', '2')
    fireEvent.click(addAnother())
    pick('Recurring Cost 3', '1')

    expect(await screen.findByText('Pays the occurrence of 2030-05-01.')).toBeInTheDocument()
    expect(nextUnpaidCostsMock).toHaveBeenCalledWith('', 1, 2, [])
    expect(pays('2030-03-01')).toHaveLength(1)
    // Insurance, picked once, keeps its own date.
    expect(pays('2030-06-01')).toHaveLength(1)
  })

  it('removing a row updates the dates of the rows after it', async () => {
    nextUnpaidCostsMock.mockImplementation(monthsFrom('2030-03-01', '2030-04-01', '2030-05-01'))
    renderForm(null)

    pick('Recurring Cost', '1')
    fireEvent.click(addAnother())
    pick('Recurring Cost 2', '1')
    fireEvent.click(addAnother())
    pick('Recurring Cost 3', '1')
    expect(await screen.findByText('Pays the occurrence of 2030-05-01.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Remove Recurring Cost' }))

    await waitFor(() => expect(pays('2030-05-01')).toHaveLength(0))
    expect(pays('2030-03-01')).toHaveLength(1)
    expect(pays('2030-04-01')).toHaveLength(1)
  })

  it('a link removed in an edit frees its Occurrence for the rows added', async () => {
    // The edited Transaction pays Rent's February; the list says March is
    // the next Unpaid. Once the saved link is removed, the Save frees
    // February before it resolves the new link: that is what the row pays.
    nextUnpaidCostsMock.mockResolvedValue(['2030-02-01'])
    renderForm({
      ...baseTransaction,
      links: [{ id: 91, kind: 'cost', definition_id: 1, occurrence_date: '2030-02-01' }],
    })

    fireEvent.click(screen.getByRole('button', { name: 'Remove Recurring Cost' }))
    expect(pays('2030-02-01')).toHaveLength(0)
    pick('Recurring Cost', '1')

    expect(await screen.findByText('Pays the occurrence of 2030-02-01.')).toBeInTheDocument()
    expect(nextUnpaidCostsMock).toHaveBeenCalledWith('', 1, 1, [91])
    expect(pays('2030-03-01')).toHaveLength(0)
  })

  it('asks the Recurring Incomes side for an Income', async () => {
    nextUnpaidIncomesMock.mockImplementation(monthsFrom('2030-03-01', '2030-04-01'))
    renderForm(null)
    fireEvent.click(screen.getByRole('button', { name: 'Income' }))

    pick('Recurring Income', '1')
    fireEvent.click(screen.getByRole('button', { name: '＋ Add another recurring income' }))
    pick('Recurring Income 2', '1')

    expect(await screen.findByText('Pays the occurrence of 2030-04-01.')).toBeInTheDocument()
    expect(nextUnpaidIncomesMock).toHaveBeenCalledWith('', 1, 2, [])
    expect(nextUnpaidCostsMock).not.toHaveBeenCalled()
  })

  it('a kind flip clears the rows and says how many links were removed', () => {
    renderForm(null)

    pick('Recurring Cost', '1')
    fireEvent.click(addAnother())
    pick('Recurring Cost 2', '2')
    fireEvent.click(addAnother())
    fireEvent.click(screen.getByRole('button', { name: 'Income' }))

    // Two rows were picked; the third, empty, was no link.
    expect(screen.getByRole('status')).toHaveTextContent(
      '2 recurring links were removed: the type or the wallets changed what this transaction can pay.',
    )
    expect(screen.getByLabelText('Recurring Income')).toHaveValue('')
    expect(screen.queryByLabelText('Recurring Income 2')).not.toBeInTheDocument()
  })

  it('the notice goes once a row is picked again', () => {
    renderForm(null)

    pick('Recurring Cost', '1')
    fireEvent.click(screen.getByRole('button', { name: 'Income' }))
    expect(screen.getByRole('status')).toHaveTextContent('1 recurring link was removed')
    pick('Recurring Income', '2')

    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('a kind flip with no row picked says nothing', () => {
    renderForm(null)

    fireEvent.click(screen.getByRole('button', { name: 'Income' }))

    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('a change that keeps the kind clears nothing', () => {
    renderForm(null, recurringCosts, recurringIncomes, [wallet, checkingWallet, contactWallet])

    pick('Recurring Cost', '1')
    // Another Wallet on the Expense: still Recurring Costs.
    fireEvent.change(screen.getByLabelText('Wallet'), {
      target: { value: String(checkingWallet.id) },
    })
    expect(screen.getByLabelText('Recurring Cost')).toHaveValue('1')
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('another own Wallet on a Transfer to a Contact Wallet clears nothing', () => {
    renderForm(null, recurringCosts, recurringIncomes, [wallet, checkingWallet, contactWallet])
    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))
    fireEvent.change(screen.getByLabelText('From'), { target: { value: String(wallet.id) } })
    fireEvent.change(screen.getByLabelText('To'), {
      target: { value: String(contactWallet.id) },
    })

    pick('Recurring Cost', '1')
    fireEvent.change(screen.getByLabelText('From'), {
      target: { value: String(checkingWallet.id) },
    })

    expect(screen.getByLabelText('Recurring Cost')).toHaveValue('1')
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('a Transfer that stops carrying links keeps the notice where the rows were', () => {
    renderForm(null, recurringCosts, recurringIncomes, [wallet, checkingWallet])

    pick('Recurring Cost', '1')
    fireEvent.click(screen.getByRole('button', { name: 'Transfer' }))

    expect(screen.queryByLabelText('Recurring Cost')).not.toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('1 recurring link was removed')
  })
})
