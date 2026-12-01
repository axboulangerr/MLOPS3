import { useMemo, useState } from 'react'
import { api } from '../services/api.js'
import { ATTRIBUTE_LABELS, ATTRIBUTE_SHORT, chanceF1, cnnName, heat, params, pct } from '../utils/format.js'
import { TipBody, useTooltip } from './Tooltip.jsx'
import { Status, useLoad } from './useLoad.jsx'
import { useNarrow } from '../utils/useNarrow.js'

// Page Performances : les CNN côte à côte (dernière version de chacun, et toutes les versions
// pour la progression). Couleur fixe par CNN, dans l'ordre des candidats ; la couleur n'est jamais
// le seul repère : chaque série porte aussi son nom (légende + étiquettes).
// Palette catégorielle validée (skill dataviz, validate_palette.js) : écarts daltoniens et normaux OK ;
// contraste < 3:1 sur blanc pour 4 teintes, d'où les étiquettes textuelles systématiques.
const SERIES = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647']
const ATTRS = Object.keys(ATTRIBUTE_SHORT)
const GRID = '#e3edf5'
const AXIS = '#5d7488'

export default function CompareView() {
  const narrow = useNarrow()
  const models = useLoad(api.models)
  const archs = useLoad(api.architectures)
  const real = useLoad(api.realPerformance)
  const ci = useLoad(api.uncertainty)
  const { bind, node: tip } = useTooltip()

  const data = useMemo(() => {
    if (!models.data || !archs.data) return null
    const color = Object.fromEntries(archs.data.map((a, i) => [a.arch, SERIES[i % SERIES.length]]))
    const byArch = {}
    for (const m of models.data) (byArch[m.architecture] ||= []).push(m)
    const series = archs.data
      .filter((a) => byArch[a.arch]?.length)
      .map((a) => {
        const versions = byArch[a.arch].slice().sort((x, y) => x.version - y.version)
        return { arch: a.arch, name: cnnName(a.arch), color: color[a.arch], params: a.params, versions,
                 latest: versions[versions.length - 1], champion: versions.some((v) => v.is_champion) }
      })
    return { series }
  }, [models.data, archs.data])

  return (
    <Status loading={!data && (models.loading || archs.loading)} error={models.error || archs.error}
      empty={data && !data.series.length && 'Aucun modèle entraîné.'}>
      {data && (
        <>
          <Legend series={data.series} />
          <div className="compare-grid">
            <section className="card chart-card">
              <h2>F1 macro de la dernière version</h2>
              <RankBars series={data.series} bind={bind}
                ci={Object.fromEntries((ci.data || []).map((c) => [c.architecture, c]))} />
              <p className="small chart-note">{narrow
                ? 'Trait noir : intervalle de confiance à 95 %.'
                : `Trait noir : intervalle de confiance à 95 % (rééchantillonnage des images de validation).
                   Le champion ne change que si un candidat le bat dans au moins 95 % des rééchantillonnages.`}</p>
            </section>
            <section className="card chart-card">
              <h2>Score et temps d’entraînement</h2>
              <CostScatter series={data.series} bind={bind} />
            </section>
            <section className="card chart-card wide">
              <h2>Performance réelle sur les lots jamais vus</h2>
              <RealPerformance rows={real.data || []} series={data.series} bind={bind} />
            </section>
            <section className="card chart-card wide">
              <h2>Progression avec les images annotées</h2>
              <ProgressLines series={data.series} bind={bind} />
            </section>
            <section className="card chart-card wide">
              <h2>F1 par attribut (dernière version)</h2>
              <AttributeTable series={data.series} bind={bind} />
            </section>
          </div>
          {tip}
        </>
      )}
    </Status>
  )
}

function Legend({ series }) {
  return (
    <ul className="chart-legend" aria-label="Légende des CNN">
      {series.map((s) => (
        <li key={s.arch}><span className="swatch" style={{ background: s.color }} aria-hidden="true" />
          <span className="mono">{s.name}</span>{s.champion && <span className="tag">champion</span>}</li>
      ))}
    </ul>
  )
}

