/** The invitation link as the app sees it (issue #140): opened as
 * `/join?invite=<token>`, it sends a signed-out visitor through sign in or
 * register and then to the join step; a signed-in one goes there at once.
 * Joining lands on the Group's own page, inside the Wallets tab, and the
 * link is gone from the address bar. The app has no router — the shell
 * reads the query parameter — and `?token=` stays the password-reset
 * link. The API barrel is mocked; the whole `App` is rendered. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

import App from './App'
import type { Account, Group } from './api'
import {
  TOKEN_KEY,
  fetchCurrentAccount,
  fetchGroup,
  fetchGroupInvitation,
  joinGroup,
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
    // The join step, then the Wallets tab showing the Group's page.
    fetchGroupInvitation: vi.fn(),
    joinGroup: vi.fn(),
    fetchGroup: vi.fn(),
    fetchGroups: vi.fn(async () => []),
    fetchWallets: vi.fn(async () => []),
    fetchCategories: vi.fn(async () => []),
    resolveGroupMember: vi.fn(),
    revokeGroupInvitation: vi.fn(),
  }
})

const loginMock = vi.mocked(login)
const registerMock = vi.mocked(register)
const fetchCurrentAccountMock = vi.mocked(fetchCurrentAccount)
const fetchGroupInvitationMock = vi.mocked(fetchGroupInvitation)
const joinGroupMock = vi.mocked(joinGroup)
const fetchGroupMock = vi.mocked(fetchGroup)

const account: Account = { id: 1, email: 'zoe@budjetame.example', language: 'en' }

const group: Group = {
  id: 7,
  name: 'Sardinia',
  invitation_token: 'tok-1',
  members: [
    { id: 70, name: 'Ame', position: 0, claimed: true, is_me: false, wallet_id: 3, match_wallet_id: null },
    { id: 71, name: 'Zoe', position: 1, claimed: true, is_me: true, wallet_id: null, match_wallet_id: null },
  ],
}

beforeEach(() => {
  window.history.pushState(null, '', '/join?invite=tok-1')
  fetchCurrentAccountMock.mockResolvedValue(account)
  fetchGroupInvitationMock.mockResolvedValue({
    group_name: 'Sardinia',
    unclaimed_members: [{ id: 71, name: 'Zoe' }],
    joined_group_id: null,
  })
  joinGroupMock.mockResolvedValue(group)
  fetchGroupMock.mockResolvedValue(group)
})

afterEach(() => {
  vi.clearAllMocks()
  localStorage.removeItem(TOKEN_KEY)
  window.history.pushState(null, '', '/')
})

async function joinAsZoe() {
  fireEvent.click(await screen.findByRole('radio', { name: 'Zoe' }))
  fireEvent.click(screen.getByRole('button', { name: 'Join group' }))
}

describe('Invitation link (issue #140)', () => {
  it('takes a signed-in Account to the join step, then to the Group page', async () => {
    localStorage.setItem(TOKEN_KEY, 'zoe-token')
    render(<App />)

    expect(await screen.findByText('You have been invited to Sardinia.')).toBeInTheDocument()
    expect(fetchGroupInvitationMock).toHaveBeenCalledWith('zoe-token', 'tok-1')
    await joinAsZoe()

    await waitFor(() => expect(joinGroupMock).toHaveBeenCalledWith('zoe-token', 'tok-1', { memberId: 71 }))
    expect(await screen.findByRole('heading', { name: 'Sardinia' })).toBeInTheDocument()
    expect(fetchGroupMock).toHaveBeenCalledWith('zoe-token', 7)
    expect(screen.getByRole('region', { name: 'Members' })).toBeInTheDocument()
    // The link is spent: a reload opens the app, not the join step again.
    expect(window.location.pathname + window.location.search).toBe('/')
    // Back leads to the Wallets list, in the app.
    fireEvent.click(screen.getByRole('button', { name: 'Back to wallets' }))
    expect(await screen.findByRole('button', { name: 'New wallet' })).toBeInTheDocument()
  })

  it('asks a signed-out visitor to sign in first, then goes on to the join step', async () => {
    loginMock.mockResolvedValue('zoe-token')
    render(<App />)

    expect(
      await screen.findByText(
        'Sign in or create an account to join the group you were invited to.',
      ),
    ).toBeInTheDocument()
    expect(fetchGroupInvitationMock).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: account.email } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'hunter2-hunter2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByText('You have been invited to Sardinia.')).toBeInTheDocument()
    await joinAsZoe()
    expect(await screen.findByRole('heading', { name: 'Sardinia' })).toBeInTheDocument()
  })

  it('goes on to the join step after registering, too', async () => {
    registerMock.mockResolvedValue('new-token')
    render(<App />)

    fireEvent.click(await screen.findByRole('button', { name: 'Sign up' }))
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'new@budjetame.example' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'hunter2-hunter2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))

    expect(await screen.findByText('You have been invited to Sardinia.')).toBeInTheDocument()
    expect(fetchGroupInvitationMock).toHaveBeenCalledWith('new-token', 'tok-1')
  })

  it('opens the app when the invitation is declined, and forgets the link', async () => {
    localStorage.setItem(TOKEN_KEY, 'zoe-token')
    render(<App />)

    fireEvent.click(await screen.findByRole('button', { name: 'Not now' }))

    expect(await screen.findByText(account.email)).toBeInTheDocument()
    expect(joinGroupMock).not.toHaveBeenCalled()
    expect(window.location.pathname + window.location.search).toBe('/')
  })

  it('shows no invitation notice on an ordinary sign-in', async () => {
    window.history.pushState(null, '', '/')
    render(<App />)

    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
    expect(
      screen.queryByText('Sign in or create an account to join the group you were invited to.'),
    ).not.toBeInTheDocument()
  })
})
