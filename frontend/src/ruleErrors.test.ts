/** A refused write is said from the catalog (issue #152): by the code the
 * server names the rule with, in the user's Language, and never in the
 * server's English. */
import { createIntl } from 'react-intl'
import { describe, expect, it } from 'vitest'

import { enMessages, itMessages } from './i18n/catalogs'
import { LINK_RULES, ruleErrorMessage } from './ruleErrors'

const en = createIntl({ locale: 'en', messages: enMessages })
const it_ = createIntl({ locale: 'it', messages: itMessages })

/** A 422 as the transport throws it: the English detail as its message,
 * the rule's code and params beside. */
const refusal = (message: string, code?: string, params?: Record<string, string>) =>
  Object.assign(new Error(message), { status: 422, code, params })

describe('ruleErrorMessage', () => {
  it('says the rule the server named, in English and in Italian', () => {
    const error = refusal('This is your own invitation', 'invitation.own')

    expect(ruleErrorMessage(en, error, 'fallback')).toBe(
      'This is your own invitation: send the link to the other person.',
    )
    expect(ruleErrorMessage(it_, error, 'fallback')).toBe(
      "Questo è il tuo invito: invia il link all'altra persona.",
    )
  })

  it('puts the names the rule carries into the sentence', () => {
    const intl = createIntl({
      locale: 'en',
      messages: { 'rule.example.named': '{name} cannot be picked.' },
    })

    expect(
      ruleErrorMessage(intl, refusal('Marco cannot be picked', 'example.named', { name: 'Marco' }), 'fallback'),
    ).toBe('Marco cannot be picked.')
  })

  it('never shows the server detail: no code, or one the catalog lacks, is the fallback', () => {
    expect(ruleErrorMessage(en, refusal('Frozen Wallets are read-only'), 'Could not save.')).toBe(
      'Could not save.',
    )
    expect(
      ruleErrorMessage(it_, refusal('Something new', 'rule.of.tomorrow'), 'Impossibile salvare.'),
    ).toBe('Impossibile salvare.')
    expect(ruleErrorMessage(en, new Error('network'), 'Could not save.')).toBe('Could not save.')
    expect(ruleErrorMessage(en, null, 'Could not save.')).toBe('Could not save.')
  })

  it('says which link a refusal is about, in both Languages', () => {
    const paid = refusal('paid', 'transaction.occurrence_paid', {
      name: 'Gas',
      date: '2030-03-01',
    })
    expect(ruleErrorMessage(en, paid, 'fallback')).toBe(
      'The occurrence of 2030-03-01 of “Gas” was already paid by another transaction.',
    )
    expect(ruleErrorMessage(it_, paid, 'fallback')).toBe(
      "L'occorrenza del 2030-03-01 di «Gas» è già stata pagata da un'altra transazione.",
    )
    const kind = refusal('kind', 'transaction.cost_link_expense_only', { name: 'Rent' })
    expect(ruleErrorMessage(en, kind, 'fallback')).toBe(
      '“Rent” is a recurring cost: only an expense can pay it.',
    )
    expect(ruleErrorMessage(it_, kind, 'fallback')).toBe(
      "«Rent» è un'uscita ricorrente: solo un'uscita può pagarla.",
    )
    const twice = refusal('twice', 'transaction.link_listed_twice', { name: 'Rent' })
    expect(ruleErrorMessage(en, twice, 'fallback')).toBe(
      'The link to “Rent” is listed twice. Close the form and open it again.',
    )
  })

  it('has a sentence for every rule the form says at the link rows', () => {
    for (const code of LINK_RULES) {
      expect(enMessages, code).toHaveProperty([`rule.${code}`])
      expect(itMessages, code).toHaveProperty([`rule.${code}`])
    }
    // And no link rule the catalog knows is left to the banner.
    const linkRule = /^rule\.transaction\.(.*link.*|.*recurring.*|occurrence_paid)$/
    expect(
      Object.keys(enMessages)
        .filter((id) => linkRule.test(id))
        .map((id) => id.slice('rule.'.length))
        .sort(),
    ).toEqual([...LINK_RULES].sort())
  })

  it('has every rule in both Languages', () => {
    const rules = (messages: Record<string, string>) =>
      Object.keys(messages)
        .filter((id) => id.startsWith('rule.'))
        .sort()

    expect(rules(itMessages)).toEqual(rules(enMessages))
    expect(rules(enMessages).length).toBeGreaterThan(0)
  })

  it('has every Contact link and join string in both Languages', () => {
    const mine = (messages: Record<string, string>) =>
      Object.keys(messages)
        .filter((id) => /^(contactLink|join)\./.test(id))
        .sort()

    expect(mine(itMessages)).toEqual(mine(enMessages))
    expect(mine(enMessages).length).toBeGreaterThan(30)
  })
})

describe('the catalogs', () => {
  it('have the same keys in English and Italian', () => {
    expect(Object.keys(itMessages).sort()).toEqual(Object.keys(enMessages).sort())
  })
})