const tipFor = (s, v) => (
  <TipBody value={pct(v.val_mean_f1)} label={`${s.name} v${v.version}`} details={[
    `${v.n_train ?? '—'} + ${v.n_val ?? '—'} images annotées`,
    v.train_seconds ? `Entraînement : ${Math.round(v.train_seconds / 60)} min` : null,
    v.config,
  ].filter(Boolean)} />
)

// Barres horizontales triées : une barre par CNN, valeur au bout, échelle 0–100 %.
function RankBars({ series, bind, ci = {} }) {
  const narrow = useNarrow()
  const rows = series.slice().sort((a, b) => b.latest.val_mean_f1 - a.latest.val_mean_f1)
  // Sur téléphone : viewBox plus étroit, donc moins de réduction à l'affichage et texte lisible.
  const W = narrow ? 330 : 520, L = narrow ? 100 : 132, R = narrow ? 44 : 56
  const ROW = narrow ? 34 : 40, BAR = narrow ? 18 : 20, top = 8
  const H = top + rows.length * ROW + 24
  const x = (v) => L + v * (W - L - R)
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img"
      aria-label={`F1 macro : ${rows.map((s) => `${s.name} ${pct(s.latest.val_mean_f1)}`).join(', ')}`}>
      {(narrow ? [0, 0.5, 1] : [0, 0.25, 0.5, 0.75, 1]).map((t) => (
        <g key={t}>
          <line x1={x(t)} x2={x(t)} y1={top} y2={H - 22} stroke={GRID} />
          <text x={x(t)} y={H - 6} className="axis-text" textAnchor="middle">{t * 100} %</text>
        </g>
      ))}
      {rows.map((s, i) => {
        const y = top + i * ROW + (ROW - BAR) / 2
        const w = Math.max(2, x(s.latest.val_mean_f1) - L)
        return (
          <g key={s.arch} className="chart-hit" tabIndex={0} {...bind(ci[s.arch]?.version === s.latest.version
            ? <TipBody value={pct(s.latest.val_mean_f1)} label={`${s.name} v${s.latest.version}`} details={[
              `Intervalle à 95 % : ${pct(ci[s.arch].ci_low)} – ${pct(ci[s.arch].ci_high)}`,
              `${ci[s.arch].n_images} images de validation`]} />
            : tipFor(s, s.latest))}>
            <rect x={0} y={top + i * ROW} width={W} height={ROW} fill="transparent" />
            <text x={L - 10} y={y + BAR / 2} className="chart-label" textAnchor="end" dominantBaseline="middle">
              {s.name} <tspan className="chart-sub">v{s.latest.version}</tspan>
            </text>
            <path d={`M${L},${y} h${w - 4} a4,4 0 0 1 4,4 v${BAR - 8} a4,4 0 0 1 -4,4 h${-(w - 4)} Z`} fill={s.color} />
            {ci[s.arch]?.version === s.latest.version && (
              <g stroke="#12324d" strokeWidth="1.5" strokeLinecap="round">
                <line x1={x(ci[s.arch].ci_low)} x2={x(ci[s.arch].ci_high)} y1={y + BAR / 2} y2={y + BAR / 2} />
                <line x1={x(ci[s.arch].ci_low)} x2={x(ci[s.arch].ci_low)} y1={y + 5} y2={y + BAR - 5} />
                <line x1={x(ci[s.arch].ci_high)} x2={x(ci[s.arch].ci_high)} y1={y + 5} y2={y + BAR - 5} />
              </g>
            )}
            <text x={Math.max(L + w, ci[s.arch] ? x(ci[s.arch].ci_high) : 0) + 6} y={y + BAR / 2} className="chart-value"
              dominantBaseline="middle">{pct(s.latest.val_mean_f1)}</text>
          </g>
        )
      })}
    </svg>
  )
}

