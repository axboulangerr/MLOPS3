import { useSyncExternalStore } from 'react'

// Vrai sur un écran de téléphone. Les graphiques SVG ont un viewBox fixe : mis à l'échelle d'un
// écran large vers 360 px, leur texte tombe à 4-5 px, illisible. Chaque graphique a donc une
// géométrie compacte (moins large, marges réduites) qui garde un texte à taille lisible.
const QUERY = '(max-width: 640px)'

const subscribe = (cb) => {
  const mq = window.matchMedia(QUERY)
  mq.addEventListener('change', cb)
  return () => mq.removeEventListener('change', cb)
}

export function useNarrow() {
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia(QUERY).matches,
    () => false, // rendu serveur / pré-rendu : on suppose un écran large
  )
}

// Choisit entre deux jeux de valeurs selon la largeur.
export const pick = (narrow, small, large) => (narrow ? small : large)
