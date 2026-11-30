import { useCallback, useEffect, useState } from 'react'
import { api } from './services/api.js'
import { cnnName, pct } from './utils/format.js'
import Sidebar from './components/Sidebar.jsx'
import { IconDrift, IconImages, IconLots, IconModels } from './components/icons.jsx'
import LotsView from './components/LotsView.jsx'
import ImagesView from './components/ImagesView.jsx'
import ModelsView from './components/ModelsView.jsx'
import DriftView from './components/DriftView.jsx'

const VIEWS = [
  { id: 'lots', label: 'Lots', Icon: IconLots, Component: LotsView },
  { id: 'images', label: 'Images', Icon: IconImages, Component: ImagesView },
  { id: 'models', label: 'Modèles', Icon: IconModels, Component: ModelsView },
  { id: 'drift', label: 'Drift & alertes', Icon: IconDrift, Component: DriftView },
]

export default function App() {
  const [view, setView] = useState(() => location.hash.slice(1).split('/')[0] || 'lots')
  const [health, setHealth] = useState(null)
  const [focusLot, setFocusLot] = useState(null)
  const [badges, setBadges] = useState({})

  // Compteurs d'état de la sidebar : lots à annoter, alertes ouvertes.
  const refreshBadges = useCallback(() => {
    api.health().then(setHealth).catch(() => setHealth({ status: 'down' }))
    Promise.allSettled([api.annotationPlan(), api.alerts()]).then(([plan, alerts]) => {
      const toAnnotate = plan.status === 'fulfilled'
        ? Object.values(plan.value.lots).filter((l) => l.decision === 'to_annotate').length
        : 0
      const open = alerts.status === 'fulfilled' ? alerts.value.filter((a) => !a.acknowledged).length : 0
      setBadges({
        lots: { count: toAnnotate, label: `${toAnnotate} lot(s) à annoter` },
        drift: { count: open, tone: 'alert', label: `${open} alerte(s) ouverte(s)` },
      })
    })
  }, [])

  useEffect(() => {
    refreshBadges()
    const t = setInterval(refreshBadges, 30000)
    const onHash = () => setView(location.hash.slice(1).split('/')[0] || 'lots')
    window.addEventListener('hashchange', onHash)
    return () => {
      clearInterval(t)
      window.removeEventListener('hashchange', onHash)
    }
  }, [refreshBadges])

  const go = (id, lot) => {
    if (lot) setFocusLot(lot)
    location.hash = id
  }
  const current = VIEWS.find((v) => v.id === view) || VIEWS[0]
  const Current = current.Component
  const champ = health?.champion

  return (
    <div className="shell">
      <Sidebar views={VIEWS} current={current.id} badges={badges} />
      <main>
        <header className="context">
          <h1>{current.label}</h1>
          <span className="champion">
            {health?.status === 'down'
              ? 'API injoignable'
              : champ
                ? `Champion : ${cnnName(champ.architecture)}${champ.version ? ` v${champ.version}` : ''} · F1 ${pct(champ.val_mean_f1)}`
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
