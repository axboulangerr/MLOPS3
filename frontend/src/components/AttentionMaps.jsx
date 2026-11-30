import { useEffect, useState } from 'react'
import { api } from '../services/api.js'
import { ATTRIBUTE_LABELS, ATTRIBUTE_SHORT, cnnName, pct } from '../utils/format.js'
import { useLoad } from './useLoad.jsx'

const ATTRS = Object.keys(ATTRIBUTE_SHORT)

// Cartes d'attention (HiResCAM) d'une image : un attribut choisi, les 5 CNN côte à côte.
// Rouge = zone qui a le plus poussé vers la classe prédite par ce CNN.
export default function AttentionMaps({ imageId }) {
  const archs = useLoad(api.architectures)
  const [attr, setAttr] = useState('eye_type')
  return (
    <section className="attention" aria-labelledby="attention-title">
      <h3 id="attention-title">Carte d’attention</h3>
      <div className="attr-chips" role="radiogroup" aria-label="Attribut">
        {ATTRS.map((a) => (
          <button key={a} role="radio" aria-checked={a === attr} className={a === attr ? 'on' : ''}
            onClick={() => setAttr(a)} title={ATTRIBUTE_LABELS[a]}>{ATTRIBUTE_SHORT[a]}</button>
        ))}
      </div>
      <div className="attention-grid">
        {(archs.data || []).map((a) => <AttentionCard key={a.arch} imageId={imageId} arch={a.arch} attr={attr} />)}
      </div>
      <p className="small attention-key"><span className="heat-ramp" aria-hidden="true" /> zone qui a décidé la prédiction</p>
    </section>
  )
}

function AttentionCard({ imageId, arch, attr }) {
  const [state, setState] = useState({ data: null, error: null })
  useEffect(() => {
    let live = true
    setState((s) => ({ data: s.data?.attribute === attr && s.data?.image_id === imageId ? s.data : null, error: null }))
    api.attention(imageId, arch, attr)
      .then((data) => live && setState({ data, error: null }))
      .catch((error) => live && setState({ data: null, error }))
    return () => { live = false }
  }, [imageId, arch, attr])

  const d = state.data
  return (
    <figure className={`attention-card${d?.correct === false ? ' wrong' : ''}`}>
      <div className="attention-img">
        {d ? <img src={d.image} alt={`Carte d’attention de ${cnnName(arch)} pour ${ATTRIBUTE_LABELS[attr]}`} />
          : <span className="small">{state.error ? 'Indisponible' : 'Calcul…'}</span>}
      </div>
      <figcaption>
        <span className="mono strong">{cnnName(arch)}</span>
        {d && <span className="small"> v{d.version}</span>}
        {d?.is_champion && <span className="tag">champion</span>}
        {d && (
          <span className="attention-pred">
            classe {d.predicted} · {pct(d.confidence, 0)}
            {d.correct != null && (
              <span className={d.correct ? 'ok' : 'fail'}>{d.correct ? ' · juste' : ` · faux (${d.label})`}</span>
            )}
          </span>
        )}
      </figcaption>
    </figure>
  )
}
