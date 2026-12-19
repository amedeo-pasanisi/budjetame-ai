import { useIntl } from 'react-intl'

import { FormError } from './FormError'
import { resolveMapConfig, type MapConfig } from './mapProvider'
import { GoogleMapPicker } from './googleMapPicker'
import { LeafletMapPicker } from './leafletMapPicker'
import type { LatLng, Place } from './location'

/** The map picker, behind a provider seam (issue #27): `VITE_MAP_PROVIDER`
 * (`google` | `leaflet`) selects the adapter; the Leaflet picker is the
 * default fallback and never requires a key. The contract stays
 * `{ position, onPick }` regardless of provider; `onPick` carries an optional
 * Place (ADR-0005) — picks made on the Google map supply one (search pick or
 * tap on a place); the Leaflet picker never does. */
export function MapPicker({
  position,
  onPick,
  onLookingUpChange,
}: {
  position: LatLng | null
  onPick: (position: LatLng, place?: Place) => void
  onLookingUpChange?: (lookingUp: boolean) => void
}) {
  const { formatMessage } = useIntl()
  let config: MapConfig
  try {
    config = resolveMapConfig(import.meta.env)
  } catch (error) {
    return (
      // A deployment mistake, said in the Locale; the fix names env
      // variables and files, so that detail stays English and is marked so
      // (WCAG 3.1.2).
      <FormError className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-600">
        {formatMessage({ id: 'map.misconfigured' })}
        {error instanceof Error && (
          <>
            {' '}
            <span lang="en">{error.message}</span>
          </>
        )}
      </FormError>
    )
  }
  if (config.provider === 'google') {
    return (
      <GoogleMapPicker
        apiKey={config.apiKey}
        position={position}
        onPick={onPick}
        onLookingUpChange={onLookingUpChange}
      />
    )
  }
  return <LeafletMapPicker position={position} onPick={onPick} />
}
