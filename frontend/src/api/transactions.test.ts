/** The paged list client (issue #31): fetchTransactions hands the envelope
 * through and puts the page size and cursor on the query string. */
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { request } from './transport'
import {
  createTransaction,
  fetchTransactions,
  PAGE_LIMIT,
  undoTransaction,
  updateTransaction,
  type Transaction,
} from './transactions'

vi.mock('./transport', () => ({
  request: vi.fn(),
}))

const requestMock = vi.mocked(request)

function jsonResponse(body: unknown): Response {
  return { json: async () => body } as Response
}

const transaction = {
  id: 1,
  type: 'expense',
  amount: '4.50',
  date: '2026-08-01',
  wallet_id: 1,
  source_wallet_id: null,
  destination_wallet_id: null,
  category_id: null,
  description: 'Coffee',
  latitude: null,
  longitude: null,
  warning: false,
  created_at: '2026-08-01T10:00:00Z',
}

beforeEach(() => {
  requestMock.mockReset()
})

describe('fetchTransactions', () => {
  it('sends the page size and cursor as query parameters', async () => {
    requestMock.mockResolvedValue(
      jsonResponse({ items: [transaction], next_cursor: 'opaque-cursor' }),
    )

    await fetchTransactions('token', {}, 50, 'opaque-cursor')

    expect(requestMock).toHaveBeenCalledWith(
      '/transactions?limit=50&cursor=opaque-cursor',
      expect.objectContaining({ token: 'token' }),
    )
  })

  it('returns the envelope untouched', async () => {
    const envelope = { items: [transaction], next_cursor: null }
    requestMock.mockResolvedValue(jsonResponse(envelope))

    const page = await fetchTransactions('token')

    expect(page).toEqual(envelope)
  })

  it('defaults to the standard page size', async () => {
    requestMock.mockResolvedValue(jsonResponse({ items: [], next_cursor: null }))

    await fetchTransactions('token')

    expect(requestMock).toHaveBeenCalledWith(
      `/transactions?limit=${PAGE_LIMIT}`,
      expect.anything(),
    )
  })

  it('sends q on the query string when it is non-blank (ADR-0009)', async () => {
    requestMock.mockResolvedValue(jsonResponse({ items: [], next_cursor: null }))

    await fetchTransactions('token', { q: 'coffee', walletId: 3 })

    expect(requestMock).toHaveBeenCalledWith(
      '/transactions?wallet_id=3&q=coffee&limit=50',
      expect.anything(),
    )
  })

  it('sends the type and Uncategorized filters under the backend names (issue #136)', async () => {
    requestMock.mockResolvedValue(jsonResponse({ items: [], next_cursor: null }))

    await fetchTransactions('token', { type: 'opening_balance' })
    await fetchTransactions('token', { type: 'income', uncategorized: true })

    expect(requestMock).toHaveBeenNthCalledWith(
      1,
      '/transactions?type=opening_balance&limit=50',
      expect.anything(),
    )
    expect(requestMock).toHaveBeenNthCalledWith(
      2,
      '/transactions?type=income&uncategorized=true&limit=50',
      expect.anything(),
    )
  })

  it('omits q when it is blank or whitespace-only', async () => {
    requestMock.mockResolvedValue(jsonResponse({ items: [], next_cursor: null }))

    await fetchTransactions('token', { q: '' })
    await fetchTransactions('token', { q: '   ' })

    expect(requestMock).toHaveBeenNthCalledWith(
      1,
      `/transactions?limit=${PAGE_LIMIT}`,
      expect.anything(),
    )
    expect(requestMock).toHaveBeenNthCalledWith(
      2,
      `/transactions?limit=${PAGE_LIMIT}`,
      expect.anything(),
    )
  })
})

describe('createTransaction', () => {
  it('sends the Place reference alongside the coordinates (ADR-0005)', async () => {
    requestMock.mockResolvedValue(jsonResponse(transaction))

    await createTransaction('token', {
      type: 'expense',
      amount: '4.50',
      date: '2026-08-01',
      walletId: 1,
      categoryId: null,
      links: [],
      description: '',
      latitude: '41.9028',
      longitude: '12.4964',
      place_name: 'Esselunga',
      place_id: 'ChIJN1t_tDeuEmsRUsoyG83frY4',
    })

    expect(requestMock).toHaveBeenCalledWith(
      '/transactions',
      expect.objectContaining({
        method: 'POST',
        json: expect.objectContaining({
          latitude: '41.9028',
          longitude: '12.4964',
          place_name: 'Esselunga',
          place_id: 'ChIJN1t_tDeuEmsRUsoyG83frY4',
        }),
      }),
    )
  })
})

