import { useState } from 'react'
import { api } from '../services/api.js'
import { pct } from '../utils/format.js'
import { Status, useLoad } from './useLoad.jsx'

// Matrice de similarité entre lots (taux de recouvrement des embeddings CNN, cf. /lots/similarity).
// Survol d'une case : sa ligne et sa colonne sont mises en avant, le reste s'estompe.

const reading = (s) => (s >= 0.7
  ? 'Très proches : annoter l’un couvre en grande partie l’autre'
  : s >= 0.3
    ? 'En partie proches : une partie des images se retrouve dans l’autre lot'
    : 'Différents : chaque lot apporte des images nouvelles')

export default function LotSimilarity({ refreshKey }) {
  const { data, error, loading } = useLoad(api.lotSimilarity, [refreshKey])
  const [hover, setHover] = useState(null) // {a, b}
  const lots = data?.lots || []
  const pair = (a, b) => data.pairs.find((p) => (p.lot_a === a && p.lot_b === b) || (p.lot_a === b && p.lot_b === a))

  const cellProps = (a, b) => ({
    onPointerEnter: () => setHover({ a, b }),
    onPointerLeave: () => setHover(null),
    onFocus: () => setHover({ a, b }),
    onBlur: () => setHover(null),
  })

  return (
    <div className="card">
      <h2>Similarité entre lots</h2>
      <Status loading={loading && !data} error={error} empty={lots.length < 2 && 'Il faut au moins deux lots traités.'}>
        <div className="table-wrap flat">
          <table className={`matrix${hover ? ' hovering' : ''}`}>
            <thead>
              <tr>
                <th />
                {lots.map((l) => <th key={l} className={`mono n${hover?.b === l ? ' hl' : ''}`}>{l}</th>)}
              </tr>
            </thead>
            <tbody>
              {lots.map((a) => (
                <tr key={a}>
                  <th className={`mono${hover?.a === a ? ' hl' : ''}`}>{a} <span className="small">({data.sizes[a]})</span></th>
                  {lots.map((b) => {
                    const cross = hover && (hover.a === a || hover.b === b)
                    if (a === b) return <td key={b} className={`n diag${cross ? ' cross' : ''}`}>—</td>
                    const p = pair(a, b)
                    const on = hover?.a === a && hover?.b === b
                    return (
                      <td
                        key={b}
                        tabIndex={0}
                        className={`n cell${cross ? ' cross' : ''}${on ? ' on' : ''}`}
                        style={{ '--s': p.score, color: p.score > 0.7 ? '#fff' : undefined }}
                        aria-label={`${a} et ${b} : ${pct(p.score, 0)}. ${reading(p.score)}`}
                        {...cellProps(a, b)}
                      >
                        {pct(p.score, 0)}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="matrix-key small" aria-hidden="true">
          <span>Différents</span>
          <span className="matrix-ramp" />
          <span>Très proches</span>
          <span className="matrix-ticks">0 % · 30 % · 70 % · 100 %</span>
        </div>
      </Status>
    </div>
  )
}
