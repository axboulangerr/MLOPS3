import { api } from '../services/api.js'
import { pct } from '../utils/format.js'
import { Status, useLoad } from './useLoad.jsx'

export default function DriftView() {
  const drift = useLoad(api.drift)
  const alerts = useLoad(api.alerts)
  const events = useLoad(api.events)
  return (
    <div className="stack">
      <Status loading={drift.loading} error={drift.error} empty={drift.data?.length === 0 && 'Aucun rapport Evidently.'}>
        <div className="card table-wrap">
          <h2>Rapports Evidently</h2>
          <table>
            <thead>
              <tr><th>Date</th><th>Lot</th><th className="n">Colonnes en drift</th><th className="n">Confiance</th><th>Colonnes</th><th /></tr>
            </thead>
            <tbody>
              {drift.data?.map((d) => (
                <tr key={d.id}>
                  <td className="mono">{d.created_at}</td>
                  <td className="mono">{d.lot}</td>
                  <td className={`n ${d.dataset_drift ? 'fail' : ''}`}>{d.n_drifted_columns}/{d.n_columns} ({pct(d.drift_share, 0)})</td>
                  <td className="n">{pct(d.mean_confidence)}</td>
                  <td className="small">{d.drifted_columns.join(', ') || '—'}</td>
                  <td>{d.has_report && <a href={api.driftReportUrl(d.id)} target="_blank" rel="noreferrer">Rapport</a>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Status>
      <div className="two">
        <Status loading={alerts.loading} error={alerts.error}>
          <div className="card">
            <h2>Alertes</h2>
            {alerts.data?.length ? (
              <ul className="list">
                {alerts.data.map((a) => (
                  <li key={a.id}><span className="mono">{a.created_at}</span> <span className="fail">{a.message}</span></li>
                ))}
              </ul>
            ) : <p className="notice">Aucune alerte.</p>}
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
