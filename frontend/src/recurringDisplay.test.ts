/** The interval text is said in the Locale (WCAG 3.1.2): "Every month" in
 * English, "Ogni mese" in Italian — singular for 1, plural otherwise. */
import { describe, expect, it } from 'vitest'
import { createIntl } from 'react-intl'

import { enMessages, itMessages } from './i18n/catalogs'
import { intervalText } from './recurringDisplay'

const en = createIntl({ locale: 'en', messages: enMessages })
const italian = createIntl({ locale: 'it', messages: itMessages })

describe('intervalText', () => {
  it('keeps the English wording under locale en', () => {
    expect(intervalText(1, 'months', en)).toBe('Every month')
    expect(intervalText(2, 'weeks', en)).toBe('Every 2 weeks')
    expect(intervalText(5, 'days', en)).toBe('Every 5 days')
    expect(intervalText(1, 'years', en)).toBe('Every year')
  })

  it('says the interval in Italian under locale it', () => {
    expect(intervalText(1, 'months', italian)).toBe('Ogni mese')
    expect(intervalText(2, 'weeks', italian)).toBe('Ogni 2 settimane')
    expect(intervalText(5, 'days', italian)).toBe('Ogni 5 giorni')
    expect(intervalText(1, 'years', italian)).toBe('Ogni anno')
  })
})
