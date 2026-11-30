import { useEffect, useState } from 'react'
import { api } from './services/api.js'
import { pct } from './utils/format.js'
import LotsView from './components/LotsView.jsx'
import ImagesView from './components/ImagesView.jsx'
import ModelsView from './components/ModelsView.jsx'
import DriftView from './components/DriftView.jsx'

const VIEWS = [
  { id: 'lots', label: 'Lots', Component: LotsView },
  { id: 'images', label: 'Images', Component: ImagesView },
  { id: 'models', label: 'Modèles', Component: ModelsView },
  { id: 'drift', label: 'Drift & alertes', Component: DriftView },
]

export default function App() {
  const [view, setView] = useState(() => location.hash.slice(1) || 'lots')
  const [health, setHealth] = useState(null)
  const [focusLot, setFocusLot] = useState(null)

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth({ status: 'down' }))
    const onHash = () => setView(location.hash.slice(1) || 'lots')
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  const go = (id, lot) => {
    if (lot) setFocusLot(lot)
    location.hash = id
  }
  const Current = (VIEWS.find((v) => v.id === view) || VIEWS[0]).Component
  const champ = health?.champion

  return (
    <div className="shell">
      <aside className="rail">
        <div className="brand">Léviathan</div>
        <nav>
          {VIEWS.map((v) => (
            <a key={v.id} href={`#${v.id}`} className={v.id === view ? 'active' : ''}>
              {v.label}
            </a>
          ))}
        </nav>
        <div className="rail-foot">
          <a href="http://localhost:8080" target="_blank" rel="noreferrer">Airflow</a>
          <a href="http://localhost:5001" target="_blank" rel="noreferrer">MLflow</a>
          <a href="http://localhost:3000" target="_blank" rel="noreferrer">Grafana</a>
        </div>
      </aside>
      <main>
        <header className="context">
          <h1>{VIEWS.find((v) => v.id === view)?.label}</h1>
          <span className="champion">
            {health?.status === 'down'
              ? 'API injoignable'
              : champ
                ? `Champion : ${champ.architecture} · F1 ${pct(champ.val_mean_f1)}`
                : 'Pas encore de modèle champion'}
          </span>
        </header>
        <section className="content">
          <Current go={go} focusLot={focusLot} />
        </section>
      </main>
    </div>
  )
}
