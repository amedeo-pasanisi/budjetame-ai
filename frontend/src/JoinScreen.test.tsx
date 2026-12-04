/** The join step behind an invitation link (issue #155, ADR-0040): it
 * shows the inviter's typed name and asks which Contact Wallet stands for
 * that person — one of the Account's active, unlinked Contact Wallets, or
 * a new one, its name prefilled with the inviter's. Nothing is matched by
 * name; a refusal is said from the catalog. Field Errors appear on the
 * submit only (ADR-0029). The API barrel is mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'
import { JoinScreen } from './JoinScreen'
import type { Wallet } from './api'
import { ApiError, acceptContactInvitation, fetchContactInvitation, fetchWallets } from './api'

vi.mock('./api', () => {
  class ApiError extends Error {
    status: number
    code?: string

    constructor(message: string, status: number, code?: string) {
      super(message)
      this.status = status
      this.code = code
    }
  }
  return {
    TOKEN_KEY: 'budjetame.token',
    ApiError,
    fetchContactInvitation: vi.fn(),
    acceptContactInvitation: vi.fn(),
    fetchWallets: vi.fn(),
  }
})

const fetchContactInvitationMock = vi.mocked(fetchContactInvitation)
const acceptContactInvitationMock = vi.mocked(acceptContactInvitation)
const fetchWalletsMock = vi.mocked(fetchWallets)

/** A refusal as the transport throws it: status, and the rule's code. */
const refusal = (status: number, code?: string) =>
  new (ApiError as unknown as new (m: string, s: number, c?: string) => ApiError)(
    'server english',
    status,
    code,
  )

const wallet = (id: number, name: string, extra: Partial<Wallet> = {}): Wallet => ({
  id,
  name,
  type: 'contact',
  balance: '0.00',
  frozen: false,
  created_at: '2026-12-01T10:00:00Z',
  linked: false,
  linked_name: null,
  invitation: null,
  ...extra,
})

const wallets: Wallet[] = [
  wallet(1, 'Amedeo P.'),
  wallet(2, 'Chiara', { linked: true, linked_name: 'Chiara' }),
  wallet(3, 'Bank', { type: 'checking' }),
  wallet(4, 'Zoe'),
]

const linked = wallet(9, 'Ame', { linked: true, linked_name: 'Ame' })

function renderJoin(locale: 'en' | 'it' = 'en') {
  const onJoined = vi.fn()
  const onCancel = vi.fn()
  renderWithIntl(<JoinScreen invitationToken="tok-1" onJoined={onJoined} onCancel={onCancel} />, {
    locale,
  })
  return { onJoined, onCancel }
}

