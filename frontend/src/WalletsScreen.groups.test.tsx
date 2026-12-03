/** The Groups section of the Wallets screen (issue #139): the Groups the
 * Account has a claim in sit below the Wallets they are made of, a Group
 * opens into its own page — replacing the list, not a tab — and creating
 * one asks for the Group's name and the creator's own name in it, the
 * first Member. The API barrel is mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'
import { WalletsScreen } from './WalletsScreen'
import type { Group, Wallet } from './api'
import { createGroup, fetchGroup, fetchGroups, fetchWallets } from './api'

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
      error instanceof ApiError && error.status === 409 ? conflict : fallback,
    formatEuros,
    formatSignedEuros,
    fetchWallets: vi.fn(),
    fetchCategories: vi.fn(async () => []),
    unfreezeWallet: vi.fn(),
    fetchGroups: vi.fn(),
    fetchGroup: vi.fn(),
    createGroup: vi.fn(),
    addGroupMember: vi.fn(),
    renameGroupMember: vi.fn(),
    removeGroupMember: vi.fn(),
  }
})

const fetchWalletsMock = vi.mocked(fetchWallets)
const fetchGroupsMock = vi.mocked(fetchGroups)
const fetchGroupMock = vi.mocked(fetchGroup)
const createGroupMock = vi.mocked(createGroup)

const wallets: Wallet[] = [
  { id: 1, name: 'Marco', type: 'contact', balance: '0.00', frozen: false, created_at: '2026-08-01T10:00:00Z' },
]

const sardinia: Group = {
  id: 7,
  name: 'Sardinia',
  invitation_token: 'tok-7',
  members: [
    { id: 70, name: 'Ame', position: 0, claimed: true, is_me: true, wallet_id: null, match_wallet_id: null },
    { id: 71, name: 'Marco', position: 1, claimed: false, is_me: false, wallet_id: 1, match_wallet_id: null },
  ],
}

beforeEach(() => {
  fetchWalletsMock.mockResolvedValue(wallets)
  fetchGroupsMock.mockResolvedValue([
    { id: 7, name: 'Sardinia', member_count: 2 },
    { id: 8, name: 'Flat', member_count: 1 },
  ])
  fetchGroupMock.mockResolvedValue(sardinia)
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('Wallets screen — Groups section (issue #139)', () => {
  it('lists the Groups I have a claim in, with their Member counts', async () => {
    renderWithIntl(<WalletsScreen />)

    const section = await screen.findByRole('region', { name: 'Groups' })
    const rows = await within(section).findAllByRole('listitem')
    expect(rows.map((row) => row.textContent)).toEqual(['Sardinia2 members', 'Flat1 member'])
    expect(fetchGroupsMock).toHaveBeenCalledWith('')
  })

  it('says so when there is no Group yet, even with no Wallet', async () => {
    fetchWalletsMock.mockResolvedValue([])
    fetchGroupsMock.mockResolvedValue([])

    renderWithIntl(<WalletsScreen />)

    const section = await screen.findByRole('region', { name: 'Groups' })
    expect(await within(section).findByText('No groups yet.')).toBeInTheDocument()
    expect(within(section).getByRole('button', { name: 'New group' })).toBeInTheDocument()
  })

  it('renders the section in Italian under Locale it', async () => {
    renderWithIntl(<WalletsScreen />, { locale: 'it' })

    const section = await screen.findByRole('region', { name: 'Gruppi' })
    expect(within(section).getByRole('button', { name: 'Nuovo gruppo' })).toBeInTheDocument()
    expect(await within(section).findByText('2 membri')).toBeInTheDocument()
    expect(within(section).getByText('1 membro')).toBeInTheDocument()
  })

  it('opens a Group into its own page and comes back to the Wallets', async () => {
    renderWithIntl(<WalletsScreen />)

    fireEvent.click(await screen.findByRole('button', { name: /Sardinia/ }))

    expect(await screen.findByRole('heading', { name: 'Sardinia' })).toBeInTheDocument()
    expect(fetchGroupMock).toHaveBeenCalledWith('', 7)
    // Its own page: the Wallets list is not on it.
    expect(screen.queryByRole('heading', { name: 'Wallets' })).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Groups' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Back to wallets' }))

    expect(await screen.findByRole('heading', { name: 'Wallets' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Sardinia' })).not.toBeInTheDocument()
  })

  it('shows on coming back the Contact Wallets that opening the Group created (issue #140)', async () => {
    renderWithIntl(<WalletsScreen />)
    fireEvent.click(await screen.findByRole('button', { name: /Sardinia/ }))
    await screen.findByRole('heading', { name: 'Sardinia' })
    // Opening the Group gave me a Contact Wallet for a Member someone else
    // added: the list behind must not stay as it was loaded.
    fetchWalletsMock.mockResolvedValue([
      ...wallets,
      { id: 2, name: 'Chiara', type: 'contact', balance: '0.00', frozen: false, created_at: '2026-08-01T10:00:00Z', groups: [{ id: 7, name: 'Sardinia' }] },
    ])

    fireEvent.click(screen.getByRole('button', { name: 'Back to wallets' }))

    expect(await screen.findByText('Contact · Sardinia')).toBeInTheDocument()
  })

  it('creates a Group with its name and my name in it, then opens its page', async () => {
    const created: Group = {
      id: 9,
      name: 'Trip',
      invitation_token: 'tok-9',
      members: [
        { id: 90, name: 'Ame', position: 0, claimed: true, is_me: true, wallet_id: null, match_wallet_id: null },
      ],
    }
    createGroupMock.mockResolvedValue(created)
    fetchGroupMock.mockResolvedValue(created)
    renderWithIntl(<WalletsScreen />)

    fireEvent.click(await screen.findByRole('button', { name: 'New group' }))
    const dialog = screen.getByRole('dialog', { name: 'New group' })
    fireEvent.change(within(dialog).getByLabelText('Group name'), { target: { value: ' Trip ' } })
    fireEvent.change(within(dialog).getByLabelText('Your name in the group'), {
      target: { value: 'Ame' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Create group' }))

    await waitFor(() =>
      expect(createGroupMock).toHaveBeenCalledWith('', { name: 'Trip', memberName: 'Ame' }),
    )
    expect(await screen.findByRole('heading', { name: 'Trip' })).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('reveals Field Errors on Save and creates nothing while a name is missing', async () => {
    renderWithIntl(<WalletsScreen />)

    fireEvent.click(await screen.findByRole('button', { name: 'New group' }))
    const dialog = screen.getByRole('dialog', { name: 'New group' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Create group' }))

    expect(within(dialog).getAllByText('Enter a name')).toHaveLength(2)
    expect(within(dialog).getByLabelText('Group name')).toHaveAttribute('aria-invalid', 'true')
    expect(createGroupMock).not.toHaveBeenCalled()
  })

  it('keeps the form open with an error when the Group cannot be created', async () => {
    createGroupMock.mockRejectedValue(new Error('boom'))
    renderWithIntl(<WalletsScreen />)

    fireEvent.click(await screen.findByRole('button', { name: 'New group' }))
    const dialog = screen.getByRole('dialog', { name: 'New group' })
    fireEvent.change(within(dialog).getByLabelText('Group name'), { target: { value: 'Trip' } })
    fireEvent.change(within(dialog).getByLabelText('Your name in the group'), {
      target: { value: 'Ame' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Create group' }))

    expect(await within(dialog).findByText('Could not create the group.')).toBeInTheDocument()
  })
})
