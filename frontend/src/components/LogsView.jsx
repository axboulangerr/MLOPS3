import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../services/api.js'
import { Status, useLoad } from './useLoad.jsx'

// Page « Logs » : journal en direct des logs OpenTelemetry (modules app.* de l'API et de la pipeline),
// gardés dans SQLite par app/core/telemetry.py.

const LEVELS = [
  { id: '', label: 'Tous niveaux' },
  { id: 'INFO', label: 'Info et plus' },
  { id: 'WARNING', label: 'Avertissements et erreurs' },
  { id: 'ERROR', label: 'Erreurs seulement' },
]
const LEVEL_PILL = { WARNING: 'watch', ERROR: 'fail', CRITICAL: 'fail' }
const LEVEL_LABEL = { DEBUG: 'Debug', INFO: 'Info', WARNING: 'Avert.', ERROR: 'Erreur', CRITICAL: 'Critique' }
const MAX_ROWS = 500
const LIVE_MS = 3000

// Horodatage UTC « YYYY-MM-DD HH:MM:SS.mmm » → millisecondes.
const toMs = (s) => Date.parse(`${s.replace(' ', 'T')}Z`)
const today = new Date().toDateString()
function clock(s) {
  if (!s) return '—'
  const d = new Date(toMs(s))
  const time = `${d.toLocaleTimeString('fr-FR')}.${String(d.getMilliseconds()).padStart(3, '0')}`
  return d.toDateString() === today ? time : `${d.toLocaleDateString('fr-FR')} ${time}`
}
const shortLogger = (name) => name.replace(/^app\.(services|core|api\.routes)\./, '')

export default function LogsView() {
  // Services connus (filtre) : seule information reprise de l'état de la télémétrie.
  const status = useLoad(api.telemetryStatus)
  return <LogsPanel services={status.data?.services || []} />
}

// ------------------------------------------------------------------ journal

function useDebounced(value, ms = 300) {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return v
}

function LogsPanel({ services }) {
  const [level, setLevel] = useState('')
  const [service, setService] = useState('')
  const [lotInput, setLotInput] = useState('')
  const [qInput, setQInput] = useState('')
  const [live, setLive] = useState(true)
  const [rows, setRows] = useState(null)
  const [error, setError] = useState(null)
  const lot = useDebounced(lotInput.trim())
  const q = useDebounced(qInput.trim())
  const lastId = useRef(0)

  const filters = { level, service, lot, q }
  const key = JSON.stringify(filters)

  // Filtres changés : on recharge tout.
  useEffect(() => {
    let cancelled = false
    setRows(null)
    api.telemetryLogs({ ...filters, limit: 200 })
      .then((data) => {
        if (cancelled) return
        lastId.current = data[0]?.id || 0
        setRows(data)
        setError(null)
      })
      .catch((e) => !cancelled && setError(e))
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  // Suivi en direct : seulement les lignes plus récentes que la dernière reçue.
  const poll = useCallback(() => {
    api.telemetryLogs({ ...filters, after_id: lastId.current, limit: 200 })
      .then((data) => {
        if (!data.length) return
        lastId.current = data[0].id
        setRows((prev) => [...data, ...(prev || [])].slice(0, MAX_ROWS))
      })
      .catch(() => { /* API momentanément injoignable : on réessaie au prochain tour */ })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  useEffect(() => {
    if (!live) return undefined
    const t = setInterval(poll, LIVE_MS)
    return () => clearInterval(t)
  }, [live, poll])

  return (
    <div className="card table-wrap">
      <div className="logs-filters pad">
        <select aria-label="Niveau" value={level} onChange={(e) => setLevel(e.target.value)}>
          {LEVELS.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
        </select>
        <select aria-label="Service" value={service} onChange={(e) => setService(e.target.value)}>
          <option value="">Tous les services</option>
          {services.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <input aria-label="Lot" placeholder="Lot (ex. lot3)" value={lotInput} onChange={(e) => setLotInput(e.target.value)} />
        <input aria-label="Recherche" className="grow" placeholder="Rechercher dans les messages" value={qInput} onChange={(e) => setQInput(e.target.value)} />
        <label className="live-toggle">
          <input type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} />
          <span className={live ? 'live-dot on' : 'live-dot'} aria-hidden="true" />
          Suivi en direct
        </label>
      </div>
      <Status loading={!rows && !error} error={error} empty={rows?.length === 0 && 'Aucun log pour ces filtres.'}>
        <table className="log-table">
          <thead>
            <tr><th>Heure</th><th>Niveau</th><th>Service</th><th>Lot</th><th>Source</th><th>Message</th></tr>
          </thead>
          <tbody>
            {rows?.map((r) => (
              <tr key={r.id} className={LEVEL_PILL[r.level] === 'fail' ? 'log-error' : ''}>
                <td className="mono small nowrap">{clock(r.created_at)}</td>
                <td><span className={`status-pill ${LEVEL_PILL[r.level] || ''}`}>{LEVEL_LABEL[r.level] || r.level}</span></td>
                <td className="small nowrap">{r.service}</td>
                <td className="mono">{r.lot || '—'}</td>
                <td className="mono small nowrap" title={r.logger}>{shortLogger(r.logger)}</td>
                <td className="log-msg">{r.message}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows?.length >= MAX_ROWS && <p className="notice small pad">Seules les {MAX_ROWS} dernières lignes sont affichées : affinez les filtres.</p>}
      </Status>
    </div>
  )
}
