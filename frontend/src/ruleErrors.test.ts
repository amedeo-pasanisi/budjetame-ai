/** A refused write is said from the catalog (issue #138): by the code the
 * server names the rule with, in the user's Language, and never in the
 * server's English. */
import { createIntl } from 'react-intl'
import { describe, expect, it } from 'vitest'

import { enMessages, itMessages } from './i18n/catalogs'
import { ruleErrorMessage } from './ruleErrors'

const en = createIntl({ locale: 'en', messages: enMessages })
const it_ = createIntl({ locale: 'it', messages: itMessages })

/** A 422 as the transport throws it: the English detail as its message,
 * the rule's code and params beside. */
const refusal = (message: string, code?: string, params?: Record<string, string>) =>
  Object.assign(new Error(message), { status: 422, code, params })

describe('ruleErrorMessage', () => {
  it('says the rule the server named, in English and in Italian', () => {
    const error = refusal('Choose the Wallet you paid with', 'paying_wallet.missing')

    expect(ruleErrorMessage(en, error, 'fallback')).toBe('Choose the wallet you paid with.')
    expect(ruleErrorMessage(it_, error, 'fallback')).toBe(
      'Scegli il portafoglio con cui hai pagato.',
    )
  })

  it('puts the names the rule carries into the sentence', () => {
    const error = refusal(
      'Open the Group and say which of your Contact Wallets Marco is, then Approve',
      'draft.contact_unresolved',
      { name: 'Marco' },
    )

    expect(ruleErrorMessage(en, error, 'fallback')).toBe(
      'Open the group and say which of your Contact wallets Marco is, then approve.',
    )
    expect(ruleErrorMessage(it_, error, 'fallback')).toBe(
      'Apri il gruppo e indica quale dei tuoi portafogli Contatto è Marco, poi approva.',
    )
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

  it('has every rule in both Languages', () => {
    const rules = (messages: Record<string, string>) =>
      Object.keys(messages)
        .filter((id) => id.startsWith('rule.'))
        .sort()

    expect(rules(itMessages)).toEqual(rules(enMessages))
    expect(rules(enMessages).length).toBeGreaterThan(20)
  })
})
