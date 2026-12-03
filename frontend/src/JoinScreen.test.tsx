/** The join step behind a Group's invitation link (issue #140, ADR-0037):
 * before joining it shows the Group's name and its unclaimed Member names
 * only; the Account claims one of them or adds itself under a name it
 * types. Field Errors appear on the Join tap only (ADR-0029). The API
 * barrel is mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'
import { JoinScreen } from './JoinScreen'
import type { Group, GroupInvitation } from './api'
import { ApiError, fetchGroupInvitation, joinGroup } from './api'

vi.mock('./api', () => {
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
    fetchGroupInvitation: vi.fn(),
    joinGroup: vi.fn(),
  }
})

const fetchGroupInvitationMock = vi.mocked(fetchGroupInvitation)
const joinGroupMock = vi.mocked(joinGroup)

const invitation: GroupInvitation = {
  group_name: 'Sardinia',
  unclaimed_members: [
    { id: 71, name: 'Marco' },
    { id: 72, name: 'Chiara' },
  ],
  joined_group_id: null,
}

const joined: Group = { id: 7, name: 'Sardinia', invitation_token: 'tok-1', members: [] }

function renderJoin(locale: 'en' | 'it' = 'en') {
  const onJoined = vi.fn()
  const onCancel = vi.fn()
  renderWithIntl(<JoinScreen invitationToken="tok-1" onJoined={onJoined} onCancel={onCancel} />, {
    locale,
  })
  return { onJoined, onCancel }
}

beforeEach(() => {
  fetchGroupInvitationMock.mockResolvedValue(invitation)
  joinGroupMock.mockResolvedValue(joined)
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('Join step (issue #140)', () => {
  it('shows the Group name and its unclaimed Members, and nothing else to pick', async () => {
    renderJoin()

    expect(await screen.findByText('You have been invited to Sardinia.')).toBeInTheDocument()
    expect(fetchGroupInvitationMock).toHaveBeenCalledWith('', 'tok-1')
    expect(screen.getAllByRole('radio').map((radio) => radio.parentElement?.textContent)).toEqual([
      'Marco',
      'Chiara',
      'I am not in the list',
    ])
  })

  it('joins by claiming the unclaimed Member I pick', async () => {
    const { onJoined } = renderJoin()

    fireEvent.click(await screen.findByRole('radio', { name: 'Chiara' }))
    fireEvent.click(screen.getByRole('button', { name: 'Join group' }))

    await waitFor(() => expect(joinGroupMock).toHaveBeenCalledWith('', 'tok-1', { memberId: 72 }))
    await waitFor(() => expect(onJoined).toHaveBeenCalledWith(7))
  })

  it('joins under a new name when I am not in the list', async () => {
    const { onJoined } = renderJoin()

    fireEvent.click(await screen.findByRole('radio', { name: 'I am not in the list' }))
    fireEvent.change(screen.getByLabelText('Your name in the group'), {
      target: { value: ' Zoe ' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Join group' }))

    await waitFor(() => expect(joinGroupMock).toHaveBeenCalledWith('', 'tok-1', { name: 'Zoe' }))
    await waitFor(() => expect(onJoined).toHaveBeenCalledWith(7))
  })

  it('asks only for my name when every Member is already claimed', async () => {
    fetchGroupInvitationMock.mockResolvedValue({ ...invitation, unclaimed_members: [] })
    renderJoin()

    expect(await screen.findByLabelText('Your name in the group')).toBeInTheDocument()
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
  })

  it('says what is missing on Join, without calling the API', async () => {
    renderJoin()

    fireEvent.click(await screen.findByRole('button', { name: 'Join group' }))
    expect(screen.getByText('Pick your name or add yourself.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('radio', { name: 'I am not in the list' }))
    fireEvent.click(screen.getByRole('button', { name: 'Join group' }))
    expect(screen.getByText('Enter a name')).toBeInTheDocument()
    expect(joinGroupMock).not.toHaveBeenCalled()
  })

  it('says a typed name is taken when the server refuses it', async () => {
    joinGroupMock.mockRejectedValue(new ApiError('taken', 409))
    renderJoin()

    fireEvent.click(await screen.findByRole('radio', { name: 'I am not in the list' }))
    fireEvent.change(screen.getByLabelText('Your name in the group'), { target: { value: 'Ame' } })
    fireEvent.click(screen.getByRole('button', { name: 'Join group' }))

    expect(
      await screen.findByText('A member with this name is already in the group.'),
    ).toBeInTheDocument()
  })

  it('reloads the names when the one I picked was claimed in the meantime', async () => {
    joinGroupMock.mockRejectedValue(new ApiError('claimed', 422))
    renderJoin()

    fireEvent.click(await screen.findByRole('radio', { name: 'Marco' }))
    fetchGroupInvitationMock.mockResolvedValue({
      ...invitation,
      unclaimed_members: [{ id: 72, name: 'Chiara' }],
    })
    fireEvent.click(screen.getByRole('button', { name: 'Join group' }))

    expect(
      await screen.findByText('Someone else has just joined under this name. Pick again.'),
    ).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.queryByRole('radio', { name: 'Marco' })).not.toBeInTheDocument(),
    )
  })

  it('leads straight to the Group when I am already in it', async () => {
    fetchGroupInvitationMock.mockResolvedValue({
      group_name: 'Sardinia',
      unclaimed_members: [{ id: 72, name: 'Chiara' }],
      joined_group_id: 7,
    })
    const { onJoined } = renderJoin()

    expect(await screen.findByText('You are already in Sardinia.')).toBeInTheDocument()
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Open the group' }))
    expect(onJoined).toHaveBeenCalledWith(7)
  })

  it('says a revoked link is no longer valid and leads on to the app', async () => {
    fetchGroupInvitationMock.mockRejectedValue(new ApiError('Invitation not found', 403))
    const { onCancel } = renderJoin()

    expect(
      await screen.findByText('This invitation link is no longer valid. Ask for a new one.'),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Continue to the app' }))
    expect(onCancel).toHaveBeenCalled()
  })

  it('can be declined', async () => {
    const { onCancel } = renderJoin()

    fireEvent.click(await screen.findByRole('button', { name: 'Not now' }))
    expect(onCancel).toHaveBeenCalled()
    expect(joinGroupMock).not.toHaveBeenCalled()
  })

  it('renders in Italian under Locale it', async () => {
    renderJoin('it')

    expect(await screen.findByText('Hai ricevuto un invito a Sardinia.')).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'Non sono nella lista' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Entra nel gruppo' }))
    expect(screen.getByText('Scegli il tuo nome o aggiungiti.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Non ora' })).toBeInTheDocument()
  })
})