// Nuage : temps d'entraînement (x) contre F1 macro (y), un point nommé par CNN.
function CostScatter({ series, bind }) {
  const narrow = useNarrow()
  const pts = series.filter((s) => s.latest.train_seconds)
  const W = narrow ? 340 : 520, H = narrow ? 230 : 260
  const L = narrow ? 40 : 48, R = narrow ? 14 : 24, T = 14, B = narrow ? 32 : 36
  const maxX = Math.max(1, ...pts.map((s) => s.latest.train_seconds / 60))
  const xMax = Math.ceil(maxX / 5) * 5 || 5
  const yMin = Math.min(0.5, Math.floor(Math.min(...pts.map((s) => s.latest.val_mean_f1)) * 10) / 10)
  const x = (m) => L + (m / xMax) * (W - L - R)
  const y = (v) => T + (1 - (v - yMin) / (1 - yMin)) * (H - T - B)
  const nx = narrow ? 3 : 5   // moins de graduations sur téléphone : les étiquettes se chevauchaient
  const xt = Array.from({ length: nx }, (_, i) => Math.round((xMax / (nx - 1)) * i))
  const yt = [yMin, (yMin + 1) / 2, 1]
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img"
      aria-label={`Temps d'entraînement et F1 : ${pts.map((s) => `${s.name} ${Math.round(s.latest.train_seconds / 60)} min ${pct(s.latest.val_mean_f1)}`).join(', ')}`}>
      {yt.map((t) => (
        <g key={t}>
          <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke={GRID} />
          <text x={L - 8} y={y(t)} className="axis-text" textAnchor="end" dominantBaseline="middle">{Math.round(t * 100)} %</text>
        </g>
      ))}
      {xt.map((t) => <text key={t} x={x(t)} y={H - 16} className="axis-text" textAnchor="middle">{t} min</text>)}
      <line x1={L} x2={W - R} y1={H - B} y2={H - B} stroke={AXIS} strokeOpacity="0.4" />
      {placeLabels(pts.map((s) => ({ s, cx: x(s.latest.train_seconds / 60), cy: y(s.latest.val_mean_f1) })), W, H).map(({ s, cx, cy, lx, ly, anchor }) => {
        return (
          <g key={s.arch} className="chart-hit" tabIndex={0}
            {...bind(<TipBody value={pct(s.latest.val_mean_f1)} label={`${s.name} v${s.latest.version}`} details={[
              `Entraînement : ${Math.round(s.latest.train_seconds / 60)} min`, `${params(s.params)} paramètres`]} />)}>
            <circle cx={cx} cy={cy} r={12} fill="transparent" />
            <circle cx={cx} cy={cy} r={5} fill={s.color} stroke="#fff" strokeWidth="2" />
            <text x={lx} y={ly} className="chart-label" textAnchor={anchor} dominantBaseline="middle">{s.name}</text>
          </g>
        )
      })}
    </svg>
  )
}

// Place le nom de chaque point sans chevauchement : à droite, sinon à gauche, au-dessus, en dessous.
function placeLabels(points, W, H) {
  const placed = []
  const boxOf = (lx, ly, anchor, w) => {
    const x0 = anchor === 'start' ? lx : anchor === 'end' ? lx - w : lx - w / 2
    return { x0, x1: x0 + w, y0: ly - 7, y1: ly + 7 }
  }
  const hits = (b) => placed.some((p) => b.x0 < p.box.x1 && b.x1 > p.box.x0 && b.y0 < p.box.y1 && b.y1 > p.box.y0)
    || points.some((p) => p.cx > b.x0 - 5 && p.cx < b.x1 + 5 && p.cy > b.y0 - 5 && p.cy < b.y1 + 5)
  for (const p of points.slice().sort((a, b) => a.cy - b.cy)) {
    const w = p.s.name.length * 7.4 + 4
    const options = [
      { lx: p.cx + 10, ly: p.cy, anchor: 'start' }, { lx: p.cx - 10, ly: p.cy, anchor: 'end' },
      { lx: p.cx, ly: p.cy - 15, anchor: 'middle' }, { lx: p.cx, ly: p.cy + 16, anchor: 'middle' },
      { lx: p.cx + 8, ly: p.cy + 16, anchor: 'start' }, { lx: p.cx + 8, ly: p.cy - 15, anchor: 'start' },
      { lx: p.cx - 8, ly: p.cy + 16, anchor: 'end' }, { lx: p.cx - 8, ly: p.cy - 15, anchor: 'end' },
    ].filter((o) => { const b = boxOf(o.lx, o.ly, o.anchor, w); return b.x0 >= 0 && b.x1 <= W && b.y0 >= 0 && b.y1 <= H })
    const pick = options.find((o) => !hits(boxOf(o.lx, o.ly, o.anchor, w))) || options[0] || { lx: p.cx + 10, ly: p.cy, anchor: 'start' }
    placed.push({ ...p, ...pick, box: boxOf(pick.lx, pick.ly, pick.anchor, w) })
  }
  return placed
}

