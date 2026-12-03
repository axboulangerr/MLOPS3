import { useEffect, useState } from 'react'
import { api } from '../services/api.js'
import { isAlertStatus, isLiveStatus, pct, statusLabel } from '../utils/format.js'
import { Status, useLoad } from './useLoad.jsx'
import LotSimilarity from './LotSimilarity.jsx'
import LabelsEditor from './LabelsEditor.jsx'
import { pushNotification } from './ModelNotifications.jsx'

const DECISION = {
  annotated: { label: 'Annoté', cls: 'ok' },
  to_annotate: { label: 'À annoter', cls: 'todo' },
  not_needed: { label: 'Pas besoin', cls: '' },
  on_hold: { label: 'En attente (budget)', cls: 'hold' },
  pending: { label: 'Analyse en cours', cls: '' },
}

export default function LotsView({ go }) {
  const { data, error, loading, reload } = useLoad(api.lots)
  const plan = useLoad(api.annotationPlan, [data])
  const [editing, setEditing] = useState(null)   // lot dont on édite labels.csv
  // Les lots déposés dans app/data apparaissent sans recharger la page.
  useEffect(() => {
    const t = setInterval(reload, 15000)
    return () => clearInterval(t)
  }, [reload])

  const p = plan.data
  return (
    <>
      {p && <Budget plan={p} />}

      <Status loading={loading && !data} error={error} empty={data?.length === 0 && 'Aucun lot traité pour l’instant.'}>
        <div className="card table-wrap">
          <table>
            <thead>
              <tr>
                <th>Lot</th><th>Annotation</th><th className="n">Images à annoter</th><th className="n">Images nouvelles</th>
                <th>Pipeline</th><th className="n">Images</th><th className="n">Étiquetées</th><th className="n">Drift</th><th />
              </tr>
            </thead>
            <tbody>
              {data?.map((l) => {
                const d = p?.lots?.[l.name]
                const dec = DECISION[d?.decision] || { label: '…', cls: '' }
                return (
                  <tr key={l.name}>
                    <td className="mono">{l.name}</td>
                    <td>
                      <span className={`decision ${dec.cls}`}>
                        {dec.label}{d?.decision === 'to_annotate' ? ` · n°${d.rank}` : ''}
                      </span>
                      {d?.free && <span className="small"> hors budget</span>}
                    </td>
                    <td className="n strong">
                      {d?.decision === 'to_annotate'
                        ? `${d.to_annotate} / ${l.n_images - l.n_labeled}${d.budget_limited ? ' (budget)' : ''}`
                        : '—'}
                    </td>
                    <td className="n">{d?.novelty_share != null ? `${pct(d.novelty_share, 0)} (${d.n_novel})` : '—'}</td>
                    <td className={isAlertStatus(l.status) ? 'fail' : 'small'}>
                      {isLiveStatus(l.status) && <span className="live-dot" aria-hidden="true" />}
                      {statusLabel(l.status)}
                    </td>
                    <td className="n">{l.n_images}</td>
                    <td className="n">{l.n_labeled}</td>
                    <td className={`n ${l.dataset_drift ? 'fail' : ''}`}>{pct(l.drift_share, 0)}</td>
                    <td className="actions">
                      <PredictButton lot={l.name} />
                      <button className="secondary" onClick={() => setEditing(l.name)}
                        title={`Éditer app/data/${l.name}/labels.csv`}>Annoter</button>
                      <button className="ghost" onClick={() => go('images', l.name)}>Images</button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </Status>
      <LotSimilarity refreshKey={data} />
      {editing && <LabelsEditor lot={editing} onClose={() => setEditing(null)} onSaved={reload} />}
    </>
  )
}

function Budget({ plan }) {
  const { total, spent, planned, remaining_after_plan: left } = plan.budget
  return (
    <div className="card budget">
      <div className="budget-head">
        <h2>Budget d’annotation</h2>
        <span className="budget-ratio">
          <strong>{spent}</strong> / {total} <span className="small">· {Math.round((100 * spent) / total)} %</span>
        </span>
      </div>
      <div className="budget-bar" role="img" aria-label={`${spent} annotées, ${planned} prévues, ${left} restantes sur ${total}`}>
        <span className="spent" style={{ width: `${(100 * spent) / total}%` }} />
        <span className="planned" style={{ width: `${(100 * planned) / total}%` }} />
      </div>
    </div>
  )
}

// Prédit le lot avec le modèle champion et télécharge le CSV des classes prédites ; le succès est
// annoncé par une notification (cloche), seule une erreur reste affichée à côté du bouton.
function PredictButton({ lot }) {
  const [state, setState] = useState({ busy: false, error: null })
  const run = async () => {
    setState({ busy: true, error: null })
    try {
      const { blob, name, model, rows } = await api.predictLot(lot)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = name
      document.body.appendChild(a)
      a.click()
      a.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      setState({ busy: false, error: null })
      pushNotification(`CSV de prédiction téléchargé : ${lot}`, `${rows} images · ${model}\n${name}`)
    } catch (e) {
      setState({ busy: false, error: e.message })
    }
  }
  return (
    <span className="predict">
      <button type="button" className="secondary" onClick={run} disabled={state.busy} aria-busy={state.busy}>
        {state.busy ? 'Prédiction…' : 'Prédire'}
      </button>
      {state.error && <span className="predict-msg fail" role="alert">{state.error}</span>}
    </span>
  )
}
