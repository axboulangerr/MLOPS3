// Icônes dessinées pour Léviathan : grille 24, trait 1.75, extrémités arrondies, couleur héritée.
const base = {
  width: 20,
  height: 20,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.75,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  'aria-hidden': true,
  focusable: 'false',
}

// Lots : piles de couches
export const IconLots = (p) => (
  <svg {...base} {...p}>
    <path d="M12 3 3 7.5 12 12l9-4.5L12 3Z" />
    <path d="m3 12 9 4.5 9-4.5" />
    <path d="m3 16.5 9 4.5 9-4.5" />
  </svg>
)

// Images : cadre et horizon
export const IconImages = (p) => (
  <svg {...base} {...p}>
    <rect x="3" y="4.5" width="18" height="15" rx="2.5" />
    <circle cx="8.5" cy="9.5" r="1.6" />
    <path d="m21 15.5-4.6-4.6a1.5 1.5 0 0 0-2.1 0L5 19.5" />
  </svg>
)

// Modèles : réseau de neurones à trois couches
export const IconModels = (p) => (
  <svg {...base} {...p}>
    <circle cx="5" cy="7" r="2" />
    <circle cx="5" cy="17" r="2" />
    <circle cx="12" cy="12" r="2" />
    <circle cx="19" cy="7" r="2" />
    <circle cx="19" cy="17" r="2" />
    <path d="m6.8 7.9 3.4 3.2M6.8 16.1l3.4-3.2M13.8 11.1l3.4-3.2M13.8 12.9l3.4 3.2" />
  </svg>
)

// Drift : houle qui se déforme
export const IconDrift = (p) => (
  <svg {...base} {...p}>
    <path d="M3 9c2.2 0 2.2-2 4.5-2S9.8 9 12 9s2.3-2 4.5-2S18.8 9 21 9" />
    <path d="M3 15c2.2 0 2.2-3.5 4.5-3.5S9.8 17 12 17s2.3-5 4.5-5 2.3 3 4.5 3" />
  </svg>
)

// Lien externe
export const IconCompare = (p) => (
  <svg {...base} {...p}>
    <path d="M4 20h16" />
    <path d="M7 16V10M12 16V5M17 16v-8" />
  </svg>
)

// Logs : lignes de journal et pouls d'une trace
export const IconLogs = (p) => (
  <svg {...base} {...p}>
    <path d="M4 6h10M4 10h7M4 14h5M4 18h8" />
    <path d="M13 15h2l1.5-3 2 6 1.5-3H21" />
  </svg>
)

export const IconReadme = (p) => (
  <svg {...base} {...p}>
    <path d="M4 5.5A1.5 1.5 0 0 1 5.5 4H11v16H5.5A1.5 1.5 0 0 1 4 18.5z" />
    <path d="M20 5.5A1.5 1.5 0 0 0 18.5 4H13v16h5.5a1.5 1.5 0 0 0 1.5-1.5z" />
    <path d="M7 8h1.5M7 11h1.5M15.5 8H17M15.5 11H17" />
  </svg>
)

export const IconUpload = (p) => (
  <svg {...base} width={20} height={20} {...p}>
    <path d="M12 15V4" />
    <path d="m7 9 5-5 5 5" />
    <path d="M4 15v3.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V15" />
  </svg>
)

export const IconExternal = (p) => (
  <svg {...base} width={16} height={16} {...p}>
    <path d="M14 4h6v6" />
    <path d="M20 4 10.5 13.5" />
    <path d="M18 14v4.5A1.5 1.5 0 0 1 16.5 20h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6H10" />
  </svg>
)

// Marque : nageoire caudale qui sort de l'eau
export const LeviathanMark = (p) => (
  <svg width="28" height="28" viewBox="0 0 32 32" fill="none" aria-hidden="true" focusable="false" {...p}>
    <rect width="32" height="32" rx="8" fill="var(--accent)" />
    <path
      d="M16 22c0-4.2-.8-7.6-3.4-10.2C10.8 10 8.3 9.3 6 9.6c1.6 1.4 2.4 3.3 2.6 5.3M16 22c0-4.2.8-7.6 3.4-10.2C21.2 10 23.7 9.3 26 9.6c-1.6 1.4-2.4 3.3-2.6 5.3"
      stroke="#fff"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
    <path d="M6.5 24.5c1.6 0 1.6-1.2 3.2-1.2s1.6 1.2 3.2 1.2 1.6-1.2 3.1-1.2 1.6 1.2 3.2 1.2 1.6-1.2 3.2-1.2 1.6 1.2 3.1 1.2" stroke="#bfe3f7" strokeWidth="1.6" strokeLinecap="round" />
  </svg>
)