describe('updateTransaction', () => {
  it('clears the Place when the payload carries nulls', async () => {
    requestMock.mockResolvedValue(jsonResponse(transaction))

    await updateTransaction('token', 7, {
      amount: '4.50',
      date: '2026-08-01',
      description: '',
      latitude: '41.9028',
      longitude: '12.4964',
      place_name: null,
      place_id: null,
    })

    expect(requestMock).toHaveBeenCalledWith(
      '/transactions/7',
      expect.objectContaining({
        method: 'PATCH',
        json: expect.objectContaining({ place_name: null, place_id: null }),
      }),
    )
  })
})

describe('undoTransaction', () => {
  const undoBody = async (kept: object) => {
    requestMock.mockResolvedValue(jsonResponse(transaction))
    await undoTransaction('token', { ...transaction, ...kept } as Transaction)
    return requestMock.mock.calls[0][1].json
  }

  it('sends back the mark of a Transfer the Shared Expense form wrote (issue #153)', async () => {
    expect(await undoBody({ type: 'transfer', is_share: true })).toMatchObject({
      is_share: true,
    })
  })

  it('restores a Transaction that never carried the mark as one typed by hand', async () => {
    expect(await undoBody({})).toMatchObject({ is_share: false })
  })

  it('sends back the key of the mirrored pair, so the pair comes back (issue #158)', async () => {
    expect(await undoBody({ mirror_key: 'abc123' })).toMatchObject({ mirror_key: 'abc123' })
    requestMock.mockClear()
    expect(await undoBody({})).toMatchObject({ mirror_key: null })
  })

  it('never sends the read-only mirror fields back', async () => {
    const body = await undoBody({ mirror_role: 'origin', mirror_state: 'approved' })
    expect(body).not.toHaveProperty('mirror_role')
    expect(body).not.toHaveProperty('mirror_state')
  })
})

// --- Several Recurring links (ADR-0041, issue #165) -------------------

describe('Recurring links on the wire (issue #165)', () => {
  const input = {
    type: 'expense' as const,
    amount: '200.00',
    date: '2026-08-01',
    walletId: 1,
    categoryId: null,
    description: '',
    latitude: null,
    longitude: null,
    place_name: null,
    place_id: null,
  }

  it('a create sends its links in order, each naming a definition', async () => {
    requestMock.mockResolvedValue(jsonResponse(transaction))

    await createTransaction('token', {
      ...input,
      links: [{ definitionId: 11 }, { definitionId: 12 }, { definitionId: 11 }],
    })

    expect(requestMock).toHaveBeenCalledWith(
      '/transactions',
      expect.objectContaining({
        json: expect.objectContaining({
          links: [{ definition_id: 11 }, { definition_id: 12 }, { definition_id: 11 }],
        }),
      }),
    )
  })

  it('a Transfer sends its links too', async () => {
    requestMock.mockResolvedValue(jsonResponse(transaction))

    await createTransaction('token', {
      type: 'transfer',
      amount: '200.00',
      date: '2026-08-01',
      sourceWalletId: 3,
      destinationWalletId: 1,
      links: [{ definitionId: 11 }],
      description: '',
      latitude: null,
      longitude: null,
      place_name: null,
      place_id: null,
    })

    expect(requestMock).toHaveBeenCalledWith(
      '/transactions',
      expect.objectContaining({
        json: expect.objectContaining({ links: [{ definition_id: 11 }] }),
      }),
    )
  })

  it('an edit names kept links by id and new ones by definition, or leaves the list out', async () => {
    requestMock.mockResolvedValue(jsonResponse(transaction))

    await updateTransaction('token', 7, {
      amount: '4.50',
      date: '2026-08-01',
      description: '',
      links: [{ linkId: 91 }, { definitionId: 12 }],
    })
    await updateTransaction('token', 7, { amount: '4.50', date: '2026-08-02', description: '' })

    expect(requestMock.mock.calls[0][1]?.json).toMatchObject({
      links: [{ link_id: 91 }, { definition_id: 12 }],
    })
    expect(requestMock.mock.calls[1][1]?.json).not.toHaveProperty('links')
  })

  it('an Undo sends every link back as it was kept', async () => {
    const links = [
      { id: 91, kind: 'cost' as const, definition_id: 11, occurrence_date: '2026-08-01' },
      { id: 92, kind: 'cost' as const, definition_id: 12, occurrence_date: '2026-08-01' },
    ]
    requestMock.mockResolvedValue(jsonResponse({ ...transaction, links }))

    await undoTransaction('token', { ...transaction, links } as unknown as Transaction)

    expect(requestMock).toHaveBeenCalledWith(
      '/transactions/undo',
      expect.objectContaining({ json: expect.objectContaining({ id: transaction.id, links }) }),
    )
  })
})