beforeEach(() => {
  fetchContactInvitationMock.mockResolvedValue({ inviter_name: 'Ame' })
  fetchWalletsMock.mockResolvedValue(wallets)
  acceptContactInvitationMock.mockResolvedValue(linked)
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('Join step (issue #155)', () => {
  it("shows the inviter's name and offers only my unlinked Contact Wallets", async () => {
    renderJoin()

    expect(
      await screen.findByText('Ame invites you to link your Contact wallets.'),
    ).toBeInTheDocument()
    expect(fetchContactInvitationMock).toHaveBeenCalledWith('', 'tok-1')
    expect(screen.getByText('Which wallet is Ame?')).toBeInTheDocument()
    // Not the linked one, not the checking account.
    expect(screen.getAllByRole('radio').map((radio) => radio.parentElement?.textContent)).toEqual([
      'Amedeo P.',
      'Zoe',
      'A new Contact wallet',
    ])
  })

  it('links the Contact Wallet I pick', async () => {
    const { onJoined } = renderJoin()

    fireEvent.click(await screen.findByRole('radio', { name: 'Amedeo P.' }))
    fireEvent.click(screen.getByRole('button', { name: 'Link wallets' }))

    await waitFor(() =>
      expect(acceptContactInvitationMock).toHaveBeenCalledWith('', 'tok-1', { walletId: 1 }),
    )
    await waitFor(() => expect(onJoined).toHaveBeenCalledWith(linked))
  })

  it("creates a new Contact Wallet, its name prefilled with the inviter's", async () => {
    const { onJoined } = renderJoin()

    fireEvent.click(await screen.findByRole('radio', { name: 'A new Contact wallet' }))
    expect(screen.getByLabelText('Wallet name')).toHaveValue('Ame')
    fireEvent.click(screen.getByRole('button', { name: 'Link wallets' }))

    await waitFor(() =>
      expect(acceptContactInvitationMock).toHaveBeenCalledWith('', 'tok-1', { name: 'Ame' }),
    )
    await waitFor(() => expect(onJoined).toHaveBeenCalled())
  })

  it('sends the name I type instead', async () => {
    renderJoin()

    fireEvent.click(await screen.findByRole('radio', { name: 'A new Contact wallet' }))
    fireEvent.change(screen.getByLabelText('Wallet name'), { target: { value: ' Amedeo ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Link wallets' }))

    await waitFor(() =>
      expect(acceptContactInvitationMock).toHaveBeenCalledWith('', 'tok-1', { name: 'Amedeo' }),
    )
  })

  it('asks only for the name when I have no Contact Wallet to pick', async () => {
    fetchWalletsMock.mockResolvedValue([wallets[1], wallets[2]])
    renderJoin()

    expect(await screen.findByLabelText('Wallet name')).toHaveValue('Ame')
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
  })

  it('says what is missing on submit, without calling the API', async () => {
    renderJoin()

    fireEvent.click(await screen.findByRole('button', { name: 'Link wallets' }))
    expect(screen.getByText('Pick a wallet or create a new one.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('radio', { name: 'A new Contact wallet' }))
    fireEvent.change(screen.getByLabelText('Wallet name'), { target: { value: '  ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Link wallets' }))
    expect(screen.getByText('Enter a name')).toBeInTheDocument()
    expect(acceptContactInvitationMock).not.toHaveBeenCalled()
  })

  it('refuses a typed name a Wallet of mine already has, pointing at the list', async () => {
    acceptContactInvitationMock.mockRejectedValue(refusal(409))
    const { onJoined } = renderJoin()

    fireEvent.click(await screen.findByRole('radio', { name: 'A new Contact wallet' }))
    fireEvent.change(screen.getByLabelText('Wallet name'), { target: { value: 'Zoe' } })
    fireEvent.click(screen.getByRole('button', { name: 'Link wallets' }))

    expect(
      await screen.findByText(
        'You already have a wallet with this name. Pick it from the list if it is this person, or type another name.',
      ),
    ).toBeInTheDocument()
    expect(onJoined).not.toHaveBeenCalled()
    // Still on the step: the Wallet can be picked instead.
    expect(screen.getByRole('radio', { name: 'Zoe' })).toBeInTheDocument()
  })

  it('says a refused rule from the catalog, never in the server English', async () => {
    acceptContactInvitationMock.mockRejectedValue(refusal(422, 'contact_link.wallet_linked'))
    renderJoin('it')

    fireEvent.click(await screen.findByRole('radio', { name: 'Zoe' }))
    fireEvent.click(screen.getByRole('button', { name: 'Collega portafogli' }))

    expect(
      await screen.findByText('Questo portafoglio Contatto è già collegato a qualcuno.'),
    ).toBeInTheDocument()
    expect(screen.queryByText('server english')).not.toBeInTheDocument()
  })

  it('says a used, revoked or unknown invitation is no longer valid', async () => {
    fetchContactInvitationMock.mockRejectedValue(refusal(403))
    const { onCancel } = renderJoin()

    expect(
      await screen.findByText('This invitation link is no longer valid. Ask for a new one.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Link wallets' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Continue to the app' }))
    expect(onCancel).toHaveBeenCalled()
  })

  it('says so when the invitation is spent while the step is open', async () => {
    acceptContactInvitationMock.mockRejectedValue(refusal(403))
    renderJoin()

    fireEvent.click(await screen.findByRole('radio', { name: 'Zoe' }))
    fireEvent.click(screen.getByRole('button', { name: 'Link wallets' }))

    expect(
      await screen.findByText('This invitation link is no longer valid. Ask for a new one.'),
    ).toBeInTheDocument()
  })

  it('refuses my own invitation, and one from a person I am already linked to', async () => {
    fetchContactInvitationMock.mockRejectedValue(refusal(422, 'invitation.own'))
    const { unmount } = renderWithIntl(
      <JoinScreen invitationToken="tok-1" onJoined={vi.fn()} onCancel={vi.fn()} />,
    )
    expect(
      await screen.findByText('This is your own invitation: send the link to the other person.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Link wallets' })).not.toBeInTheDocument()
    unmount()

    fetchContactInvitationMock.mockRejectedValue(refusal(422, 'invitation.already_linked'))
    renderJoin('it')
    expect(
      await screen.findByText('Hai già un collegamento contatto con questa persona.'),
    ).toBeInTheDocument()
  })

  it('lets me decline', async () => {
    const { onCancel } = renderJoin()

    fireEvent.click(await screen.findByRole('button', { name: 'Not now' }))

    expect(onCancel).toHaveBeenCalled()
    expect(acceptContactInvitationMock).not.toHaveBeenCalled()
  })

  it('reads in Italian', async () => {
    renderJoin('it')

    expect(
      await screen.findByText('Ame ti invita a collegare i vostri portafogli Contatto.'),
    ).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'Un nuovo portafoglio Contatto' })).toBeInTheDocument()
  })
})
