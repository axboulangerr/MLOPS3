import { ATTRIBUTE_SHORT, cnnName } from '../../utils/format.js'
import { TipBody } from '../Tooltip.jsx'

// Schéma des couches d'un CNN, dans l'esprit des schémas classiques : chaque bloc est une boîte en
// perspective dont la hauteur suit la résolution (H) et l'épaisseur le nombre de canaux (C).
// Les formes viennent de l'API (passage réel d'une image vide dans le modèle).

const KIND = {
  input: { front: '#eef6fc', top: '#f7fbfe', side: '#d5e7f4', stroke: '#9cc3e0', name: 'Entrée' },
  conv: { front: '#1b78b8', top: '#5aa3d6', side: '#155f94', stroke: '#155f94', name: 'Convolution' },
  block: { front: '#16659c', top: '#3f8bc4', side: '#104d77', stroke: '#104d77', name: 'Bloc' },
  pool: { front: '#8fc3e6', top: '#b9dbf1', side: '#6fadd8', stroke: '#6fadd8', name: 'Pooling' },
  flat: { front: '#dcedf8', top: '#eef6fc', side: '#b9d6ea', stroke: '#8fb9d8', name: 'Vecteur' },
}
const KIND_HELP = {
  input: 'Image donnée au réseau',
  conv: 'Filtres appris qui détectent des motifs',
  block: 'Groupe de convolutions avec un chemin spécifique',
  pool: 'Réduit la résolution en gardant le signal fort',
  flat: 'Résumé de l’image en un vecteur',
}

const SCALE = 0.62 // hauteur de boîte : 160 px de résolution → ~100 px
// Branches (cnn5) : première rangée sous le tronc, puis une rangée tous les BRANCH_STEP px.
const BRANCH_TOP = 350
const BRANCH_STEP = 150
const boxH = (h) => Math.max(14, 18 + 82 * Math.sqrt(h / 160)) * SCALE * 1.6
const boxW = (c) => 8 + 3.6 * Math.log2(Math.max(2, c))
const DEPTH = 0.32 // profondeur oblique, relative à la hauteur
const LABEL_W = 80
const GAP = 8

function Box({ x, cy, w, h, kind, onBind, label, shape, delay = 0 }) {
  const c = KIND[kind] || KIND.conv
  const d = Math.min(30, h * DEPTH)
  const top = cy - h / 2
  return (
    <g tabIndex={0} className="arch-box" style={{ animationDelay: `${delay}ms` }} {...onBind(
      <TipBody value={label} label={shape} details={[KIND_HELP[kind] || '']} />,
    )}>
      <path d={`M${x},${top} l${d},${-d} h${w} l${-d},${d} Z`} fill={c.top} stroke={c.stroke} strokeWidth="0.75" />
      <path d={`M${x + w},${top} l${d},${-d} v${h} l${-d},${d} Z`} fill={c.side} stroke={c.stroke} strokeWidth="0.75" />
      <rect x={x} y={top} width={w} height={h} fill={c.front} stroke={c.stroke} strokeWidth="0.75" />
      {kind !== 'input' && kind !== 'flat' && w > 14 && Array.from({ length: Math.min(5, Math.floor(w / 6)) }, (_, i) => (
        <line key={i} x1={x + ((i + 1) * w) / (Math.min(5, Math.floor(w / 6)) + 1)} x2={x + ((i + 1) * w) / (Math.min(5, Math.floor(w / 6)) + 1)}
          y1={top + 2} y2={top + h - 2} stroke="rgba(255,255,255,0.35)" strokeWidth="1" />
      ))}
    </g>
  )
}

