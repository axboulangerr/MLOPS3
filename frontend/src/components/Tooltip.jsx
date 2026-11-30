import { useCallback, useState } from 'react'

// Infobulle partagée par les graphiques : même contenu au survol et au focus clavier.
// Le contenu est rendu par React (texte échappé), jamais injecté en HTML brut.
export function useTooltip() {
  const [tip, setTip] = useState(null)

  const bind = useCallback(
    (content) => ({
      onPointerMove: (e) => setTip({ content, x: e.clientX, y: e.clientY }),
      onPointerLeave: () => setTip(null),
      onFocus: (e) => {
        const r = e.currentTarget.getBoundingClientRect()
        setTip({ content, x: r.left + r.width / 2, y: r.top })
      },
      onBlur: () => setTip(null),
    }),
    [],
  )

  const node = tip ? (
    <div className="chart-tip" role="tooltip" style={{ left: tip.x, top: tip.y }}>
      {tip.content}
    </div>
  ) : null

  return { bind, node }
}

// Contenu type : la valeur en premier (forte), puis le libellé, puis les détails.
export function TipBody({ value, label, details = [] }) {
  return (
    <>
      <strong className="tip-value">{value}</strong>
      <span className="tip-label">{label}</span>
      {details.map((d) => (
        <span key={d} className="tip-detail">{d}</span>
      ))}
    </>
  )
}
