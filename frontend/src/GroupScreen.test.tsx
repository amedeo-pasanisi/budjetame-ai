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
  renameGroup,
  renameGroupMember,
  resolveGroupMember,
  revokeGroupInvitation,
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
    fetchCategories: vi.fn(async () => []),
    fetchGroup: vi.fn(),
    addGroupMember: vi.fn(),
    renameGroup: vi.fn(),
    renameGroupMember: vi.fn(),
    removeGroupMember: vi.fn(),
    resolveGroupMember: vi.fn(),
    revokeGroupInvitation: vi.fn(),
  }
})

const resolveGroupMemberMock = vi.mocked(resolveGroupMember)
const revokeGroupInvitationMock = vi.mocked(revokeGroupInvitation)

const fetchWalletsMock = vi.mocked(fetchWallets)
const fetchGroupMock = vi.mocked(fetchGroup)
const addGroupMemberMock = vi.mocked(addGroupMember)
const renameGroupMemberMock = vi.mocked(renameGroupMember)
const renameGroupMock = vi.mocked(renameGroup)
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
  wallet(5, 'Bea'),
]

// Member order is the Group's, not alphabetical: Zoe was added before Bea.
const group: Group = {
  id: 7,
  name: 'Sardinia',
  invitation_token: 'tok-1',
  members: [
    { id: 70, name: 'Ame', position: 0, claimed: true, is_me: true, wallet_id: null, match_wallet_id: null },
    { id: 71, name: 'Zoe', position: 1, claimed: false, is_me: false, wallet_id: 3, match_wallet_id: null },
    { id: 72, name: 'Bea', position: 4, claimed: true, is_me: false, wallet_id: 5, match_wallet_id: null },
  ],
}