// Dispose une suite de couches à partir de x ; renvoie les boîtes et le x final.
function layout(layers, x0, cy, scale = 1, labelW = LABEL_W * scale) {
  const boxes = []
  let x = x0
  for (const l of layers) {
    const [c, h] = l.shape
    const w = boxW(c) * scale
    const hh = boxH(h) * scale
    const d = Math.min(30, hh * DEPTH)
    const slot = Math.max(w + d, labelW)
    boxes.push({ ...l, x: x + (slot - (w + d)) / 2, w, h: hh, d, slot, x0: x })
    x += slot + GAP
  }
  return { boxes, x }
}

// Libellé sur deux lignes au plus, coupé à l'espace le plus proche du milieu.
function wrap(label) {
  if (label.length <= 12 || !label.includes(' ')) return [label]
  const mid = label.length / 2
  let cut = -1
  for (let i = 0; i < label.length; i++) if (label[i] === ' ' && (cut < 0 || Math.abs(i - mid) < Math.abs(cut - mid))) cut = i
  return [label.slice(0, cut), label.slice(cut + 1)]
}

const shapeText = (s) => (s[1] === 1 && s[2] === 1 ? `vecteur de ${s[0]}` : `${s[0]} × ${s[1]} × ${s[2]}`)

export default function ArchitectureDiagram({ arch, bind }) {
  const MAIN_CY = 120
  const input = { kind: 'input', label: 'Entrée', shape: arch.input }
  const main = layout([input, ...arch.layers], 8, MAIN_CY)

  // Couches denses (cnn5) puis sorties.
  let x = main.x + 6
  const denseCols = arch.dense.map((units) => {
    const col = { x: x + 10, units }
    x += 74
    return col
  })
  const branchHeads = arch.branches.map((b) => b.name === 'Œil' ? 'eye_type' : 'has_teeth')
  const mainHeads = arch.heads.filter((h) => !branchHeads.includes(h.attribute))
  const outX = x + 24
  const outY = (i, n) => MAIN_CY - ((n - 1) * 22) / 2 + i * 22

  // Branches (cnn5) : rangées sous le tronc principal, à échelle réduite.
  const branchRows = arch.branches.map((b, i) => {
    const cy = BRANCH_TOP + i * BRANCH_STEP
    const row = layout([{ kind: 'input', label: 'Entrée', shape: arch.input }, ...b.layers], 8, cy, 0.7, 76)
    return { ...b, cy, row }
  })
  const width = Math.max(outX + 175, ...branchRows.map((r) => r.row.x + 160))
  const height = branchRows.length ? BRANCH_TOP + (branchRows.length - 1) * BRANCH_STEP + 70 : 250

  const last = main.boxes[main.boxes.length - 1]
  const lastRight = last.x + last.w + last.d

  return (
    <div className="arch-scroll">
      <svg viewBox={`0 0 ${width} ${height}`} width={width} height={height} role="img" className="arch"
        aria-label={`Architecture de ${cnnName(arch.arch)} : ${[input, ...arch.layers].map((l) => `${l.label} ${shapeText(l.shape)}`).join(', ')}`}>
        {/* connecteurs entre blocs */}
        {main.boxes.slice(1).map((b, i) => {
          const p = main.boxes[i]
          return (
            <g key={`c${i}`} className="arch-link">
              <line x1={p.x + p.w + p.d * 0.5} y1={MAIN_CY - p.h / 2 - p.d * 0.5} x2={b.x} y2={MAIN_CY - b.h / 2} />
              <line x1={p.x + p.w} y1={MAIN_CY + p.h / 2} x2={b.x} y2={MAIN_CY + b.h / 2} />
            </g>
          )
        })}
        {main.boxes.map((b, i) => (
          <g key={i}>
            <Box x={b.x} cy={MAIN_CY} w={b.w} h={b.h} kind={b.kind} onBind={bind} label={b.label} shape={shapeText(b.shape)}
              delay={80 + i * 55} />
            <text x={b.x0 + b.slot / 2} y={204} className="arch-label" textAnchor="middle">
              {wrap(b.label).map((line, k) => <tspan key={k} x={b.x0 + b.slot / 2} dy={k ? 13 : 0}>{line}</tspan>)}
            </text>
            <text x={b.x0 + b.slot / 2} y={204 + 13 * wrap(b.label).length + 2} className="arch-shape" textAnchor="middle">{shapeText(b.shape)}</text>
          </g>
        ))}

        {/* couches denses */}
        {denseCols.map((col, ci) => {
          const n = Math.min(9, col.units)
          const prevX = ci === 0 ? lastRight : denseCols[ci - 1].x
          return (
            <g key={`d${ci}`} {...bind(<TipBody value={`Dense ${col.units}`} label="Couche entièrement connectée" />)} tabIndex={0} className="arch-box">
              {Array.from({ length: n }, (_, k) => {
                const cy = MAIN_CY - ((n - 1) * 11) / 2 + k * 11
                return (
                  <g key={k}>
                    <line x1={prevX} y1={MAIN_CY} x2={col.x} y2={cy} className="arch-wire" />
                    <circle cx={col.x} cy={cy} r={4} className="arch-node" />
                  </g>
                )
              })}
              <text x={col.x} y={204} className="arch-label" textAnchor="middle">Dense</text>
              <text x={col.x} y={219} className="arch-shape" textAnchor="middle">{col.units}</text>
            </g>
          )
        })}

        {/* sorties du tronc principal */}
        {mainHeads.map((h, i) => {
          const fromX = denseCols.length ? denseCols[denseCols.length - 1].x : lastRight
          const y = outY(i, mainHeads.length)
          return (
            <g key={h.attribute} tabIndex={0} className="arch-box"
              {...bind(<TipBody value={`${h.classes} classes`} label={ATTRIBUTE_SHORT[h.attribute]} details={['Sortie : une probabilité par classe']} />)}>
              <line x1={fromX} y1={MAIN_CY} x2={outX} y2={y} className="arch-wire" />
              <circle cx={outX} cy={y} r={5} className="arch-out" />
              <text x={outX + 10} y={y} className="arch-out-label" dominantBaseline="middle">
                {ATTRIBUTE_SHORT[h.attribute]} <tspan className="arch-shape">· {h.classes}</tspan>
              </text>
            </g>
          )
        })}

        {/* branches dédiées (cnn5) */}
        {branchRows.map((r) => {
          const head = arch.heads.find((h) => h.attribute === (r.name === 'Œil' ? 'eye_type' : 'has_teeth'))
          const lb = r.row.boxes[r.row.boxes.length - 1]
          const endX = lb.x + lb.w + lb.d + 30
          return (
            <g key={r.name}>
              <text x={8} y={r.cy - 70} className="arch-branch">Branche {r.name.toLowerCase()}</text>
              {r.row.boxes.slice(1).map((b, i) => {
                const p = r.row.boxes[i]
                return <line key={i} x1={p.x + p.w} y1={r.cy} x2={b.x} y2={r.cy} className="arch-link-solid" />
              })}
              {r.row.boxes.map((b, i) => (
                <g key={i}>
                  <Box x={b.x} cy={r.cy} w={b.w} h={b.h} kind={b.kind} onBind={bind} label={b.label} shape={shapeText(b.shape)}
                    delay={300 + i * 55} />
                  <text x={b.x0 + b.slot / 2} y={r.cy + 50} className="arch-shape" textAnchor="middle">{b.label}</text>
                </g>
              ))}
              <line x1={lb.x + lb.w + lb.d} y1={r.cy} x2={endX} y2={r.cy} className="arch-wire" />
              <circle cx={endX} cy={r.cy} r={5} className="arch-out" />
              <text x={endX + 10} y={r.cy} className="arch-out-label" dominantBaseline="middle">
                {r.name} <tspan className="arch-shape">· {head?.classes ?? r.outputs}</tspan>
              </text>
            </g>
          )
        })}
      </svg>
    </div>
  )
}
