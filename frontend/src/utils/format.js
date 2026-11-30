export const pct = (v, digits = 1) => (v == null ? '—' : `${(v * 100).toFixed(digits)} %`)
export const num = (v, digits = 3) => (v == null ? '—' : Number(v).toFixed(digits))

const STATUS = {
  detected: 'détecté',
  queued: 'en file',
  ingesting: 'réception',
  ingested: 'reçu',
  predicted: 'prédit',
  awaiting_annotation: 'annotation demandée',
  drift_detected: 'drift',
  drift_awaiting_annotation: 'drift · annotation demandée',
  done: 'terminé',
}
export const statusLabel = (s) => STATUS[s] || s
export const isAlertStatus = (s) => s && s.startsWith('drift')
// Lot en cours de traitement par la pipeline (pastille animée dans le tableau des lots).
export const isLiveStatus = (s) => ['detected', 'queued', 'ingesting', 'ingested'].includes(s)

export const ATTRIBUTE_LABELS = {
  scale_type: 'Écailles',
  dorsal_type: 'Nageoire dorsale',
  wing_type: 'Nageoire pectorale',
  pelvic_type: 'Nageoire pelvienne',
  tail_type: 'Queue',
  eye_type: 'Œil',
  has_teeth: 'Dents',
}

// Libellés courts (en-têtes de colonnes) et nombre de classes par attribut (cf. labels.csv).
export const ATTRIBUTE_SHORT = {
  scale_type: 'Écailles',
  dorsal_type: 'Dorsale',
  wing_type: 'Pectorale',
  pelvic_type: 'Pelvienne',
  tail_type: 'Queue',
  eye_type: 'Œil',
  has_teeth: 'Dents',
}
export const ATTRIBUTE_CLASSES = {
  scale_type: 4, dorsal_type: 2, wing_type: 2, pelvic_type: 2, tail_type: 6, eye_type: 2, has_teeth: 2,
}
// F1 macro attendu d'un tirage au hasard sur k classes équilibrées : environ 1/k.
export const chanceF1 = (attr) => 1 / ATTRIBUTE_CLASSES[attr]
// « Au niveau du hasard » : moins de 15 points au-dessus du hasard.
export const nearChance = (attr, f1) => f1 != null && f1 < chanceF1(attr) + 0.15

// Nom affiché d'un CNN : sans le préfixe technique « cnnN_ » (cnn1_vgg → vgg).
export const cnnName = (arch) => (arch || '').replace(/^cnn\d+_/, '')
export const modelName = (m) => `${cnnName(m.architecture)}${m.version ? ` v${m.version}` : ''}`
export const shortDate = (s) => (s ? s.slice(0, 16).replace(' ', ' à ') : '—')

// Bleu séquentiel clair → moyen pour les cellules de score : le texte sombre reste lisible partout.
const HEAT_LIGHT = [242, 248, 253]
const HEAT_DARK = [127, 182, 220]
export function heat(v) {
  const t = Math.max(0, Math.min(1, v ?? 0))
  return `rgb(${HEAT_LIGHT.map((l, i) => Math.round(l + (HEAT_DARK[i] - l) * t)).join(',')})`
}
export const params = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1).replace('.', ',')} M` : `${Math.round(n / 1e3)} k`)
