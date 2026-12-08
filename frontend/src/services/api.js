const BASE = import.meta.env.VITE_API_URL || '/api'

async function request(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, options)
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch { /* corps non JSON */ }
    throw new Error(`${res.status} — ${detail}`)
  }
  return res.json()
}

export const api = {
  health: () => request('/health'),
  readmes: () => request('/readmes'),
  lots: () => request('/lots'),
  annotationPlan: () => request('/lots/annotation-plan'),
  // Prédit le lot avec le champion et renvoie le CSV (Blob) et le nom de fichier proposé par l'API.
  predictLot: async (lot) => {
    const res = await fetch(`${BASE}/lots/${encodeURIComponent(lot)}/predict`, { method: 'POST' })
    if (!res.ok) {
      let detail = res.statusText
      try { detail = (await res.json()).detail } catch { /* corps non JSON */ }
      throw new Error(detail)
    }
    const cd = res.headers.get('Content-Disposition') || ''
    const name = /filename="([^"]+)"/.exec(cd)?.[1] || `predictions_${lot}.csv`
    return { blob: await res.blob(), name, model: res.headers.get('X-Model'), rows: res.headers.get('X-Rows') }
  },
  lotSimilarity: () => request('/lots/similarity'),
  // Ajoute un lot depuis une archive zip (dossier lotN/ ou images à plat).
  uploadLot: (file) => {
    const body = new FormData()
    body.append('file', file)
    return request('/lots/upload', { method: 'POST', body })
  },
  lotImages: (lot) => request(`/lots/${encodeURIComponent(lot)}/images`),
  // Écrit les annotations dans app/data/<lot>/labels.csv (fusion : les images absentes du
  // paquet gardent leur ligne, vide ou déjà remplie).
  saveLabels: (lot, labels) => request(`/annotations/${encodeURIComponent(lot)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ labels }),
  }),
  images: (params = {}) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString()
    return request(`/images${q ? `?${q}` : ''}`)
  },
  imageDetail: (id) => request(`/images/${id}`),
  attention: (id, arch, attribute) => request(`/images/${id}/attention?arch=${encodeURIComponent(arch)}&attribute=${attribute}`),
  imageUrl: (id) => `${BASE}/images/${id}/file`,
  // Image après prétraitement (ce qui entre dans les CNN) ; inverted : fond noir, comme le tenseur.
  preprocessedUrl: (id, inverted = false) => `${BASE}/images/${id}/preprocessed${inverted ? '?inverted=true' : ''}`,
  models: () => request('/models'),
  architectures: () => request('/models/architectures'),
  // Entraînement à la demande : archs = null pour tous les CNN, ou ['cnn5_oeil_dents'].
  trainModels: (architectures) => request('/models/train', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ architectures }),
  }),
  trainRequests: () => request('/models/train-requests?limit=1'),
  realPerformance: () => request('/models/real-performance'),
  uncertainty: () => request('/models/uncertainty'),
  pipelineHealth: () => request('/pipeline/health'),
  unblockPipeline: () => request('/pipeline/unblock', { method: 'POST' }),
  drift: () => request('/drift'),
  driftReportUrl: (id) => `${BASE}/drift/${id}/report`,
  alerts: () => request('/alerts'),
  acknowledgeAlert: (id) => request(`/alerts/${id}/acknowledge`, { method: 'POST' }),
  events: () => request('/events?limit=60'),
  // Journal de l'API collecté par OpenTelemetry (table api_logs).
  logs: ({ level, q, route, limit = 200 } = {}) => request('/logs?' + new URLSearchParams(
    Object.entries({ level, q, route, limit }).filter(([, v]) => v !== undefined && v !== null && v !== ''),
  )),
}
