/** Side state and the Group Tally on a Group's page (issue #144,
 * ADR-0038): each Member's side of a Shared Expense in one word, the Group
 * Tally of every pair — what the Group generated, never a balance — and my
 * own Contact Wallet Balance beside each other Member. The API barrel is
 * mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import { renderWithIntl } from './test/renderWithIntl'
import { GroupScreen } from './GroupScreen'
import type { Group, GroupMember, SharedExpense } from './api'
import { fetchCategories, fetchGroup, fetchWallets } from './api'

vi.mock('./api', async () => {
  const { formatEuros, formatLedgerDate, formatSignedEuros } = await import('./api/format')
  return {
    TOKEN_KEY: 'budjetame.token',
    formatEuros,
    formatLedgerDate,
    formatSignedEuros,
    fetchWallets: vi.fn(),
    fetchCategories: vi.fn(),
    fetchGroup: vi.fn(),
    resolveGroupMember: vi.fn(),
    revokeGroupInvitation: vi.fn(),
  }
})

const fetchGroupMock = vi.mocked(fetchGroup)

const member = (
  id: number,
  name: string,
  position: number,
  walletId: number | null,
  walletBalance: string | null,
  claimed = true,
): GroupMember => ({
  id,
  name,
  position,
  claimed,
  is_me: id === 70,
  wallet_id: walletId,
  match_wallet_id: null,
  wallet_balance: walletBalance,
})

const dinner: SharedExpense = {
  id: 500,
  date: '2026-12-01',
  amount: '60.00',
  description: 'Dinner',
  payer_member_id: 70,
  entered_by_member_id: 70,
  changed_by_member_id: 70,
  shares: [
    { member_id: 70, amount: '20.00' },
    { member_id: 71, amount: '20.00' },
    { member_id: 72, amount: '20.00' },
  ],
  sides: [
    { member_id: 70, state: 'approved' },
    { member_id: 71, state: 'pending' },
    { member_id: 72, state: 'unclaimed' },
    { member_id: 73, state: 'not_concerned' },
  ],
}

// Ame is me. Marco owes me 20 from this Group and 5 from elsewhere; I owe
// Dario 12.50 although the Group generated nothing between us.
const group: Group = {
  id: 7,
  name: 'Sardinia',
  invitation_token: 'tok-1',
  members: [
    member(70, 'Ame', 0, null, null),
    member(71, 'Marco', 1, 3, '25.00'),
    member(72, 'Chiara', 2, 4, '20.00', false),
    member(73, 'Dario', 3, 5, '-12.50'),
  ],
  shared_expenses: [dinner],
  tally: [
    { member_id: 70, other_member_id: 71, amount: '20.00' },
    { member_id: 70, other_member_id: 72, amount: '20.00' },
    { member_id: 70, other_member_id: 73, amount: '0.00' },
    { member_id: 71, other_member_id: 72, amount: '0.00' },
    { member_id: 71, other_member_id: 73, amount: '-9.00' },
    { member_id: 72, other_member_id: 73, amount: '0.00' },
  ],
}

const items = (list: HTMLElement) =>
  within(list)
    .getAllByRole('listitem')
    .map((item) => item.textContent)

async function renderPage(locale?: 'it') {
  renderWithIntl(<GroupScreen groupId={7} onBack={() => {}} />, locale ? { locale } : undefined)
  await screen.findByRole('heading', { name: 'Sardinia' })
}

beforeEach(() => {
  vi.mocked(fetchWallets).mockResolvedValue([])
  vi.mocked(fetchCategories).mockResolvedValue([])
  fetchGroupMock.mockResolvedValue(group)
})

afterEach(() => {
  vi.clearAllMocks()
})

describe("each Member's side of a Shared Expense", () => {
  it('is one word per Member, in Member order', async () => {
    await renderPage()

    expect(items(screen.getByRole('list', { name: "Each member's side" }))).toEqual([
      'Ame: Approved',
      'Marco: Pending',
      'Chiara: Not on the app',
      'Dario: Not concerned',
    ])
  })

  it('is said in Italian under Locale it', async () => {
    await renderPage('it')

    expect(items(screen.getByRole('list', { name: 'La parte di ciascun membro' }))).toEqual([
      'Ame: Approvata',
      'Marco: In attesa',
      "Chiara: Non usa l'app",
      'Dario: Non coinvolto',
    ])
  })

  it('is left out for a Shared Expense that carries none', async () => {
    const { sides: _sides, ...bare } = dinner
    fetchGroupMock.mockResolvedValue({ ...group, shared_expenses: [bare] })
    await renderPage()

    expect(screen.queryByRole('list', { name: "Each member's side" })).not.toBeInTheDocument()
  })
})

describe('the Group Tally', () => {
  it('lists every pair with who paid more for whom', async () => {
    await renderPage()

    const tally = screen.getByRole('region', { name: 'Group tally' })
    expect(items(tally)).toEqual([
      'Ame paid €20.00 more for Marco',
      'Ame paid €20.00 more for Chiara',
      'Ame and Dario: nothing between them',
      'Marco and Chiara: nothing between them',
      'Dario paid €9.00 more for Marco',
      'Chiara and Dario: nothing between them',
    ])
  })

  it('is labelled as what the Group generated, never as a balance, a debt or what is owed', async () => {
    await renderPage()

    const tally = screen.getByRole('region', { name: 'Group tally' })
    expect(tally).toHaveTextContent('What this group generated between each pair of members')
    expect(tally).toHaveTextContent('Repayments never enter it')
    expect(tally.textContent).not.toMatch(/balance|debt|owe|settle/i)
  })

  it('is said in Italian under Locale it, with the same care', async () => {
    await renderPage('it')

    const tally = screen.getByRole('region', { name: 'Conteggio del gruppo' })
    expect(tally).toHaveTextContent('Quanto questo gruppo ha generato tra ogni coppia di membri')
    // The format module's own Locale is the app shell's to set: euros stay
    // in the default form here.
    expect(items(tally)[0]).toBe('Ame ha pagato €20.00 in più per Marco')
    expect(items(tally)[2]).toBe('Ame e Dario: niente tra loro')
    expect(tally.textContent).not.toMatch(/saldo|debit|dovut|deve/i)
  })

  it('is not shown while the Group has a single Member', async () => {
    fetchGroupMock.mockResolvedValue({
      ...group,
      members: [group.members[0]],
      shared_expenses: [],
      tally: [],
    })
    await renderPage()

    expect(screen.queryByRole('region', { name: 'Group tally' })).not.toBeInTheDocument()
  })
})

describe('my Contact Wallet Balance beside each other Member', () => {
  const memberRows = () =>
    items(screen.getByRole('region', { name: /Members|Membri/ }))

  it('shows the signed Balance of my Contact Wallet, and none beside me', async () => {
    await renderPage()

    expect(memberRows()).toEqual([
      'AmeYou✎',
      'MarcoJoined · Contact wallet balance +€25.00✎',
      'ChiaraNot joined yet · Contact wallet balance +€20.00✎',
      'DarioJoined · Contact wallet balance -€12.50✎',
    ])
  })

  it('is said in Italian under Locale it', async () => {
    await renderPage('it')

    expect(memberRows()[1]).toBe('MarcoIscritto · Saldo del portafoglio Contatto +€25.00✎')
  })

  it('shows none beside a Member I have no Contact Wallet for yet', async () => {
    fetchGroupMock.mockResolvedValue({
      ...group,
      members: [group.members[0], member(71, 'Marco', 1, null, null)],
    })
    await renderPage()

    expect(screen.getByRole('region', { name: 'Members' })).not.toHaveTextContent(
      'Contact wallet balance',
    )
  })
})
