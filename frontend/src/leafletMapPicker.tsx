import { useEffect, useRef } from 'react'
import { useIntl } from 'react-intl'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'

import { DEFAULT_MAP_CENTER, type LatLng } from './location'

// A text pin avoids Leaflet's default marker images (a bundler headache) and
// keeps the picker dependency-free of image assets.
const PIN_ICON = L.divIcon({
  className: '',
  html: '<span style="font-size: 28px; line-height: 32px;">📍</span>',
  iconSize: [32, 32],
  iconAnchor: [16, 32],
})

/** The Leaflet fallback adapter (issue #27): a tap-to-pick map (OpenStreetMap
 * tiles, no API key). The chosen coordinates are reported via `onPick`; the
 * marker follows `position`.
 *
 * A tap is a pointer gesture, and it was the only way to pick (WCAG 2.1.1
 * Keyboard): the button under the map picks the point the map is centred
 * on. Leaflet already pans with the arrow keys and zooms with + and − while
 * the map has the focus, so centre-then-pick reaches any point without a
 * pointer. */
export function LeafletMapPicker({
  position,
  onPick,
}: {
  position: LatLng | null
  onPick: (position: LatLng) => void
}) {
  const { formatMessage } = useIntl()
  const containerRef = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<L.Map | null>(null)
  const markerRef = useRef<L.Marker | null>(null)

  useEffect(() => {
    const container = containerRef.current
    if (container === null || mapRef.current !== null) {
      return
    }
    const map = L.map(container, {
      center: position ?? DEFAULT_MAP_CENTER,
      zoom: position === null ? 6 : 15,
    })
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '© OpenStreetMap contributors',
    }).addTo(map)
    const marker = L.marker(
      position ?? DEFAULT_MAP_CENTER,
      { icon: PIN_ICON },
    ).addTo(map)
    map.on('click', (event: L.LeafletMouseEvent) => {
      onPick({ lat: event.latlng.lat, lng: event.latlng.lng })
    })
    mapRef.current = map
    markerRef.current = marker
    return () => {
      map.remove()
      mapRef.current = null
      markerRef.current = null
    }
    // The map is created once per mount; position/onPick changes are handled
    // by the effect below, so init-time values only are used here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    const map = mapRef.current
    const marker = markerRef.current
    if (position === null || map === null || marker === null) {
      return
    }
    marker.setLatLng([position.lat, position.lng])
    map.panTo([position.lat, position.lng])
  }, [position])

  const pickCentre = () => {
    const map = mapRef.current
    if (map === null) {
      return
    }
    const centre = map.getCenter()
    onPick({ lat: centre.lat, lng: centre.lng })
  }

  return (
    <div>
      <div ref={containerRef} className="h-56 w-full rounded-xl" />
      <button
        type="button"
        onClick={pickCentre}
        className="mt-2 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700"
      >
        {formatMessage({ id: 'map.useCentre' })}
      </button>
    </div>
  )
}
