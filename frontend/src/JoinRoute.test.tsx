/** The invitation link as the app sees it (issue #155): opened as
 * `/join?invite=<token>`, it sends a signed-out visitor through sign in or
 * register and then to the join step; a signed-in one goes there at once.
 * Linking lands on the Wallets tab, and the link is gone from the address
 * bar. The app has no router — the shell reads the query parameter — and
 * `?token=` stays the password-reset link. The API barrel is mocked; the
 * whole `App` is rendered. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

import App from './App'
import type { Account, Wallet } from './api'
import {
  TOKEN_KEY,
  acceptContactInvitation,
  fetchContactInvitation,
  fetchCurrentAccount,
  fetchWallets,
  login,
  register,
} from './api'

vi.mock('./api', async () => {
  const { formatEuros, formatSignedEuros, formatMonth, formatShortMonth, setLocale, getLocale } =
    await import('./api/format')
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
    apiErrorMessage: (_error: unknown, _conflict: string, fallback: string) => fallback,
    formatEuros,
    formatSignedEuros,
    setLocale,
    getLocale,
    // Auth doors.
    fetchAuthConfig: vi.fn(async () => ({ google_client_id: '' })),
    login: vi.fn(),
    register: vi.fn(),
    googleSignIn: vi.fn(),
    requestPasswordReset: vi.fn(),
    resetPassword: vi.fn(),
    deleteAccount: vi.fn(),
    fetchCurrentAccount: vi.fn(),
    fetchAccountLanguage: vi.fn(async () => 'en'),
    updateAccountLanguage: vi.fn(async () => undefined),
    // The shell.
    openChangeStream: vi.fn(() => () => {}),
    fetchAssistantSettings: vi.fn(async () => ({
      configured: false,
      provider: null,
      model: null,
      last4: null,
    })),
    undoTransaction: vi.fn(),
    undoWalletDelete: vi.fn(),
    undoRecurringCostDelete: vi.fn(),
    undoRecurringIncomeDelete: vi.fn(),
    // The dashboard a declined invitation falls back to: left loading.
    fetchDashboardSummary: vi.fn(() => new Promise(() => {})),
    fetchTrend: vi.fn(() => new Promise(() => {})),
    fetchBudget: vi.fn(() => new Promise(() => {})),
    fetchRecurringCosts: vi.fn(() => new Promise(() => {})),
    fetchRecurringIncomes: vi.fn(() => new Promise(() => {})),
    formatMonth,
    formatShortMonth,
    // The join step, then the Wallets tab.
    fetchContactInvitation: vi.fn(),
    acceptContactInvitation: vi.fn(),
    fetchWallets: vi.fn(),
    fetchCategories: vi.fn(async () => []),
  }
})

const loginMock = vi.mocked(login)
const registerMock = vi.mocked(register)
const fetchCurrentAccountMock = vi.mocked(fetchCurrentAccount)
const fetchContactInvitationMock = vi.mocked(fetchContactInvitation)
const acceptContactInvitationMock = vi.mocked(acceptContactInvitation)
const fetchWalletsMock = vi.mocked(fetchWallets)

const account: Account = { id: 1, email: 'marco@budjetame.example', language: 'en' }

const linked: Wallet = {
  id: 9,
  name: 'Amedeo',
  type: 'contact',
  balance: '0.00',
  frozen: false,
  created_at: '2026-12-01T10:00:00Z',
  linked: true,
  linked_name: 'Ame',
  invitation: null,
}

const INTRO = 'Ame invites you to link your Contact wallets.'
const NOTICE = 'Sign in or create an account to open the invitation you received.'

beforeEach(() => {
  window.history.pushState(null, '', '/join?invite=tok-1')
  fetchCurrentAccountMock.mockResolvedValue(account)
  fetchContactInvitationMock.mockResolvedValue({ inviter_name: 'Ame' })
  // No Wallet before linking; the linked one after.
  fetchWalletsMock.mockResolvedValue([])
  acceptContactInvitationMock.mockImplementation(async () => {
    fetchWalletsMock.mockResolvedValue([linked])
    return linked
  })
})

afterEach(() => {
  vi.clearAllMocks()
  localStorage.removeItem(TOKEN_KEY)
  window.history.pushState(null, '', '/')
})

async function linkAsNewWallet() {
  expect(await screen.findByLabelText('Wallet name')).toHaveValue('Ame')
  fireEvent.change(screen.getByLabelText('Wallet name'), { target: { value: 'Amedeo' } })
  fireEvent.click(screen.getByRole('button', { name: 'Link wallets' }))
}

describe('Invitation link (issue #155)', () => {
  it('takes a signed-in Account to the join step, then to its Wallets', async () => {
    localStorage.setItem(TOKEN_KEY, 'marco-token')
    render(<App />)

    expect(await screen.findByText(INTRO)).toBeInTheDocument()
    expect(fetchContactInvitationMock).toHaveBeenCalledWith('marco-token', 'tok-1')
    await linkAsNewWallet()

    await waitFor(() =>
      expect(acceptContactInvitationMock).toHaveBeenCalledWith('marco-token', 'tok-1', {
        name: 'Amedeo',
      }),
    )
    // The app opens on the Wallets tab, the new Contact Wallet shown linked.
    expect(await screen.findByRole('button', { name: 'New wallet' })).toBeInTheDocument()
    expect(await screen.findByText('Contact · Linked with Ame')).toBeInTheDocument()
    // The link is spent: a reload opens the app, not the join step again.
    expect(window.location.pathname + window.location.search).toBe('/')
  })

  it('asks a signed-out visitor to sign in first, then goes on to the join step', async () => {
    loginMock.mockResolvedValue('marco-token')
    render(<App />)

    expect(await screen.findByText(NOTICE)).toBeInTheDocument()
    expect(fetchContactInvitationMock).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: account.email } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'hunter2-hunter2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByText(INTRO)).toBeInTheDocument()
    await linkAsNewWallet()
    expect(await screen.findByText('Contact · Linked with Ame')).toBeInTheDocument()
  })

  it('goes on to the join step after registering, too', async () => {
    registerMock.mockResolvedValue('new-token')
    render(<App />)

    fireEvent.click(await screen.findByRole('button', { name: 'Sign up' }))
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'new@budjetame.example' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'hunter2-hunter2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))

    expect(await screen.findByText(INTRO)).toBeInTheDocument()
    expect(fetchContactInvitationMock).toHaveBeenCalledWith('new-token', 'tok-1')
  })

  it('opens the app when the invitation is declined, and forgets the link', async () => {
    localStorage.setItem(TOKEN_KEY, 'marco-token')
    render(<App />)

    fireEvent.click(await screen.findByRole('button', { name: 'Not now' }))

    expect(await screen.findByText(account.email)).toBeInTheDocument()
    expect(acceptContactInvitationMock).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'New wallet' })).not.toBeInTheDocument()
    expect(window.location.pathname + window.location.search).toBe('/')
  })

  it('shows no invitation notice on an ordinary sign-in', async () => {
    window.history.pushState(null, '', '/')
    render(<App />)

    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
    expect(screen.queryByText(NOTICE)).not.toBeInTheDocument()
  })
})
