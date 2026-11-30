import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../services/api.js'
import { cnnName, pct } from '../../utils/format.js'

const ACTIVE = ['pending', 'queued', 'running']

// Dernière demande d'entraînement, rafraîchie toutes les 5 s tant qu'elle est active.
// `onFinished` est appelé quand elle se termine (pour recharger la liste des modèles).
export function useTraining(onFinished) {
  const [latest, setLatest] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const wasActive = useRef(false)

  const refresh = useCallback(() => api.trainRequests()
    .then(([r]) => {
      setLatest(r || null)
      const active = !!r && ACTIVE.includes(r.status)
      if (wasActive.current && !active) onFinished?.()
      wasActive.current = active
    })
    .catch(() => {}), [onFinished])

  const active = !!latest && ACTIVE.includes(latest.status)
  useEffect(() => {
    refresh()
    const t = setInterval(refresh, active ? 5000 : 30000)
    return () => clearInterval(t)
  }, [refresh, active])

  const start = async (archs) => {
    setBusy(true)
    setError(null)
    try {
      setLatest({ ...(await api.trainModels(archs)), trained: [], requested: archs || [] })
      wasActive.current = true
      refresh()
    } catch (e) {
      setError(e.message.replace(/^\d+ — /, ''))
    } finally {
      setBusy(false)
    }
  }
  return { latest, active, busy, error, start }
}

// Durée estimée : dernier temps d'entraînement connu de chaque CNN demandé.
export function estimate(archs, byArch) {
  const secs = archs.map((a) => byArch[a]?.[0]?.train_seconds).filter(Boolean)
  if (!secs.length) return null
  const min = Math.max(1, Math.round(secs.reduce((s, v) => s + v, 0) / 60))
  return `≈ ${min} min`
}

// Panneau de la page Modèles : choisir un CNN ou tous, puis lancer.
export function TrainPanel({ archs, byArch, training }) {
  const [choice, setChoice] = useState('all')
  const selected = choice === 'all' ? archs : [choice]
  const eta = estimate(selected, byArch)
  return (
    <div className="card train-panel">
      <div className="train-row">
        <h2>Entraînement</h2>
        <label className="train-select">
          <span className="sr-only">Modèle à entraîner</span>
          <select value={choice} onChange={(e) => setChoice(e.target.value)} disabled={training.active}>
            <option value="all">Tous les modèles ({archs.length})</option>
            {archs.map((a) => <option key={a} value={a}>{cnnName(a)}</option>)}
          </select>
        </label>
        <button className="primary" disabled={training.active || training.busy}
          onClick={() => training.start(choice === 'all' ? null : [choice])}>
          {training.busy ? 'Envoi…' : 'Lancer'}
        </button>
        {eta && !training.active && <span className="small">{eta}</span>}
      </div>
      <TrainStatus training={training} />
    </div>
  )
}

// Bouton de la sous-page d'un CNN.
export function TrainOneButton({ arch, byArch, training }) {
  const eta = estimate([arch], byArch)
  const mine = training.active && training.latest?.requested?.length === 1 && training.latest.requested[0] === arch
  return (
    <span className="train-one">
      <button className="secondary" disabled={training.active || training.busy} onClick={() => training.start([arch])}
        title={training.active && !mine ? 'Un autre entraînement est en cours' : undefined}>
        {mine ? 'Entraînement en cours…' : `Entraîner ${cnnName(arch)}`}
      </button>
      {eta && !training.active && <span className="small">{eta}</span>}
    </span>
  )
}

export function TrainStatus({ training }) {
  const { latest: r, error } = training
  if (error) return <p className="train-status err" role="status">{error}</p>
  if (!r) return null
  const names = r.requested.length && r.architectures ? r.requested.map(cnnName).join(', ') : 'tous les modèles'
  const done = new Set(r.trained.map((m) => m.architecture))
  let text
  if (r.status === 'pending') text = `Demande enregistrée (${names}) · démarrage dans la minute`
  else if (r.status === 'queued') text = `En file dans Airflow (${names}) · démarre après la pipeline en cours`
  else if (r.status === 'running') text = `Entraînement en cours · ${done.size} / ${r.requested.length} terminé(s)`
  else if (r.status === 'done') {
    const res = r.result || {}
    text = `Dernier entraînement (${names}) terminé · champion : ${cnnName(res.champion)}`
      + `${res.champion_version ? ` v${res.champion_version}` : ''} · F1 ${pct(res.champion_f1)}`
      + (res.changed ? ' (nouveau)' : '')
  } else if (r.status === 'skipped') text = `Entraînement non lancé : ${r.result?.reason || ''}`
  else text = `Échec de l’entraînement : ${r.result?.reason || 'voir Airflow'}`

  return (
    <div className={`train-status ${r.status}`} role="status" aria-live="polite">
      <p>{['pending', 'queued', 'running'].includes(r.status) && <span className="live-dot" aria-hidden="true" />}{text}</p>
      {r.status === 'running' && (
        <ul className="train-steps">
          {r.requested.map((a) => {
            const m = r.trained.find((t) => t.architecture === a)
            return (
              <li key={a} className={m ? 'ok' : ''}>
                <span className="mono">{cnnName(a)}</span>
                {m ? <span> v{m.version} · {pct(m.val_mean_f1)}</span> : <span className="small"> en attente</span>}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
