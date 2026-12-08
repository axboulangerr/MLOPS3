import { useEffect, useState } from 'react'
import { api } from '../services/api.js'
import { Status, useLoad } from './useLoad.jsx'

// Journal de l'API, collecté par OpenTelemetry (app/core/telemetry.py → table api_logs).
// Chaque requête HTTP et chaque log applicatif y laisse une ligne ; les mêmes données
// alimentent la section « Journal de l'API » du tableau de bord Grafana.

const LEVELS = [
  { value: '', label: 'Tout' },
  { value: 'INFO', label: 'Info et plus' },
  { value: 'WARNING', label: 'Avertissements et plus' },
  { value: 'ERROR', label: 'Erreurs seules' },
]

// Sévérités OpenTelemetry : 9 = INFO, 13 = WARNING, 17 = ERROR, 21 = FATAL.
const toneOf = (n) => (n >= 17 ? 'fail' : n >= 13 ? 'watch' : '')
const statusTone = (s) => (s >= 500 ? 'fail' : s >= 400 ? 'watch' : '')
const ms = (v) => (v === null || v === undefined ? '' : `${v < 10 ? v.toFixed(1) : Math.round(v)} ms`)
const heure = (ts) => (ts || '').slice(11, 19)

export default function LogsView() {
  const [level, setLevel] = useState('')
  const [search, setSearch] = useState('')
  const [route, setRoute] = useState('')
  const [limit, setLimit] = useState(200)
  const [live, setLive] = useState(true)
  const [tick, setTick] = useState(0)
  const [open, setOpen] = useState(null)

  // Suivi en direct : l'API est interrogée toutes les 5 s tant que la case est cochée.
  useEffect(() => {
    if (!live) return undefined
    const t = setInterval(() => setTick((n) => n + 1), 5000)
    return () => clearInterval(t)
  }, [live])

  const logs = useLoad(() => api.logs({ level, q: search, route, limit }), [level, search, route, limit, tick])
  const rows = logs.data || []

  // Routes proposées : celles réellement appelées, mémorisées au fil des chargements pour que
  // la liste ne se réduise pas à la seule route filtrée.
  const [routes, setRoutes] = useState([])
  useEffect(() => {
    const vus = rows.map((r) => r.http_route).filter(Boolean)
    if (vus.length) setRoutes((old) => [...new Set([...old, ...vus])].sort())
  }, [rows])

  const requetes = rows.filter((r) => r.http_status !== null)
  const erreurs = requetes.filter((r) => r.http_status >= 500).length
  const refus = requetes.filter((r) => r.http_status >= 400 && r.http_status < 500).length
  const latence = requetes.length
    ? requetes.reduce((s, r) => s + (r.duration_ms || 0), 0) / requetes.length
    : null

  return (
    <div className="stack">
      <div className="card">
        <div className="toolbar wrap">
          <label className="field">
            Niveau
            <select value={level} onChange={(e) => setLevel(e.target.value)}>
              {LEVELS.map((l) => <option key={l.value} value={l.value}>{l.label}</option>)}
            </select>
          </label>
          <label className="field">
            Route
            <select value={route} onChange={(e) => setRoute(e.target.value)}>
              <option value="">Toutes</option>
              {routes.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </label>
          <label className="field logs-search">
            Recherche dans le message
            <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="lot12, timeout, predict…" />
          </label>
          <label className="field">
            Lignes
            <select value={limit} onChange={(e) => setLimit(Number(e.target.value))}>
              {[100, 200, 500, 1000].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <label className="field logs-live">
            <span>&nbsp;</span>
            <span className="logs-live-box">
              <input type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} />
              Suivre en direct
            </span>
          </label>
          <button className="ghost small-btn" onClick={logs.reload}>Rafraîchir</button>
        </div>
        <div className="logs-kpis">
          <Kpi label="Requêtes" value={requetes.length} />
          <Kpi label="Erreurs serveur" value={erreurs} tone={erreurs ? 'fail' : ''} />
          <Kpi label="Erreurs client" value={refus} tone={refus ? 'watch' : ''} />
          <Kpi label="Latence moyenne" value={latence === null ? '—' : ms(latence)} />
          <Kpi label="Dernière ligne" value={rows[0] ? `${heure(rows[0].ts)} UTC` : '—'} />
        </div>
      </div>

      <Status
        loading={logs.loading && !rows.length}
        error={logs.error}
        empty={!rows.length && "Aucun log pour ces filtres. L'API écrit une ligne à chaque requête : naviguez dans le site puis revenez."}
      >
        <div className="card table-wrap">
          <table className="logs-table">
            <thead>
              <tr>
                <th>Heure (UTC)</th><th>Niveau</th><th>Requête</th><th>Statut</th>
                <th>Durée</th><th>Message</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const detail = open === r.id
                const extra = r.attributes && Object.keys(r.attributes).length ? r.attributes : null
                return (
                  <tr key={r.id} className={detail ? 'open' : undefined}>
                    <td className="mono small">{heure(r.ts)}</td>
                    <td><span className={`status-pill ${toneOf(r.severity_number)}`}>{r.severity}</span></td>
                    <td className="mono small">
                      {r.http_route ? `${r.http_method} ${r.http_route}` : <span className="small">{r.logger}</span>}
                    </td>
                    <td className={`mono ${statusTone(r.http_status)}`}>{r.http_status ?? ''}</td>
                    <td className="mono small">{ms(r.duration_ms)}</td>
                    <td className="logs-message">
                      <span className={toneOf(r.severity_number)}>{r.body}</span>
                      {extra && (
                        <button className="ghost small-btn" onClick={() => setOpen(detail ? null : r.id)}>
                          {detail ? 'Masquer' : 'Détails'}
                        </button>
                      )}
                      {detail && extra && (
                        <pre className="logs-detail mono small">
                          {r.trace_id ? `trace_id : ${r.trace_id}\n` : ''}
                          {JSON.stringify(extra, null, 2)}
                        </pre>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </Status>

      <p className="notice small">
        Collecté par OpenTelemetry, conservé 7 jours par défaut (<span className="mono">API_LOG_RETENTION_DAYS</span>).
        Les sondes <span className="mono">/health</span> et la documentation ne sont pas tracées.
        Mêmes données, avec les courbes dans le temps : section « Journal de l'API » du tableau de bord Grafana.
      </p>
    </div>
  )
}

function Kpi({ label, value, tone }) {
  return (
    <div className="logs-kpi">
      <span className="small">{label}</span>
      <strong className={tone}>{value}</strong>
    </div>
  )
}
