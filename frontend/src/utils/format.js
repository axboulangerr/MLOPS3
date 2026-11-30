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

export const ATTRIBUTE_LABELS = {
  scale_type: 'Écailles',
  dorsal_type: 'Nageoire dorsale',
  wing_type: 'Nageoire pectorale',
  pelvic_type: 'Nageoire pelvienne',
  tail_type: 'Queue',
  eye_type: 'Œil',
  has_teeth: 'Dents',
}
