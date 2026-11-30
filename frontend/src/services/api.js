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
  lotImages: (lot) => request(`/lots/${encodeURIComponent(lot)}/images`),
  images: (params = {}) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString()
    return request(`/images${q ? `?${q}` : ''}`)
  },
  imageDetail: (id) => request(`/images/${id}`),
  imageUrl: (id) => `${BASE}/images/${id}/file`,
  models: () => request('/models'),
  architectures: () => request('/models/architectures'),
  drift: () => request('/drift'),
  driftReportUrl: (id) => `${BASE}/drift/${id}/report`,
  alerts: () => request('/alerts'),
  events: () => request('/events?limit=60'),
}
