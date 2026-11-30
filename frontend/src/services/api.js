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
