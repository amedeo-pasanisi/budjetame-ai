/** Contact links on the Wallets screen (issue #155, ADR-0040): a Contact
 * Wallet's modal offers "invite" — the user types the name they go by and
 * gets a link to copy, which can be revoked — and a linked Contact Wallet
 * says so, with the other person's name, in its row and in its modal,
 * where either side can cut the link. A Frozen Wallet cannot be invited
 * from. The API barrel is mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'
import { UndoProvider } from './UndoProvider'
import { WalletsScreen } from './WalletsScreen'
import type { Wallet } from './api'
import {
  ApiError,
  createContactInvitation,
  cutContactLink,
  fetchWallets,
  revokeContactInvitation,
} from './api'

vi.mock('./api', async () => {
  const { formatEuros, formatSignedEuros } = await import('./api/format')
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
    apiErrorMessage: (_error: unknown, _conflict: string, fallback: string) => fallback,
    formatEuros,
    formatSignedEuros,
    fetchWallets: vi.fn(),
    createWallet: vi.fn(),
    renameWallet: vi.fn(),
    freezeWallet: vi.fn(),
    unfreezeWallet: vi.fn(),
    deleteWallet: vi.fn(),
    undoWalletDelete: vi.fn(),
    undoTransaction: vi.fn(),
    undoRecurringCostDelete: vi.fn(),
    undoRecurringIncomeDelete: vi.fn(),
    createContactInvitation: vi.fn(),
    revokeContactInvitation: vi.fn(),
    cutContactLink: vi.fn(),
  }
})

const fetchWalletsMock = vi.mocked(fetchWallets)
const createContactInvitationMock = vi.mocked(createContactInvitation)
const revokeContactInvitationMock = vi.mocked(revokeContactInvitation)
const cutContactLinkMock = vi.mocked(cutContactLink)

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

const marco = wallet(1, 'Marco')
const invited = wallet(1, 'Marco', { invitation: { token: 'tok-1', inviter_name: 'Ame' } })
const chiara = wallet(2, 'Chiara R.', { linked: true, linked_name: 'Chiara' })
const bank = wallet(3, 'Bank', { type: 'checking' })
const frozen = wallet(4, 'Old friend', { frozen: true })
const frozenLinked = wallet(5, 'Zoe', { frozen: true, linked: true, linked_name: 'Zoe' })

const LINK = `${window.location.origin}/join?invite=tok-1`

const writeText = vi.fn(async () => undefined)

function renderScreen(locale: 'en' | 'it' = 'en') {
  renderWithIntl(
    <UndoProvider>
      <WalletsScreen />
    </UndoProvider>,
    { locale },
  )
}

async function openModal(name: string) {
  fireEvent.click(await screen.findByRole('button', { name: `Edit ${name}` }))
  return screen.getByRole('dialog')
}

beforeEach(() => {
  fetchWalletsMock.mockResolvedValue([marco, chiara, bank, frozen, frozenLinked])
  createContactInvitationMock.mockResolvedValue(invited)
  revokeContactInvitationMock.mockResolvedValue(marco)
  cutContactLinkMock.mockResolvedValue(wallet(2, 'Chiara R.'))
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
})

afterEach(() => {
  vi.clearAllMocks()
})

describe('Contact links on the Wallets screen (issue #155)', () => {
  it("shows a linked Contact Wallet as linked, with the other person's name", async () => {
    renderScreen()

    expect(await screen.findByText('Contact · Linked with Chiara')).toBeInTheDocument()
    // Not linked: the plain type.
    expect(screen.getByRole('button', { name: /^Marco/ })).toHaveTextContent('MarcoContact€0.00')
    fireEvent.click(screen.getByRole('button', { name: /Frozen wallets/ }))
    expect(screen.getByText('Contact · Frozen · Linked with Zoe')).toBeInTheDocument()
  })

  it('invites from a Contact Wallet: asks for my name, then shows the link to copy', async () => {
    renderScreen()
    const dialog = await openModal('Marco')
    const section = within(dialog).getByRole('region', { name: 'Contact link' })

    fireEvent.change(within(section).getByLabelText('Your name'), { target: { value: ' Ame ' } })
    fireEvent.click(within(section).getByRole('button', { name: 'Create invitation link' }))

    await waitFor(() => expect(createContactInvitationMock).toHaveBeenCalledWith('', 1, 'Ame'))
    // The modal stays open, now on the link.
    const link = await within(dialog).findByLabelText('Invitation link')
    expect(link).toHaveValue(LINK)
    expect(
      within(dialog).getByText('Send this link to Marco. It works once, and they will see you as Ame.'),
    ).toBeInTheDocument()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Copy link' }))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(LINK))
    expect(await within(dialog).findByRole('status')).toHaveTextContent('Copied')
  })

  it('asks for my name before creating the invitation', async () => {
    renderScreen()
    const dialog = await openModal('Marco')

    fireEvent.click(within(dialog).getByRole('button', { name: 'Create invitation link' }))

    expect(within(dialog).getByText('Enter a name')).toBeInTheDocument()
    expect(createContactInvitationMock).not.toHaveBeenCalled()
  })

  it('revokes a pending invitation on the second tap', async () => {
    fetchWalletsMock.mockResolvedValue([invited])
    renderScreen()
    const dialog = await openModal('Marco')
    expect(within(dialog).getByLabelText('Invitation link')).toHaveValue(LINK)

    fireEvent.click(within(dialog).getByRole('button', { name: 'Revoke link' }))
    expect(revokeContactInvitationMock).not.toHaveBeenCalled()
    expect(within(dialog).getByText('The link you sent stops working.')).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tap again to revoke' }))

    await waitFor(() => expect(revokeContactInvitationMock).toHaveBeenCalledWith('', 1))
    // Back to "invite".
    expect(
      await within(dialog).findByRole('button', { name: 'Create invitation link' }),
    ).toBeInTheDocument()
    expect(within(dialog).queryByLabelText('Invitation link')).not.toBeInTheDocument()
  })

  it('shows the link in the modal and cuts it on the second tap', async () => {
    renderScreen()
    const dialog = await openModal('Chiara R.')

    expect(within(dialog).getByText('Linked with Chiara')).toBeInTheDocument()
    expect(
      within(dialog).queryByRole('button', { name: 'Create invitation link' }),
    ).not.toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cut link' }))
    expect(cutContactLinkMock).not.toHaveBeenCalled()
    expect(within(dialog).getByText('You both keep your wallets and transactions.')).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tap again to cut the link' }))

    await waitFor(() => expect(cutContactLinkMock).toHaveBeenCalledWith('', 2))
    // The Wallet stays, no longer linked, and can be invited from again.
    expect(
      await within(dialog).findByRole('button', { name: 'Create invitation link' }),
    ).toBeInTheDocument()
    expect(screen.queryByText('Contact · Linked with Chiara')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Chiara R\./ })).toBeInTheDocument()
  })

  it('offers no invitation from a Frozen Wallet or one that is not a Contact', async () => {
    renderScreen()

    let dialog = await openModal('Bank')
    expect(within(dialog).queryByRole('region', { name: 'Contact link' })).not.toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))

    fireEvent.click(screen.getByRole('button', { name: /Frozen wallets/ }))
    dialog = await openModal('Old friend')
    expect(within(dialog).queryByRole('region', { name: 'Contact link' })).not.toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))

    // A Frozen Wallet that is still linked can only cut its link.
    dialog = await openModal('Zoe')
    expect(within(dialog).getByText('Linked with Zoe')).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Cut link' })).toBeInTheDocument()
  })

  it('says a refused invitation from the catalog, by its rule code', async () => {
    const Refusal = ApiError as unknown as new (m: string, s: number, c?: string) => ApiError
    createContactInvitationMock.mockRejectedValue(
      new Refusal('server english', 422, 'contact_link.wallet_linked'),
    )
    renderScreen('it')
    fireEvent.click(await screen.findByRole('button', { name: 'Modifica Marco' }))
    const dialog = screen.getByRole('dialog')

    fireEvent.change(within(dialog).getByLabelText('Il tuo nome'), { target: { value: 'Ame' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Crea link di invito' }))

    expect(
      await within(dialog).findByText('Questo portafoglio Contatto è già collegato a qualcuno.'),
    ).toBeInTheDocument()
    expect(within(dialog).queryByText('server english')).not.toBeInTheDocument()
  })
})
