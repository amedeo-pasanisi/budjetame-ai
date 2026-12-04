/** A Group's page: leaving the Group (issue #145, ADR-0037). An Account
 * leaves by releasing its claim — a second tap confirms — and is taken
 * back to its Wallets; nobody can delete a Group. The API barrel is
 * mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'
import { GroupScreen } from './GroupScreen'
import type { Group } from './api'
import { fetchGroup, fetchWallets, leaveGroup } from './api'

vi.mock('./api', () => ({
  TOKEN_KEY: 'budjetame.token',
  fetchWallets: vi.fn(),
  fetchCategories: vi.fn(async () => []),
  fetchGroup: vi.fn(),
  leaveGroup: vi.fn(),
  revokeGroupInvitation: vi.fn(),
}))

const fetchWalletsMock = vi.mocked(fetchWallets)
const fetchGroupMock = vi.mocked(fetchGroup)
const leaveGroupMock = vi.mocked(leaveGroup)

const group: Group = {
  id: 7,
  name: 'Sardinia',
  invitation_token: 'tok-1',
  members: [
    { id: 70, name: 'Ame', position: 0, claimed: true, is_me: true, wallet_id: null, match_wallet_id: null },
    { id: 71, name: 'Zoe', position: 1, claimed: false, is_me: false, wallet_id: 3, match_wallet_id: null },
    { id: 72, name: 'Bea', position: 2, claimed: true, is_me: false, wallet_id: 5, match_wallet_id: null },
  ],
}

// Nobody but me has joined: my leaving ends the Group.
const onlyMe: Group = {
  ...group,
  members: group.members.map((member) => ({ ...member, claimed: member.is_me })),
}

const leaving = () => screen.getByRole('region', { name: /Leave group|Esci dal gruppo/ })

beforeEach(() => {
  fetchWalletsMock.mockResolvedValue([])
  fetchGroupMock.mockResolvedValue(group)
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('Group page: leaving the Group (issue #145)', () => {
  it('leaves on the second tap and goes back to the wallets', async () => {
    leaveGroupMock.mockResolvedValue(undefined)
    const onBack = vi.fn()
    renderWithIntl(<GroupScreen groupId={7} onBack={onBack} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    expect(
      within(leaving()).getByText(
        'Your name stays in the group with its shares. You keep your wallets and transactions.',
      ),
    ).toBeInTheDocument()
    fireEvent.click(within(leaving()).getByRole('button', { name: 'Leave group' }))
    // The first tap only says what leaving means.
    expect(leaveGroupMock).not.toHaveBeenCalled()
    expect(
      within(leaving()).getByText(
        'You will no longer see this group, and its pending drafts are removed. You can come back through the invitation link.',
      ),
    ).toBeInTheDocument()
    fireEvent.click(within(leaving()).getByRole('button', { name: 'Tap again to leave' }))

    await waitFor(() => expect(leaveGroupMock).toHaveBeenCalledWith('', 7))
    await waitFor(() => expect(onBack).toHaveBeenCalledTimes(1))
  })

  it('says that the group ends when nobody else has joined', async () => {
    fetchGroupMock.mockResolvedValue(onlyMe)
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    fireEvent.click(within(leaving()).getByRole('button', { name: 'Leave group' }))

    expect(
      within(leaving()).getByText(
        'Nobody else has joined: the group will be removed for good. Your wallets and transactions stay.',
      ),
    ).toBeInTheDocument()
  })

  it('stays on the page and says so when leaving fails', async () => {
    leaveGroupMock.mockRejectedValue(new Error('boom'))
    const onBack = vi.fn()
    renderWithIntl(<GroupScreen groupId={7} onBack={onBack} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    fireEvent.click(within(leaving()).getByRole('button', { name: 'Leave group' }))
    fireEvent.click(within(leaving()).getByRole('button', { name: 'Tap again to leave' }))

    expect(await within(leaving()).findByText('Could not leave the group.')).toBeInTheDocument()
    expect(onBack).not.toHaveBeenCalled()
    // Back to the first step: nothing is left half-confirmed.
    expect(within(leaving()).getByRole('button', { name: 'Leave group' })).toBeInTheDocument()
  })

  it('offers no way to delete the group', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    expect(screen.queryByRole('button', { name: /delete/i })).not.toBeInTheDocument()
  })

  it('renders in Italian under Locale it', async () => {
    fetchGroupMock.mockResolvedValue(onlyMe)
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />, { locale: 'it' })
    await screen.findByRole('heading', { name: 'Sardinia' })

    expect(
      within(leaving()).getByText(
        'Il tuo nome resta nel gruppo con le sue quote. Tieni i tuoi portafogli e le tue transazioni.',
      ),
    ).toBeInTheDocument()
    fireEvent.click(within(leaving()).getByRole('button', { name: 'Esci dal gruppo' }))
    expect(
      within(leaving()).getByRole('button', { name: 'Tocca di nuovo per uscire' }),
    ).toBeInTheDocument()
    expect(
      within(leaving()).getByText(
        'Nessun altro è iscritto: il gruppo verrà eliminato definitivamente. I tuoi portafogli e le tue transazioni restano.',
      ),
    ).toBeInTheDocument()
  })
})
