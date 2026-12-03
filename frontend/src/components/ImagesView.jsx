import { useEffect, useState } from 'react'
import { api } from '../services/api.js'
import { ATTRIBUTE_LABELS, num, pct } from '../utils/format.js'
import { Status, useLoad } from './useLoad.jsx'
import AttentionMaps from './AttentionMaps.jsx'

const PAGE = 48
const ATTRS = Object.keys(ATTRIBUTE_LABELS)

// Parcours des images stockées dans SQLite, annotées ou non, avec les prédictions du champion.
export default function ImagesView({ focusLot }) {
  const lots = useLoad(api.lots)
  const [filters, setFilters] = useState({ lot: focusLot || '', labeled: '', split: '', novel: '' })
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState(null)
  const page = useLoad(() => api.images({ ...filters, limit: PAGE, offset }), [JSON.stringify(filters), offset])

  const setFilter = (k, v) => {
    setFilters((f) => ({ ...f, [k]: v }))
    setOffset(0)
  }
  const total = page.data?.total ?? 0
  const stats = page.data?.stats

  return (
    <>
      <div className="toolbar wrap">
        <Select label="Lot" value={filters.lot} onChange={(v) => setFilter('lot', v)}
          options={[['', 'Tous'], ...(lots.data || []).map((l) => [l.name, l.name])]} />
        <Select label="Annotation" value={filters.labeled} onChange={(v) => setFilter('labeled', v)}
          options={[['', 'Toutes'], ['true', 'Annotées'], ['false', 'Non annotées']]} />
        <Select label="Split" value={filters.split} onChange={(v) => setFilter('split', v)}
          options={[['', 'Tous'], ['train', 'Entraînement'], ['val', 'Validation']]} />
        <Select label="Nouveauté" value={filters.novel} onChange={(v) => setFilter('novel', v)}
          options={[['', 'Toutes'], ['true', 'Nouvelles vs An'], ['false', 'Connues']]} />
        {stats && (
          <span className="small push">
            {stats.n} images en base · {stats.n_labeled || 0} annotées · {stats.n_stored} fichiers stockés
          </span>
        )}
      </div>

      <Status loading={page.loading && !page.data} error={page.error} empty={total === 0 && 'Aucune image pour ces filtres.'}>
        <div className="gallery-layout">
          <div>
            <div className="gallery">
              {page.data?.items.map((img) => (
                <button key={img.id} className={`thumb ${selected === img.id ? 'on' : ''}`} onClick={() => setSelected(img.id)}>
                  <img src={api.imageUrl(img.id)} alt={img.filename} loading="lazy" />
                  <span className="thumb-meta">
                    <span className="mono">{img.lot}/{img.filename.replace(/\.\w+$/, '')}</span>
                    <span className={`pill ${img.labeled ? 'ok' : ''}`}>{img.labeled ? 'annotée' : 'non annotée'}</span>
                    {img.is_novel ? <span className="pill fail">nouvelle</span> : null}
                  </span>
                </button>
              ))}
            </div>
            <div className="pager">
              <button className="ghost" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Précédent</button>
              <span className="small">{offset + 1}–{Math.min(offset + PAGE, total)} sur {total}</span>
              <button className="ghost" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>Suivant</button>
            </div>
          </div>
          {selected && <ImageDetail id={selected} onClose={() => setSelected(null)} />}
        </div>
      </Status>
    </>
  )
}

function Select({ label, value, onChange, options }) {
  return (
    <label className="field">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
      </select>
    </label>
  )
}

const RECIPE_LABELS = {
  fish_frame_inv: 'cadre retiré, grain blanchi, centrée',
  fish_crop_inv: 'poisson détouré, centré sans redimensionnement',
  fish_gray_crop_v1: 'poisson détouré et recadré',
}

// Image d'origine et image normalisée côte à côte : ce que reçoivent réellement les CNN.
function ImagePair({ image }) {
  const [inverted, setInverted] = useState(false)
  const pre = image.preprocess || {}
  return (
    <section className="img-pair-block">
      <div className="img-pair">
        <figure>
          <img className="detail-img" src={api.imageUrl(image.id)} alt={`${image.filename}, image d’origine`} />
          <figcaption className="small">Origine · {image.width}×{image.height}</figcaption>
        </figure>
        <figure>
          <img className={`detail-img${inverted ? ' on-dark' : ''}`} src={api.preprocessedUrl(image.id, inverted)}
            alt={`${image.filename}, image normalisée`} />
          <figcaption className="small">
            Normalisée{pre.height ? ` · ${pre.height}×${pre.width}` : ''}
            {inverted ? ' · inversée' : ''}
          </figcaption>
        </figure>
      </div>
      <label className="img-pair-toggle small">
        <input type="checkbox" checked={inverted} onChange={(e) => setInverted(e.target.checked)} />
        Telle que le CNN la reçoit (pixels inversés)
      </label>
      {pre.recipe && (
        <p className="small">
          Prétraitement <span className="mono">{pre.recipe}</span>
          {RECIPE_LABELS[pre.recipe] ? ` — ${RECIPE_LABELS[pre.recipe]}` : ''}
        </p>
      )}
    </section>
  )
}

function ImageDetail({ id, onClose }) {
  const { data, error, loading } = useLoad(() => api.imageDetail(id), [id])
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <aside className="card detail">
      <div className="detail-head">
        <h2 className="mono">{data ? `${data.lot}/${data.filename}` : '…'}</h2>
        <button className="ghost" onClick={onClose} aria-label="Fermer">Fermer</button>
      </div>
      <Status loading={loading} error={error}>
        {data && (
          <>
            <ImagePair image={data} />
            <dl className="facts">
              <dt>Split</dt><dd>{data.split === 'val' ? 'validation' : 'entraînement'}</dd>
              <dt>Taille</dt><dd>{data.width}×{data.height} · {data.stored_bytes ? `${(data.stored_bytes / 1024).toFixed(1)} Ko en base` : 'fichier non stocké'}</dd>
              <dt>Similarité An</dt>
              <dd>
                {data.max_similarity == null ? '—' : num(data.max_similarity, 3)}
                {data.is_novel ? <span className="pill fail">nouvelle</span> : null}
                {data.nearest && <span className="small"> · plus proche : {data.nearest.lot}/{data.nearest.filename}</span>}
              </dd>
              {data.annotation_status && (
                <><dt>Demande prof</dt><dd>{data.annotation_status} ({data.annotation_reason})</dd></>
              )}
            </dl>
            <table className="compare">
              <thead>
                <tr><th>Attribut</th><th className="n">Annotation</th><th className="n">Prédiction</th><th className="n">Confiance</th></tr>
              </thead>
              <tbody>
                {ATTRS.map((a) => {
                  const lab = data.labels?.[a]
                  const pred = data.predictions?.[a]
                  const wrong = lab != null && pred && pred.value !== lab
                  return (
                    <tr key={a}>
                      <td>{ATTRIBUTE_LABELS[a]}</td>
                      <td className="n strong">{lab ?? '—'}</td>
                      <td className={`n ${wrong ? 'fail' : ''}`}>{pred ? pred.value : '—'}</td>
                      <td className="n">{pred ? pct(pred.confidence, 0) : '—'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            <AttentionMaps imageId={data.id} />
          </>
        )}
      </Status>
    </aside>
  )
}