// Courbes : F1 macro de chaque version selon le nombre d'images annotées d'entraînement.
// Deux versions au même nombre d'images = changement de recette (segment vertical).
// Toutes partent de (0 image, niveau du hasard) : sans données, un CNN répond au hasard. Ce premier
// segment est en pointillés (point théorique, non mesuré).
const CHANCE = ATTRS.reduce((sum, a) => sum + chanceF1(a), 0) / ATTRS.length
function ProgressLines({ series, bind }) {
  const narrow = useNarrow()
  const all = series.flatMap((s) => s.versions.filter((v) => v.n_train != null))
  if (!all.length) return <p className="notice">Pas encore de versions comparables.</p>
  const W = narrow ? 390 : 1000, H = narrow ? 260 : 300
  const L = narrow ? 36 : 52, R = narrow ? 96 : 150, T = 14, B = narrow ? 36 : 40
  const xs = all.map((v) => v.n_train)
  const x0 = 0, x1 = Math.ceil(Math.max(...xs) / 50) * 50 || 50
  const yMin = Math.floor(Math.min(CHANCE, ...all.map((v) => v.val_mean_f1)) * 10) / 10
  const x = (n) => L + ((n - x0) / Math.max(1, x1 - x0)) * (W - L - R)
  const y = (v) => T + (1 - (v - yMin) / (1 - yMin)) * (H - T - B)
  const xt = []
  const xstep = Math.max(narrow ? 100 : 50, Math.round((x1 - x0) / (narrow ? 3 : 5) / 50) * 50)
  for (let t = x0; t <= x1; t += xstep) xt.push(t)
  // Une graduation sur deux en hauteur sur téléphone : sinon les pourcentages se touchent.
  const ystep = narrow ? 0.2 : 0.1
  const yt = Array.from({ length: Math.floor((1 - yMin) / ystep) + 1 }, (_, i) => +(yMin + i * ystep).toFixed(2))

  // Étiquettes de fin : dans la marge droite, écartées d'au moins 16 px, reliées au dernier point.
  const ends = series.map((s) => {
    const last = s.versions[s.versions.length - 1]
    return { s, last, py: y(last.val_mean_f1), px: x(last.n_train ?? x0) }
  }).sort((a, b) => a.py - b.py)
  const gapMin = narrow ? 19 : 16
  ends.forEach((e, i) => { e.ly = i ? Math.max(e.py, ends[i - 1].ly + gapMin) : e.py })

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img"
      aria-label={`Progression du F1 macro selon les images annotées pour ${series.length} CNN`}>
      {yt.map((t) => (
        <g key={t}>
          <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke={GRID} />
          <text x={L - 8} y={y(t)} className="axis-text" textAnchor="end" dominantBaseline="middle">{Math.round(t * 100)} %</text>
        </g>
      ))}
      {xt.map((t) => <text key={t} x={x(t)} y={H - 18} className="axis-text" textAnchor="middle">{t}</text>)}
      <text x={(L + W - R) / 2} y={H - 2} className="axis-text" textAnchor="middle">images annotées d’entraînement</text>
      {series.map((s) => {
        const vs = s.versions.filter((v) => v.n_train != null)
        return (
          <g key={s.arch}>
            {vs.length > 0 && (
              <line x1={x(0)} y1={y(CHANCE)} x2={x(vs[0].n_train)} y2={y(vs[0].val_mean_f1)} stroke={s.color}
                strokeWidth="2" strokeDasharray="2 5" strokeLinecap="round" opacity="0.8" />
            )}
            <polyline fill="none" stroke={s.color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round"
              points={vs.map((v) => `${x(v.n_train)},${y(v.val_mean_f1)}`).join(' ')} />
            {vs.map((v) => (
              <g key={v.id} className="chart-hit" tabIndex={0} {...bind(tipFor(s, v))}>
                <circle cx={x(v.n_train)} cy={y(v.val_mean_f1)} r={11} fill="transparent" />
                <circle cx={x(v.n_train)} cy={y(v.val_mean_f1)} r={4.5} fill={s.color} stroke="#fff" strokeWidth="2" />
              </g>
            ))}
          </g>
        )
      })}
      <g className="chart-hit" tabIndex={0} {...bind(<TipBody value={pct(CHANCE)} label="Point de départ : 0 image annotée"
        details={['Un CNN non entraîné répond au hasard', '1/4 écailles, 1/6 queue, 1/2 pour les 5 autres attributs']} />)}>
        <circle cx={x(0)} cy={y(CHANCE)} r={11} fill="transparent" />
        <circle cx={x(0)} cy={y(CHANCE)} r={4.5} fill="#fff" stroke={AXIS} strokeWidth="2" />
        <text x={x(0) + 10} y={y(CHANCE) + 16} className="chart-sub">hasard</text>
      </g>
      {ends.map(({ s, last, px, py, ly }) => (
        <g key={s.arch}>
          <line x1={px + 7} y1={py} x2={W - R + 10} y2={ly} stroke={AXIS} strokeOpacity="0.35" />
          <text x={W - R + 14} y={ly} className="chart-label" dominantBaseline="middle">
            {s.name} <tspan className="chart-sub">{pct(last.val_mean_f1, 0)}</tspan>
          </text>
        </g>
      ))}
    </svg>
  )
}