const withMember = (
  name: string,
  walletId: number | null,
  matchWalletId: number | null = null,
): Group => ({
  ...group,
  members: [
    ...group.members,
    {
      id: 73,
      name,
      position: 5,
      claimed: false,
      is_me: false,
      wallet_id: walletId,
      match_wallet_id: matchWalletId,
    },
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

  it('renames the Group, for everyone in it', async () => {
    renameGroupMock.mockResolvedValue({ ...group, name: 'Sardinia 2026' })
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)

    fireEvent.click(await screen.findByRole('button', { name: 'Rename group' }))
    const dialog = screen.getByRole('dialog', { name: 'Rename group' })
    const name = within(dialog).getByLabelText('Group name')
    expect(name).toHaveValue('Sardinia')
    // The name is all a Group has to change: my own name in it is not asked.
    expect(within(dialog).queryByLabelText('Your name in the group')).not.toBeInTheDocument()
    fireEvent.change(name, { target: { value: ' Sardinia 2026 ' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(renameGroupMock).toHaveBeenCalledWith('', 7, 'Sardinia 2026'))
    expect(await screen.findByRole('heading', { name: 'Sardinia 2026' })).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('refuses an empty Group name on Save and says so when the rename fails', async () => {
    renameGroupMock.mockRejectedValue(new Error('boom'))
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Rename group' }))
    const dialog = screen.getByRole('dialog', { name: 'Rename group' })
    const name = within(dialog).getByLabelText('Group name')

    fireEvent.change(name, { target: { value: '  ' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(within(dialog).getByRole('alert')).toBeInTheDocument()
    expect(renameGroupMock).not.toHaveBeenCalled()

    fireEvent.change(name, { target: { value: 'Trip' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(await within(dialog).findByText('Could not rename the group.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Sardinia' })).toBeInTheDocument()
  })

  it('renames the Group in Italian under Locale it', async () => {
    renameGroupMock.mockRejectedValue(new Error('boom'))
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />, { locale: 'it' })

    fireEvent.click(await screen.findByRole('button', { name: 'Rinomina gruppo' }))
    const dialog = screen.getByRole('dialog', { name: 'Rinomina gruppo' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Salva' }))

    expect(await within(dialog).findByText('Impossibile rinominare il gruppo.')).toBeInTheDocument()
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

describe('Group page: the invitation link (issue #140)', () => {
  const invitation = () => screen.getByRole('region', { name: /Invitation link|Link di invito/ })
  const link = `${window.location.origin}/join?invite=tok-1`

  it('shows the link and copies it', async () => {
    const writeText = vi.fn(async () => {})
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    expect(within(invitation()).getByRole('textbox', { name: 'Invitation link' })).toHaveValue(link)
    fireEvent.click(within(invitation()).getByRole('button', { name: 'Copy link' }))

    await waitFor(() => expect(writeText).toHaveBeenCalledWith(link))
    expect(await within(invitation()).findByText('Copied')).toBeInTheDocument()
  })

  it('revokes on the second tap and shows the link that replaces it', async () => {
    revokeGroupInvitationMock.mockResolvedValue({ ...group, invitation_token: 'tok-2' })
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    fireEvent.click(within(invitation()).getByRole('button', { name: 'Revoke link' }))
    expect(revokeGroupInvitationMock).not.toHaveBeenCalled()
    fireEvent.click(within(invitation()).getByRole('button', { name: 'Tap again to revoke' }))

    await waitFor(() => expect(revokeGroupInvitationMock).toHaveBeenCalledWith('', 7))
    await waitFor(() =>
      expect(within(invitation()).getByRole('textbox', { name: 'Invitation link' })).toHaveValue(
        `${window.location.origin}/join?invite=tok-2`,
      ),
    )
    expect(within(invitation()).getByRole('button', { name: 'Revoke link' })).toBeInTheDocument()
  })

  it('keeps the link and says so when revoking fails', async () => {
    revokeGroupInvitationMock.mockRejectedValue(new Error('boom'))
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    fireEvent.click(within(invitation()).getByRole('button', { name: 'Revoke link' }))
    fireEvent.click(within(invitation()).getByRole('button', { name: 'Tap again to revoke' }))

    expect(await within(invitation()).findByText('Could not revoke the link.')).toBeInTheDocument()
    expect(within(invitation()).getByRole('textbox', { name: 'Invitation link' })).toHaveValue(link)
  })

  it('renders in Italian under Locale it', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />, { locale: 'it' })
    await screen.findByRole('heading', { name: 'Sardinia' })

    expect(within(invitation()).getByRole('button', { name: 'Copia link' })).toBeInTheDocument()
    fireEvent.click(within(invitation()).getByRole('button', { name: 'Revoca link' }))
    expect(
      within(invitation()).getByRole('button', { name: 'Tocca di nuovo per revocare' }),
    ).toBeInTheDocument()
  })
})

describe('Group page: a Member named like one of my Contact Wallets (issue #140)', () => {
  // Marco joined the Group from elsewhere; my Contact Wallet 1 is a Marco too.
  const unresolved = withMember('Marco', null, 1)
  const question = () => screen.getByRole('group', { name: /Marco/ })

  beforeEach(() => {
    fetchGroupMock.mockResolvedValue(unresolved)
  })

  it('asks whether it is the same person, and links my Wallet when it is', async () => {
    resolveGroupMemberMock.mockResolvedValue(withMember('Marco', 1))
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    expect(
      within(question()).getByText(
        'You already have a Contact wallet named Marco. Is Marco the same person?',
      ),
    ).toBeInTheDocument()
    fireEvent.click(within(question()).getByRole('button', { name: 'Same person' }))

    await waitFor(() =>
      expect(resolveGroupMemberMock).toHaveBeenCalledWith('', 7, 73, { walletId: 1 }),
    )
    await waitFor(() =>
      expect(screen.queryByRole('group', { name: /Marco/ })).not.toBeInTheDocument(),
    )
  })

  it('takes another Wallet name when it is someone else', async () => {
    resolveGroupMemberMock.mockResolvedValue(withMember('Marco', 9))
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    fireEvent.click(within(question()).getByRole('button', { name: 'Someone else' }))
    const name = within(question()).getByLabelText('Wallet name for Marco')
    // Field Errors on Save only: an empty name, then one a Wallet of mine has.
    fireEvent.click(within(question()).getByRole('button', { name: 'Create wallet' }))
    expect(within(question()).getByText('Enter a name')).toBeInTheDocument()
    fireEvent.change(name, { target: { value: 'intesa' } })
    fireEvent.click(within(question()).getByRole('button', { name: 'Create wallet' }))
    expect(
      within(question()).getByText('One of your wallets already has this name.'),
    ).toBeInTheDocument()
    expect(resolveGroupMemberMock).not.toHaveBeenCalled()

    fireEvent.change(name, { target: { value: ' Marco B. ' } })
    fireEvent.click(within(question()).getByRole('button', { name: 'Create wallet' }))

    await waitFor(() =>
      expect(resolveGroupMemberMock).toHaveBeenCalledWith('', 7, 73, { name: 'Marco B.' }),
    )
    await waitFor(() =>
      expect(screen.queryByRole('group', { name: /Marco/ })).not.toBeInTheDocument(),
    )
  })

  it('asks only for a Wallet name when no Contact Wallet of mine can be that person', async () => {
    fetchGroupMock.mockResolvedValue(withMember('Intesa', null))
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    const prompt = screen.getByRole('group', { name: /Intesa/ })
    expect(within(prompt).queryByRole('button', { name: 'Same person' })).not.toBeInTheDocument()
    expect(
      within(prompt).getByText(
        'One of your wallets is already named Intesa: type another name for this person\'s Contact wallet.',
      ),
    ).toBeInTheDocument()
    expect(within(prompt).getByLabelText('Wallet name for Intesa')).toBeInTheDocument()
  })

  it('shows the conflict message when the server refuses the name', async () => {
    resolveGroupMemberMock.mockRejectedValue(new ApiError('taken', 409))
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    fireEvent.click(within(question()).getByRole('button', { name: 'Someone else' }))
    fireEvent.change(within(question()).getByLabelText('Wallet name for Marco'), {
      target: { value: 'Frozen one' },
    })
    fireEvent.click(within(question()).getByRole('button', { name: 'Create wallet' }))

    expect(
      await within(question()).findByText('One of your wallets already has this name.'),
    ).toBeInTheDocument()
  })

  it('asks in Italian under Locale it', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />, { locale: 'it' })
    await screen.findByRole('heading', { name: 'Sardinia' })

    expect(
      within(question()).getByText(
        'Hai già un portafoglio Contatto chiamato Marco. Marco è la stessa persona?',
      ),
    ).toBeInTheDocument()
    expect(within(question()).getByRole('button', { name: 'Stessa persona' })).toBeInTheDocument()
    fireEvent.click(within(question()).getByRole('button', { name: "Un'altra persona" }))
    expect(within(question()).getByLabelText('Nome del portafoglio per Marco')).toBeInTheDocument()
  })
})

describe('Group page: a Member a Restore left without a Contact Wallet (issue #150)', () => {
  // Carla had a Contact Wallet of mine before the Restore; none of the
  // restored ones has her name.
  const unresolved = withMember('Carla', null)
  const question = () => screen.getByRole('group', { name: /Carla/ })

  beforeEach(() => {
    fetchGroupMock.mockResolvedValue(unresolved)
  })

  it('asks which of my Contact Wallets she is, offering the ones not yet in the Group', async () => {
    resolveGroupMemberMock.mockResolvedValue(withMember('Carla', 4))
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    expect(
      within(question()).getByText('Which of your Contact wallets is Carla?'),
    ).toBeInTheDocument()
    const select = within(question()).getByLabelText('Contact wallet')
    // Zoe and Bea already stand for Members; Intesa is not a Contact Wallet.
    expect(
      within(select)
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).toEqual(['Marco', 'Anna'])
    fireEvent.change(select, { target: { value: '4' } })
    fireEvent.click(within(question()).getByRole('button', { name: 'Link wallet' }))

    await waitFor(() =>
      expect(resolveGroupMemberMock).toHaveBeenCalledWith('', 7, 73, { walletId: 4 }),
    )
    await waitFor(() =>
      expect(screen.queryByRole('group', { name: /Carla/ })).not.toBeInTheDocument(),
    )
  })

  it('creates a new Contact Wallet instead, named after her unless I say otherwise', async () => {
    resolveGroupMemberMock.mockResolvedValue(withMember('Carla', 9))
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    fireEvent.click(within(question()).getByRole('button', { name: 'New wallet' }))
    expect(within(question()).getByLabelText('Wallet name for Carla')).toHaveValue('Carla')
    fireEvent.click(within(question()).getByRole('button', { name: 'Create wallet' }))

    await waitFor(() =>
      expect(resolveGroupMemberMock).toHaveBeenCalledWith('', 7, 73, { name: 'Carla' }),
    )
  })

  it('asks only for the new name when I have no Contact Wallet left to offer', async () => {
    fetchWalletsMock.mockResolvedValue([wallet(2, 'Intesa', 'checking'), wallet(3, 'Zoe'), wallet(5, 'Bea')])
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />)
    await screen.findByRole('heading', { name: 'Sardinia' })

    expect(
      within(question()).getByText(
        'Carla has no Contact wallet of yours: name a new one for this person.',
      ),
    ).toBeInTheDocument()
    expect(within(question()).queryByLabelText('Contact wallet')).not.toBeInTheDocument()
    expect(within(question()).getByLabelText('Wallet name for Carla')).toHaveValue('Carla')
  })

  it('asks in Italian under Locale it', async () => {
    renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />, { locale: 'it' })
    await screen.findByRole('heading', { name: 'Sardinia' })

    expect(
      within(question()).getByText('Quale dei tuoi portafogli Contatto è Carla?'),
    ).toBeInTheDocument()
    expect(within(question()).getByLabelText('Portafoglio Contatto')).toBeInTheDocument()
    expect(within(question()).getByRole('button', { name: 'Collega portafoglio' })).toBeInTheDocument()
    expect(within(question()).getByRole('button', { name: 'Nuovo portafoglio' })).toBeInTheDocument()
  })
})
