/** A Group's page (issue #139, ADR-0037/0038): its Members in the Group's
 * Member order, each a name and whether an Account claimed it, and the
 * Member modal — add by picking one of my Contact Wallets or by typing a
 * new name, rename, remove. Field Errors appear on Save only (ADR-0029).
 * The API barrel is mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'
import { GroupScreen } from './GroupScreen'
import type { Group, Wallet } from './api'
import {
  ApiError,
  addGroupMember,
  fetchGroup,
  fetchWallets,
  removeGroupMember,
  renameGroupMember,
} from './api'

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
    apiErrorMessage: (error: unknown, conflict: string, fallback: string) =>
      error instanceof ApiError && error.status === 409 ? conflict : fallback,
    fetchWallets: vi.fn(),
    fetchGroup: vi.fn(),
    addGroupMember: vi.fn(),
    renameGroupMember: vi.fn(),
    removeGroupMember: vi.fn(),
  }
})

const fetchWalletsMock = vi.mocked(fetchWallets)
const fetchGroupMock = vi.mocked(fetchGroup)
const addGroupMemberMock = vi.mocked(addGroupMember)
const renameGroupMemberMock = vi.mocked(renameGroupMember)
const removeGroupMemberMock = vi.mocked(removeGroupMember)

const createdAt = '2026-08-01T10:00:00Z'
const wallet = (id: number, name: string, type: Wallet['type'] = 'contact'): Wallet => ({
  id,
  name,
  type,
  balance: '0.00',
  frozen: false,
  created_at: createdAt,
})

// Zoe is already a Member (wallet 3); Marco and Anna can still be picked;
// Intesa is not a Contact Wallet.
const wallets: Wallet[] = [
  wallet(1, 'Marco'),
  wallet(2, 'Intesa', 'checking'),
  wallet(3, 'Zoe'),
  wallet(4, 'Anna'),
]

// Member order is the Group's, not alphabetical: Zoe was added before Bea.
const group: Group = {
  id: 7,
  name: 'Sardinia',
  members: [
    { id: 70, name: 'Ame', position: 0, claimed: true, is_me: true, wallet_id: null },
    { id: 71, name: 'Zoe', position: 1, claimed: false, is_me: false, wallet_id: 3 },
    { id: 72, name: 'Bea', position: 4, claimed: true, is_me: false, wallet_id: null },
  ],
}

const withMember = (name: string, walletId: number): Group => ({
  ...group,
  members: [
    ...group.members,
    { id: 73, name, position: 5, claimed: false, is_me: false, wallet_id: walletId },
  ],
})

const memberRows = () =>
  within(screen.getByRole('region', { name: /Members|Membri/ }))
    .getAllByRole('listitem')
    .map((row) => row.textContent)

async function openAddMember() {
  fireEvent.click(await screen.findByRole('button', { name: 'Add member' }))
  return screen.getByRole('dialog', { name: 'Add member' })
}

async function openEditMember(name: string) {
  fireEvent.click(await screen.findByRole('button', { name: `Edit ${name}` }))
  return screen.getByRole('dialog', { name: 'Edit member' })
}

beforeEach(() => {
  fetchWalletsMock.mockResolvedValue(wallets)
  fetchGroupMock.mockResolvedValue(group)
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('Group page (issue #139)', () => {
  it('shows the Members in Member order, each with its claim', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)

    expect(await screen.findByRole('heading', { name: 'Sardinia' })).toBeInTheDocument()
    expect(memberRows()).toEqual(['AmeYou✎', 'ZoeNot joined yet✎', 'BeaJoined✎'])
    expect(fetchGroupMock).toHaveBeenCalledWith('', 7)
  })

  it('renders in Italian under Locale it', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />, { locale: 'it' })

    expect(await screen.findByRole('button', { name: 'Aggiungi membro' })).toBeInTheDocument()
    expect(memberRows()).toEqual(['AmeTu✎', 'ZoeNon ancora iscritto✎', 'BeaIscritto✎'])
    expect(screen.getByRole('button', { name: 'Torna ai portafogli' })).toBeInTheDocument()
  })

  it('says so when the Group cannot be loaded, and still leads back', async () => {
    fetchGroupMock.mockRejectedValue(new Error('403'))
    const onBack = vi.fn()
    renderWithIntl(<GroupScreen groupId={7} onBack={onBack} />)

    expect(await screen.findByText('Could not load this group.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Back to wallets' }))
    expect(onBack).toHaveBeenCalled()
  })

  it('adds a Member by picking one of my Contact Wallets not yet in the Group', async () => {
    addGroupMemberMock.mockResolvedValue(withMember('Marco', 1))
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)

    const dialog = await openAddMember()
    const picker = within(dialog).getByLabelText('Contact')
    // Only active Contact Wallets that stand for no Member here, A→Z.
    expect(within(picker).getAllByRole('option').map((option) => option.textContent)).toEqual([
      'New contact…',
      'Anna',
      'Marco',
    ])
    fireEvent.change(picker, { target: { value: '1' } })
    // A picked Wallet brings its own name: nothing to type.
    expect(within(dialog).queryByLabelText('Name')).not.toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add member' }))

    await waitFor(() => expect(addGroupMemberMock).toHaveBeenCalledWith('', 7, { walletId: 1 }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(memberRows()).toEqual([
      'AmeYou✎',
      'ZoeNot joined yet✎',
      'BeaJoined✎',
      'MarcoNot joined yet✎',
    ])
  })

  it('adds a Member by typing a new name', async () => {
    addGroupMemberMock.mockResolvedValue(withMember('Chiara', 9))
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)

    const dialog = await openAddMember()
    fireEvent.change(within(dialog).getByLabelText('Name'), { target: { value: ' Chiara ' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add member' }))

    await waitFor(() =>
      expect(addGroupMemberMock).toHaveBeenCalledWith('', 7, { name: 'Chiara' }),
    )
    await waitFor(() => expect(memberRows()).toHaveLength(4))
  })

  it('refuses a typed name that is one of my Contact Wallets, pointing at picking it', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)

    const dialog = await openAddMember()
    fireEvent.change(within(dialog).getByLabelText('Name'), { target: { value: 'marco' } })
    // Field Errors appear on Save only (ADR-0029).
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add member' }))

    expect(within(dialog).getByRole('alert')).toHaveTextContent(
      'You already have a Contact wallet named Marco: pick it from the list instead.',
    )
    expect(within(dialog).getByLabelText('Name')).toHaveAttribute('aria-invalid', 'true')
    expect(addGroupMemberMock).not.toHaveBeenCalled()
  })

  it('refuses an empty name and a name a Member already has', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)

    const dialog = await openAddMember()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add member' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Enter a name')

    fireEvent.change(within(dialog).getByLabelText('Name'), { target: { value: 'BEA' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add member' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent(
      'A member with this name is already in the group.',
    )
    expect(addGroupMemberMock).not.toHaveBeenCalled()
  })

  it('shows the conflict message when the server refuses the name', async () => {
    addGroupMemberMock.mockRejectedValue(new ApiError('Could not add member', 409))
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)

    const dialog = await openAddMember()
    // Intesa is a Wallet of another type: only the server knows it clashes.
    fireEvent.change(within(dialog).getByLabelText('Name'), { target: { value: 'Intesa' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Add member' }))

    expect(
      await within(dialog).findByText(
        'This name is already used by a member or by one of your wallets.',
      ),
    ).toBeInTheDocument()
    expect(memberRows()).toHaveLength(3)
  })

  it('renames a Member', async () => {
    renameGroupMemberMock.mockResolvedValue({
      ...group,
      members: group.members.map((member) =>
        member.id === 71 ? { ...member, name: 'Zoe R.' } : member,
      ),
    })
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)

    const dialog = await openEditMember('Zoe')
    const name = within(dialog).getByLabelText('Name')
    expect(name).toHaveValue('Zoe')
    // Renaming is about the name only: no Contact picker.
    expect(within(dialog).queryByLabelText('Contact')).not.toBeInTheDocument()
    fireEvent.change(name, { target: { value: 'Zoe R.' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(renameGroupMemberMock).toHaveBeenCalledWith('', 7, 71, 'Zoe R.'))
    await waitFor(() => expect(memberRows()[1]).toBe('Zoe R.Not joined yet✎'))
  })

  it('lets a Member keep its name with another case, and refuses another Member\'s name', async () => {
    renameGroupMemberMock.mockResolvedValue(group)
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)

    const dialog = await openEditMember('Zoe')
    fireEvent.change(within(dialog).getByLabelText('Name'), { target: { value: 'ame' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent(
      'A member with this name is already in the group.',
    )
    expect(renameGroupMemberMock).not.toHaveBeenCalled()

    fireEvent.change(within(dialog).getByLabelText('Name'), { target: { value: 'ZOE' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(renameGroupMemberMock).toHaveBeenCalledWith('', 7, 71, 'ZOE'))
  })

  it('removes an unclaimed Member on the second tap', async () => {
    removeGroupMemberMock.mockResolvedValue(undefined)
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)

    const dialog = await openEditMember('Zoe')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove member' }))
    expect(removeGroupMemberMock).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tap again to remove' }))

    await waitFor(() => expect(removeGroupMemberMock).toHaveBeenCalledWith('', 7, 71))
    await waitFor(() => expect(memberRows()).toEqual(['AmeYou✎', 'BeaJoined✎']))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('offers no Remove for a Member an Account claimed', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)

    const mine = await openEditMember('Ame')
    expect(within(mine).queryByRole('button', { name: 'Remove member' })).not.toBeInTheDocument()
    fireEvent.click(within(mine).getByRole('button', { name: 'Cancel' }))

    const theirs = await openEditMember('Bea')
    expect(within(theirs).queryByRole('button', { name: 'Remove member' })).not.toBeInTheDocument()
  })

  it('keeps the Member and says so when the removal fails', async () => {
    removeGroupMemberMock.mockRejectedValue(new Error('boom'))
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)

    const dialog = await openEditMember('Zoe')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove member' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tap again to remove' }))

    expect(await within(dialog).findByText('Could not remove the member.')).toBeInTheDocument()
    expect(memberRows()).toHaveLength(3)
  })
})
