import { api } from '../services/api.js'
import { ATTRIBUTE_LABELS, pct } from '../utils/format.js'
import { Status, useLoad } from './useLoad.jsx'

export default function ModelsView() {
  const { data, error, loading } = useLoad(api.models)
  const attrs = Object.keys(ATTRIBUTE_LABELS)
  return (
    <Status loading={loading} error={error} empty={data?.length === 0 && 'Aucun modèle entraîné.'}>
      <div className="card table-wrap">
        <table>
          <thead>
            <tr>
              <th>Modèle</th><th>Configuration</th><th className="n">Images annotées</th><th className="n">F1 moyen</th><th className="n">Exact</th>
              {attrs.map((a) => <th key={a} className="n">{ATTRIBUTE_LABELS[a]}</th>)}
              <th className="n">Durée</th>
            </tr>
          </thead>
          <tbody>
            {data?.map((m) => (
              <tr key={m.id} className={m.is_champion ? 'champion-row' : ''}>
                <td>
                  <span className="mono">{m.architecture}</span>
                  {m.version ? <span className="version">v{m.version}</span> : null}
                  {m.is_champion ? <span className="tag">champion</span> : null}
                </td>
                <td className="small nowrap">{m.config || '—'}</td>
                <td className="n" title={lotsTitle(m)}>
                  {m.n_train != null ? <><strong>{m.n_train}</strong> <span className="small">+ {m.n_val} val</span></> : '—'}
                </td>
                <td className="n strong">{pct(m.val_mean_f1)}</td>
                <td className="n">{pct(m.val_exact_match)}</td>
                {attrs.map((a) => <td key={a} className="n">{pct(m.metrics[`f1_${a}`], 0)}</td>)}
                <td className="n">{m.train_seconds ? `${Math.round(m.train_seconds)} s` : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Status>
  )
}

function lotsTitle(m) {
  const lots = Object.entries(m.train_lots || {})
  if (!lots.length) return undefined
  return `Entraînement : ${lots.map(([l, n]) => `${l} (${n})`).join(', ')}`
}
