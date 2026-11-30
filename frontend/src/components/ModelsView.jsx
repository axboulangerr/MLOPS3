import { useMemo, useState } from 'react'
import { api } from '../services/api.js'
import {
  ATTRIBUTE_LABELS, ATTRIBUTE_SHORT, chanceF1, heat, nearChance, params, pct, shortDate,
} from '../utils/format.js'
import { Status, useLoad } from './useLoad.jsx'
import { TipBody, useTooltip } from './Tooltip.jsx'
import ArchitectureDiagram from './models/ArchitectureDiagram.jsx'

const ATTRS = Object.keys(ATTRIBUTE_SHORT)

// Page Modèles : une carte par CNN ; au clic, son schéma de couches et les statistiques de chaque version.
export default function ModelsView() {
  const models = useLoad(api.models)
  const archs = useLoad(api.architectures)
  // Sélection dans l'adresse (#models/<cnn>) : lien partageable vers un CNN précis.
  const [selected, setSelectedState] = useState(() => location.hash.split('/')[1] || null)
  const setSelected = (arch) => {
    setSelectedState(arch)
    history.replaceState(null, '', `#models/${arch}`)
  }
  const { bind, node: tip } = useTooltip()

  const byArch = useMemo(() => {
    const out = {}
    for (const m of models.data || []) (out[m.architecture] ||= []).push(m)
    for (const list of Object.values(out)) list.sort((a, b) => (b.version || 0) - (a.version || 0))
    return out
  }, [models.data])

  const list = archs.data || []
  const championArch = (models.data || []).find((m) => m.is_champion)?.architecture
  const current = list.find((a) => a.arch === selected) || list.find((a) => a.arch === championArch) || list[0]

  return (
    <Status loading={(models.loading && !models.data) || (archs.loading && !archs.data)} error={models.error || archs.error}>
      <div className="cnn-cards" role="list">
        {list.map((a) => (
          <CnnCard key={a.arch} arch={a} versions={byArch[a.arch] || []} selected={a.arch === current?.arch}
            onSelect={() => setSelected(a.arch)} bind={bind} />
        ))}
      </div>
      {current && <CnnDetail arch={current} versions={byArch[current.arch] || []} bind={bind} />}
      {tip}
    </Status>
  )
}

function CnnCard({ arch, versions, selected, onSelect, bind }) {
  const latest = versions[0]
  const isChampion = versions.some((v) => v.is_champion)
  return (
    <button type="button" role="listitem" className={`cnn-card ${selected ? 'selected' : ''}`} aria-pressed={selected} onClick={onSelect}>
      <span className="cnn-card-head">
        <span className="mono cnn-name">{arch.arch}</span>
        {isChampion && <span className="tag">champion</span>}
      </span>
      <span className="cnn-family">{arch.family}</span>
      <span className="cnn-figures">
        <span><span className="fig-label">F1 macro</span><span className="fig-value">{latest ? pct(latest.val_mean_f1) : '—'}</span></span>
        <span><span className="fig-label">Versions</span><span className="fig-value">{versions.length || '—'}</span></span>
        <span><span className="fig-label">Paramètres</span><span className="fig-value">{params(arch.params)}</span></span>
      </span>
      {latest ? (
        <span className="cnn-strip" aria-label={`Scores par attribut de ${arch.arch} v${latest.version}`}>
          {ATTRS.map((a) => {
            const v = latest.metrics[`f1_${a}`]
            return (
              <span key={a} className="strip-cell" style={{ background: heat(v) }}
                {...bind(<TipBody value={pct(v)} label={`${ATTRIBUTE_LABELS[a]} · v${latest.version}`} details={[`Hasard : ${pct(chanceF1(a), 0)}`]} />)}>
                <span className="strip-label">{ATTRIBUTE_SHORT[a].slice(0, 3)}</span>
              </span>
            )
          })}
        </span>
      ) : (
        <span className="cnn-empty">Pas encore entraîné</span>
      )}
    </button>
  )
}

function CnnDetail({ arch, versions, bind }) {
  return (
    <section className="cnn-detail" aria-labelledby="cnn-detail-title">
      <header className="cnn-detail-head">
        <h2 id="cnn-detail-title"><span className="mono">{arch.arch}</span></h2>
        <span className="small">{arch.family} · {params(arch.params)} paramètres · entrée {arch.input.join(' × ')}</span>
      </header>

      <div className="card">
        <h3>Architecture</h3>
        <ArchitectureDiagram arch={arch} bind={bind} />
        <p className="chart-key small">
          <span className="key-box conv" aria-hidden="true" /> convolution
          <span className="key-box block" aria-hidden="true" /> bloc
          <span className="key-box pool" aria-hidden="true" /> pooling
          <span className="key-box flat" aria-hidden="true" /> vecteur
          · hauteur = résolution, épaisseur = nombre de canaux
        </p>
      </div>

      <div className="card table-wrap">
        <h3 className="pad">Versions</h3>
        {versions.length ? (
          <table className="versions">
            <thead>
              <tr>
                <th>Version</th><th className="n">F1 macro</th><th className="n">7 justes</th>
                {ATTRS.map((a) => <th key={a} className="n">{ATTRIBUTE_SHORT[a]}</th>)}
                <th className="n">Images annotées</th><th>Configuration</th><th>Date</th>
              </tr>
            </thead>
            <tbody>
              {versions.map((m) => (
                <tr key={m.id}>
                  <td className="nowrap">
                    <span className="version">v{m.version}</span>
                    {m.is_champion && <span className="tag">champion</span>}
                  </td>
                  <td className="n strong">{pct(m.val_mean_f1)}</td>
                  <td className="n">{pct(m.val_exact_match, 0)}</td>
                  {ATTRS.map((a) => {
                    const v = m.metrics[`f1_${a}`]
                    return (
                      <td key={a} className="n heat-cell" style={{ background: heat(v) }} tabIndex={0}
                        {...bind(<TipBody value={pct(v)} label={`${ATTRIBUTE_LABELS[a]} · v${m.version}`}
                          details={[`Hasard : ${pct(chanceF1(a), 0)}${nearChance(a, v) ? ' — au niveau du hasard' : ''}`]} />)}>
                        {pct(v, 0)}
                      </td>
                    )
                  })}
                  <td className="n" title={Object.entries(m.train_lots || {}).map(([l, n]) => `${l} (${n})`).join(', ')}>
                    {m.n_train != null ? `${m.n_train} + ${m.n_val}` : '—'}
                  </td>
                  <td className="small nowrap">{m.config || '—'}</td>
                  <td className="small nowrap">{shortDate(m.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="notice pad">Aucune version entraînée pour l’instant.</p>
        )}
      </div>
    </section>
  )
}
