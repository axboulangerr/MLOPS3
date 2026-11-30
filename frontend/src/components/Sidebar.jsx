import { IconExternal, LeviathanMark } from './icons.jsx'
import LotDrop from './LotDrop.jsx'

const TOOLS = [
  { label: 'Airflow', href: 'http://localhost:8080' },
  { label: 'MLflow', href: 'http://localhost:5001' },
  { label: 'Grafana', href: 'http://localhost:3000' },
]

// Navigation principale. `badges` : {id_de_vue: {count, tone, label}} — compteurs d'état (lots à
// annoter, alertes ouvertes) ; seul usage de la couleur vive dans la sidebar, avec la page courante.
export default function Sidebar({ views, current, badges = {} }) {
  return (
    <aside className="sidebar">
      <a className="sidebar-brand" href="#lots" aria-label="Léviathan, accueil">
        <LeviathanMark />
        <span>Léviathan</span>
      </a>

      <nav className="sidebar-nav" aria-label="Navigation principale">
        {views.map(({ id, label, Icon }) => {
          const badge = badges[id]
          const active = id === current
          return (
            <a key={id} href={`#${id}`} className="nav-item" aria-current={active ? 'page' : undefined}>
              <Icon className="nav-icon" />
              <span className="nav-label">{label}</span>
              {badge?.count > 0 && (
                <span className={`nav-badge ${badge.tone || ''}`} aria-label={badge.label}>
                  {badge.count}
                </span>
              )}
            </a>
          )
        })}
      </nav>

      <div className="sidebar-foot">
      <nav className="sidebar-tools" aria-label="Outils de la plateforme">
        {TOOLS.map((t) => (
          <a key={t.label} href={t.href} target="_blank" rel="noreferrer" className="tool-item">
            <span className="nav-label">{t.label}</span>
            <IconExternal className="tool-icon" />
            <span className="sr-only"> (nouvel onglet)</span>
          </a>
        ))}
      </nav>
      <LotDrop />
      </div>
    </aside>
  )
}
