import { IconExternal, LeviathanMark } from './icons.jsx'
import LotDrop from './LotDrop.jsx'

// URL injectées à la compilation par docker-compose (build.args) : elles suivent les ports
// réellement publiés (GRAFANA_PORT) et les URL publiques des tunnels. Valeurs par défaut = ports
// du docker-compose, pour `npm run dev` hors Docker.
const TOOLS = [
  { label: 'Airflow', href: import.meta.env.VITE_AIRFLOW_URL || 'http://localhost:8080' },
  { label: 'MLflow', href: import.meta.env.VITE_MLFLOW_URL || 'http://localhost:5001' },
  { label: 'Grafana', href: import.meta.env.VITE_GRAFANA_URL || 'http://localhost:3000' },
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
        {views.filter((v) => !v.bottom).map((v) => <NavItem key={v.id} view={v} current={current} badge={badges[v.id]} />)}
      </nav>

      <div className="sidebar-foot">
      {views.some((v) => v.bottom) && (
        <nav className="sidebar-nav sidebar-docs" aria-label="Documentation">
          {views.filter((v) => v.bottom).map((v) => <NavItem key={v.id} view={v} current={current} badge={badges[v.id]} />)}
        </nav>
      )}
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

function NavItem({ view: { id, label, Icon }, current, badge }) {
  return (
    <a href={`#${id}`} className="nav-item" aria-current={id === current ? 'page' : undefined}>
      <Icon className="nav-icon" />
      <span className="nav-label">{label}</span>
      {badge?.count > 0 && (
        <span className={`nav-badge ${badge.tone || ''}`} aria-label={badge.label}>
          {badge.count}
        </span>
      )}
    </a>
  )
}