// Haltères groupés par lot annoté après coup : F1 de validation (rond vide) et F1 réel sur ce lot jamais vu
// (rond plein), le segment montre l'écart. Replié, chaque lot n'affiche que le modèle qui était utilisé (★) ;
// déplié, tous les CNN évalués (dernière version de chacun qui n'avait pas vu le lot), triés par F1 réel,
// le modèle utilisé restant mis en avant. Sans modèle utilisé connu, le plus récent des modèles évalués.
// VLAB : largeur réservée à l'étiquette de valeur, pour savoir si elle tient à droite des points.
const RP_WIDE = { W: 1000, L: 250, R: 70, ROW: 30, VLAB: 110 }
const RP_NARROW = { W: 400, L: 112, R: 34, ROW: 26, VLAB: 42 }
// Étiquette de valeur à droite des points, ou à leur gauche s'ils sont trop près du bord.
const valuePos = (RP, left, right) => (right + RP.VLAB > RP.W ? { x: left - 12, textAnchor: 'end' } : { x: right + 12 })

function RealPerformance({ rows, series, bind }) {
  const narrow = useNarrow()
  const RP = narrow ? RP_NARROW : RP_WIDE
  const [open, setOpen] = useState(() => new Set())
  if (!rows.length) {
    return <p className="notice">Aucun lot annoté après coup pour l’instant : la mesure apparaît dès qu’un lot prédit reçoit son labels.csv.</p>
  }
  const color = Object.fromEntries(series.map((s) => [s.arch, s.color]))
  const order = Object.fromEntries(series.map((s, i) => [s.arch, i]))
  const groups = Object.entries(rows.reduce((acc, r) => ((acc[r.lot] ||= []).push(r), acc), {})).map(([lot, rs]) => {
    const used = rs.filter((r) => r.production)
    const featured = (used.length ? used : rs).reduce((a, b) => (b.model_id > a.model_id ? b : a))
    const sorted = rs.slice().sort((a, b) => b.real_f1 - a.real_f1 || order[a.architecture] - order[b.architecture])
    return { lot, n: rs[0].n_images, rows: sorted, featured, known: used.length > 0 }
  }).sort((a, b) => b.lot.localeCompare(a.lot, 'fr', { numeric: true })) // lot le plus récent en premier
  const lo = Math.min(0.4, Math.floor(Math.min(...rows.flatMap((r) => [r.real_f1, r.val_f1])) * 10) / 10)
  const x = (v) => RP.L + ((v - lo) / (1 - lo)) * (RP.W - RP.L - RP.R)
  const step = narrow ? 0.2 : 0.1   // moins de graduations sur téléphone
  const ticks = Array.from({ length: Math.floor((1 - lo) / step) + 1 }, (_, i) => +(lo + i * step).toFixed(2))
  const allOpen = groups.every((g) => open.has(g.lot))
  const toggle = (lot) => setOpen((prev) => {
    const next = new Set(prev)
    if (next.has(lot)) next.delete(lot); else next.add(lot)
    return next
  })

  // Écart et moyennes : sur les modèles utilisés (ce que la production a réellement donné) et sur tous les CNN.
  const usedRows = groups.map((g) => g.featured)
  const meanGap = (rs) => rs.reduce((sum, r) => sum + (r.real_f1 - r.val_f1), 0) / rs.length
  const byArch = Object.values(rows.reduce((acc, r) => {
    const a = (acc[r.architecture] ||= { arch: r.architecture, sum: 0, gap: 0, n: 0 })
    a.sum += r.real_f1; a.gap += r.real_f1 - r.val_f1; a.n += 1
    return acc
  }, {})).map((a) => ({ ...a, mean: a.sum / a.n, gap: a.gap / a.n })).sort((a, b) => b.mean - a.mean)
  const gapUsed = meanGap(usedRows)

  return (
    <div className="realperf">
      <div className="realperf-bar">
        <ul className="chart-legend small" aria-hidden="true">
          <li><span className="dot-key hollow" />validation</li>
          <li><span className="dot-key" />réel{narrow ? ' (lot jamais vu)' : ' (lot jamais vu, comparé à ses annotations)'}</li>
          <li>★ modèle utilisé{!narrow && ' sur ce lot'}</li>
        </ul>
        <button type="button" className="ghost small-btn" onClick={() => setOpen(allOpen ? new Set() : new Set(groups.map((g) => g.lot)))}>
          {allOpen ? 'Tout replier' : 'Tout déplier'}
        </button>
      </div>
      {groups.map((g) => {
        const isOpen = open.has(g.lot)
        const shown = isOpen ? g.rows : [g.featured]
        const others = g.rows.length - 1
        const H = shown.length * RP.ROW + 4
        return (
          <div key={g.lot} className={`realperf-lot${isOpen ? ' open' : ''}`}>
            <button type="button" className="realperf-head" aria-expanded={isOpen} onClick={() => toggle(g.lot)}
              disabled={!others}>
              <span className="realperf-caret" aria-hidden="true">{others ? (isOpen ? '▾' : '▸') : ''}</span>
              <strong>{g.lot}</strong>
              <span className="chart-sub"> · {g.n} images{!narrow && ' annotées jamais vues'}</span>
              {others > 0 && <span className="realperf-more">
                {narrow ? (isOpen ? 'replier' : `+${others} CNN`)
                  : (isOpen ? 'masquer les autres CNN' : `+ ${others} autre${others > 1 ? 's' : ''} CNN`)}
              </span>}
            </button>
            <svg viewBox={`0 0 ${RP.W} ${H}`} className="chart" role="img"
              aria-label={`${g.lot} : ${shown.map((r) => `${r === g.featured && g.known ? 'modèle utilisé ' : ''}${cnnName(r.architecture)} v${r.version} réel ${pct(r.real_f1)} contre validation ${pct(r.val_f1)}`).join(', ')}`}>
              {ticks.map((t) => <line key={t} x1={x(t)} x2={x(t)} y1={0} y2={H} stroke={GRID} />)}
              {shown.map((r, i) => {
                const cy = 2 + i * RP.ROW + RP.ROW / 2
                const c = color[r.architecture] || '#257de0'
                const hero = r === g.featured
                return (
                  <g key={r.model_id} className="chart-hit" tabIndex={0}
                    {...bind(<TipBody value={`${pct(r.real_f1)} réel`} label={`${r.lot} · ${cnnName(r.architecture)} v${r.version}`} details={[
                      `Validation : ${pct(r.val_f1)} · écart ${(100 * (r.real_f1 - r.val_f1)).toFixed(1)} pts`,
                      `${r.n_images} images annotées jamais vues · 7 justes : ${pct(r.real_exact, 0)}`,
                      r.production ? 'Modèle utilisé quand le lot est arrivé'
                        : hero ? 'Modèle utilisé inconnu : version la plus récente évaluée'
                          : 'Candidat : dernière version de ce CNN sans ce lot',
                      r.source === 'predictions' ? 'Prédictions faites par la pipeline' : 'Prédictions recalculées avec les poids du modèle',
                    ]} />)}>
                    <rect x={0} y={cy - RP.ROW / 2} width={RP.W} height={RP.ROW} rx={6}
                      fill={hero && isOpen ? 'var(--accent-soft)' : 'transparent'} />
                    <text x={RP.L - 14} y={cy} className="chart-label" textAnchor="end" dominantBaseline="middle"
                      fontWeight={hero ? 600 : 400}>
                      {r.production ? '★ ' : ''}{cnnName(r.architecture)}
                      {!narrow && <tspan className="chart-sub"> v{r.version}</tspan>}
                    </text>
                    <line x1={x(r.val_f1)} x2={x(r.real_f1)} y1={cy} y2={cy} stroke={c} strokeWidth={hero ? 3 : 2} strokeOpacity="0.5" />
                    <circle cx={x(r.val_f1)} cy={cy} r={hero ? 6 : 5} fill="#fff" stroke={c} strokeWidth="2" />
                    <circle cx={x(r.real_f1)} cy={cy} r={hero ? 7 : 5.5} fill={c} stroke="#fff" strokeWidth="2" />
                    <text {...valuePos(RP, x(Math.min(r.val_f1, r.real_f1)), x(Math.max(r.val_f1, r.real_f1)))} y={cy}
                      className="chart-value" dominantBaseline="middle" fontWeight={hero ? 600 : 400}>
                      {pct(r.real_f1, 0)}
                      {!narrow && <tspan className="chart-sub"> / {pct(r.val_f1, 0)}</tspan>}
                    </text>
                  </g>
                )
              })}
            </svg>
          </div>
        )
      })}
      <svg viewBox={`0 0 ${RP.W} 22`} className="chart" aria-hidden="true">
        {ticks.map((t) => <text key={t} x={x(t)} y={15} className="axis-text" textAnchor="middle">{Math.round(t * 100)} %</text>)}
      </svg>
      <p className="small real-summary">
        {narrow ? 'Écart moyen réel − validation : ' : 'Modèles utilisés : écart moyen réel − validation '}
        <strong>{(100 * gapUsed).toFixed(1)} {narrow ? 'pts' : 'points'}</strong>
        {gapUsed < -0.05 ? ' : la validation surestime nettement la performance.' : gapUsed < 0 ? ' : la validation reste un bon indicateur.' : '.'}
      </p>
      <p className="small real-summary">
        Tous les CNN, F1 réel moyen :{' '}
        {byArch.map((a, i) => (
          <span key={a.arch}>{i > 0 && ' · '}<span className="series-dot" style={{ background: color[a.arch] }} aria-hidden="true" /><strong>{cnnName(a.arch)}</strong>{' '}
            {pct(a.mean, 0)}
            {!narrow && <span className="chart-sub"> ({a.n} lot{a.n > 1 ? 's' : ''}, écart {(100 * a.gap).toFixed(1)} pts)</span>}</span>
        ))}
      </p>
    </div>
  )
}

