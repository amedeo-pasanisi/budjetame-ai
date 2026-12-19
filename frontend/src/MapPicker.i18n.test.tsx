/** i18n and accessibility tests for the Google map picker and the provider
 * seam (WCAG 3.1.2, 4.1.2): the search input has a name, and the loading
 * and failure texts are said in the Locale. */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, screen } from '@testing-library/react'

import { GoogleMapPicker } from './googleMapPicker'
import { MapPicker } from './MapPicker'
import { renderWithIntl } from './test/renderWithIntl'

const mapScript = () =>
  document.querySelector<HTMLScriptElement>('script[data-budjetame-google-maps]')

afterEach(() => {
  // One script per page in the app; each case here loads its own.
  mapScript()?.remove()
  vi.unstubAllEnvs()
})

describe('GoogleMapPicker i18n', () => {
  it('names the search input and says the loading text in Italian under locale it', () => {
    renderWithIntl(<GoogleMapPicker apiKey="key-loading-it" position={null} onPick={vi.fn()} />, {
      locale: 'it',
    })

    const search = screen.getByRole('textbox', { name: 'Cerca un luogo' })
    expect(search).toHaveAttribute('placeholder', 'Cerca un luogo…')
    expect(screen.getByText('Caricamento di Google Maps…')).toBeInTheDocument()
  })

  it('keeps the English wording under locale en', () => {
    renderWithIntl(<GoogleMapPicker apiKey="key-loading-en" position={null} onPick={vi.fn()} />)

    expect(screen.getByRole('textbox', { name: 'Search for a place' })).toHaveAttribute(
      'placeholder',
      'Search for a place…',
    )
    expect(screen.getByText('Loading Google Map…')).toBeInTheDocument()
  })

  it('announces a failed script load in Italian under locale it', async () => {
    renderWithIntl(<GoogleMapPicker apiKey="key-error-it" position={null} onPick={vi.fn()} />, {
      locale: 'it',
    })

    await act(async () => {
      mapScript()?.dispatchEvent(new Event('error'))
    })

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Impossibile caricare Google Maps: Lo script di Google Maps non si è caricato. Puoi riportare il selettore alla mappa gratuita Leaflet con VITE_MAP_PROVIDER=leaflet.',
    )
  })
})

describe('MapPicker misconfiguration i18n', () => {
  it('says the misconfiguration in Italian and marks the technical detail as English', () => {
    vi.stubEnv('VITE_MAP_PROVIDER', 'google')
    vi.stubEnv('VITE_GOOGLE_MAPS_API_KEY', '')

    renderWithIntl(<MapPicker position={null} onPick={vi.fn()} />, { locale: 'it' })

    expect(screen.getByRole('alert')).toHaveTextContent(
      'Il provider della mappa non è configurato correttamente.',
    )
    expect(screen.getByText(/VITE_GOOGLE_MAPS_API_KEY is required/)).toHaveAttribute('lang', 'en')
  })
})
