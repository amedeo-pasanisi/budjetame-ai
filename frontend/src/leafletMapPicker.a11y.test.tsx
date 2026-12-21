/** The Leaflet picker's keyboard path (WCAG 2.1.1): a pointer click on the
 * map is not the only way to choose coordinates — a button below it picks
 * the point the map is centred on, and Leaflet's own arrow-key panning
 * moves that centre. Leaflet runs for real under jsdom (no layout: the map
 * is 0×0, so its centre is the one it was given; tiles are never fetched). */
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, screen } from '@testing-library/react'

import { LeafletMapPicker } from './leafletMapPicker'
import { DEFAULT_MAP_CENTER } from './location'
import { renderWithIntl } from './test/renderWithIntl'

describe('LeafletMapPicker keyboard access', () => {
  it('a button picks the point the map is centred on', () => {
    const onPick = vi.fn()
    renderWithIntl(<LeafletMapPicker position={{ lat: 45.4642, lng: 9.19 }} onPick={onPick} />)

    fireEvent.click(screen.getByRole('button', { name: 'Use the map centre' }))

    expect(onPick).toHaveBeenCalledTimes(1)
    const picked = onPick.mock.calls[0][0]
    expect(picked.lat).toBeCloseTo(45.4642, 3)
    expect(picked.lng).toBeCloseTo(9.19, 3)
  })

  it('with no position yet, the button picks the default centre the map opens on', () => {
    const onPick = vi.fn()
    renderWithIntl(<LeafletMapPicker position={null} onPick={onPick} />)

    fireEvent.click(screen.getByRole('button', { name: 'Use the map centre' }))

    const picked = onPick.mock.calls[0][0]
    expect(picked.lat).toBeCloseTo(DEFAULT_MAP_CENTER.lat, 3)
    expect(picked.lng).toBeCloseTo(DEFAULT_MAP_CENTER.lng, 3)
  })

  it('is a real button, not a submit, and reads in Italian', () => {
    renderWithIntl(<LeafletMapPicker position={null} onPick={vi.fn()} />, { locale: 'it' })

    expect(screen.getByRole('button', { name: 'Usa il centro della mappa' })).toHaveAttribute(
      'type',
      'button',
    )
  })
})
