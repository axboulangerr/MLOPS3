import { useState } from 'react'
import { api } from '../services/api.js'
import { pct } from '../utils/format.js'
import { Status, useLoad } from './useLoad.jsx'

// Statuts calibrés (cf. app/services/drift.py) : seul « drift » crée une alerte.
const STATUS = {
  stable: { label: 'Stable', cls: '' },
  watch: { label: 'À surveiller', cls: 'watch' },
  drift: { label: 'Drift', cls: 'fail' },
}
const statusOf = (d) => d.status || (d.dataset_drift ? 'drift' : 'stable') // anciens rapports

export default function DriftView() {
  const drift = useLoad(api.drift)
  const alerts = useLoad(api.alerts)
  const events = useLoad(api.events)
  const [history, setHistory] = useState(false)

  // Dernier rapport de chaque lot, dans l'ordre des lots.
  const latest = Object.values((drift.data || []).reduce((acc, d) => {
    if (!acc[d.lot] || acc[d.lot].id < d.id) acc[d.lot] = d
    return acc
  }, {})).sort((a, b) => a.lot.localeCompare(b.lot, 'fr', { numeric: true }))

  const ack = async (id) => {
    await api.acknowledgeAlert(id)
    alerts.reload()
  }
  const open = (alerts.data || []).filter((a) => !a.acknowledged)
  const closed = (alerts.data || []).filter((a) => a.acknowledged)

  return (
    <div className="stack">
      <Status loading={drift.loading} error={drift.error} empty={drift.data?.length === 0 && 'Aucun rapport Evidently.'}>
        <div className="card table-wrap">
          <h2 className="pad">Drift par lot</h2>
          <DriftTable rows={latest} />
          <p className="drift-key small pad">
            <span className="status-pill">Stable</span> écart dans la marge du hasard
            <span className="status-pill watch">À surveiller</span> écart réel mais limité
            <span className="status-pill fail">Drift</span> écart important ou confiance en baisse : alerte
          </p>
          <details className="drift-history pad" open={history} onToggle={(e) => setHistory(e.target.open)}>
            <summary>Historique des analyses ({drift.data?.length || 0})</summary>
            {history && <DriftTable rows={drift.data || []} withDate />}
          </details>
        </div>
      </Status>
      <div className="two">
        <Status loading={alerts.loading} error={alerts.error}>
          <div className="card">
            <h2>Alertes ouvertes</h2>
            {open.length ? (
              <ul className="list alerts">
                {open.map((a) => (
                  <li key={a.id}>
                    <span className="mono small">{a.created_at}</span>
                    <span className="fail">{a.message}</span>
                    <button className="ghost small-btn" onClick={() => ack(a.id)}>Marquer comme traitée</button>
                  </li>
                ))}
              </ul>
            ) : <p className="notice">Aucune alerte ouverte.</p>}
            {closed.length > 0 && <p className="notice small">{closed.length} alerte(s) traitée(s)</p>}
          </div>
        </Status>
        <Status loading={events.loading} error={events.error}>
          <div className="card">
            <h2>Journal de la pipeline</h2>
            <ul className="list">
              {events.data?.map((e) => (
                <li key={e.id}>
                  <span className="mono">{e.created_at}</span> <span className="mono">{e.lot || '—'}</span>{' '}
                  <strong>{e.step}</strong> <span className={e.status === 'alert' || e.status === 'drift' ? 'fail' : ''}>{e.status}</span>
                </li>
              ))}
            </ul>
          </div>
        </Status>
      </div>
    </div>
  )
}

function DriftTable({ rows, withDate = false }) {
  return (
    <table>
      <thead>
        <tr>
          {withDate && <th>Date</th>}
          <th>Lot</th><th>Statut</th><th className="n">Colonnes en écart</th><th className="n">Seuil</th>
          <th className="n">Confiance</th><th>Colonnes</th><th />
        </tr>
      </thead>
      <tbody>
        {rows.map((d) => {
          const st = STATUS[statusOf(d)]
          const low = d.confidence_floor != null && d.mean_confidence < d.confidence_floor
          return (
            <tr key={d.id}>
              {withDate && <td className="mono small nowrap">{d.created_at}</td>}
              <td className="mono">{d.lot}</td>
              <td><span className={`status-pill ${st.cls}`}>{st.label}</span></td>
              <td className="n">{d.n_drifted_columns}/{d.n_columns} <span className="small">({pct(d.drift_share, 0)})</span></td>
              <td className="n small">{d.share_threshold != null ? pct(d.share_threshold, 0) : '—'}</td>
              <td className={`n ${low ? 'fail' : ''}`}>
                {pct(d.mean_confidence)}
                {d.ref_confidence != null && <span className="small"> / {pct(d.ref_confidence)} en validation</span>}
              </td>
              <td className="small">{d.drifted_columns.join(', ') || '—'}</td>
              <td>{d.has_report && <a href={api.driftReportUrl(d.id)} target="_blank" rel="noreferrer">Rapport</a>}</td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}
