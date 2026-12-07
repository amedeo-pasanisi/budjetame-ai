/** The Occurrences the next links would pay, on the wire (issue #166): the
 * count and the links the edit in progress frees go on the query string
 * of the definition's own resource. */
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { request } from './transport'
import { recurringDefinitionApi } from './recurringDefinitions'

vi.mock('./transport', () => ({
  request: vi.fn(),
}))

const requestMock = vi.mocked(request)

beforeEach(() => {
  requestMock.mockReset()
  requestMock.mockResolvedValue({
    json: async () => ['2030-03-01', '2030-05-01'],
  } as Response)
})

describe('fetchNextUnpaidOccurrences', () => {
  it('asks the definition for the next count Occurrences, naming the freed links', async () => {
    const api = recurringDefinitionApi('recurring-incomes', 'recurring income')

    const dates = await api.fetchNextUnpaidOccurrences('token', 11, 2, [91, 92])

    expect(dates).toEqual(['2030-03-01', '2030-05-01'])
    expect(requestMock).toHaveBeenCalledWith(
      '/recurring-incomes/11/next-unpaid-occurrences?count=2&freed_link_id=91&freed_link_id=92',
      expect.objectContaining({ token: 'token' }),
    )
  })

  it('names no freed link when there is none', async () => {
    const api = recurringDefinitionApi('recurring-costs', 'recurring cost')

    await api.fetchNextUnpaidOccurrences('token', 7, 3)

    expect(requestMock).toHaveBeenCalledWith(
      '/recurring-costs/7/next-unpaid-occurrences?count=3',
      expect.anything(),
    )
  })
})
