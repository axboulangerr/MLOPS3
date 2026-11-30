import { api } from '../services/api.js'
import { num, pct } from '../utils/format.js'
import { Status, useLoad } from './useLoad.jsx'

// Matrice de similarité entre lots (taux de recouvrement des embeddings CNN, cf. /lots/similarity).
export default function LotSimilarity({ refreshKey }) {
  const { data, error, loading } = useLoad(api.lotSimilarity, [refreshKey])
  const lots = data?.lots || []
  const pair = (a, b) => data.pairs.find((p) => (p.lot_a === a && p.lot_b === b) || (p.lot_a === b && p.lot_b === a))

  return (
    <div className="card">
      <h2>Similarité entre lots</h2>
      <Status loading={loading && !data} error={error} empty={lots.length < 2 && 'Il faut au moins deux lots traités.'}>
        <div className="table-wrap flat">
          <table className="matrix">
            <thead>
              <tr>
                <th />
                {lots.map((l) => <th key={l} className="mono n">{l}</th>)}
              </tr>
            </thead>
            <tbody>
              {lots.map((a) => (
                <tr key={a}>
                  <th className="mono">{a} <span className="small">({data.sizes[a]})</span></th>
                  {lots.map((b) => {
                    if (a === b) return <td key={b} className="n diag">—</td>
                    const p = pair(a, b)
                    const [inB, inA] = p.lot_a === a ? [p.coverage_a_in_b, p.coverage_b_in_a] : [p.coverage_b_in_a, p.coverage_a_in_b]
                    return (
                      <td
                        key={b}
                        className="n cell"
                        style={{ '--s': p.score, color: p.score > 0.55 ? '#fff' : undefined }}
                        title={`${a} retrouvé dans ${b} : ${pct(inB, 0)}\n${b} retrouvé dans ${a} : ${pct(inA, 0)}\nsimilarité cosinus moyenne : ${num(p.mean_similarity, 3)}`}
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
      </Status>
    </div>
  )
}