// Tableau de chaleur CNN × attribut : meilleur score de chaque colonne en gras.
function AttributeTable({ series, bind }) {
  const best = Object.fromEntries(ATTRS.map((a) => [a, Math.max(...series.map((s) => s.latest.metrics[`f1_${a}`] ?? 0))]))
  return (
    <div className="table-wrap flat">
      <table className="compare-table">
        <thead>
          <tr><th>CNN</th>{ATTRS.map((a) => <th key={a} className="n">{ATTRIBUTE_SHORT[a]}</th>)}<th className="n">Moyenne</th></tr>
        </thead>
        <tbody>
          {series.map((s) => (
            <tr key={s.arch}>
              <th><span className="swatch" style={{ background: s.color }} aria-hidden="true" /><span className="mono">{s.name}</span>
                <span className="chart-sub"> v{s.latest.version}</span></th>
              {ATTRS.map((a) => {
                const v = s.latest.metrics[`f1_${a}`]
                return (
                  <td key={a} className={`n heat-cell${v === best[a] ? ' strong' : ''}`} style={{ background: heat(v) }} tabIndex={0}
                    {...bind(<TipBody value={pct(v)} label={`${ATTRIBUTE_LABELS[a]} · ${s.name}`} />)}>
                    {pct(v, 0)}
                  </td>
                )
              })}
              <td className="n strong">{pct(s.latest.val_mean_f1, 1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
