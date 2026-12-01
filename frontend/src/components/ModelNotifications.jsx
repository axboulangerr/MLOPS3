import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../services/api.js'
import { cnnName, pct } from '../utils/format.js'
import { playSound } from '../utils/sound.js'

// Notifications : le site interroge /models et /pipeline/health toutes les 30 s.
// - nouveau modèle, nouveau champion (son clair) ;
// - pipeline bloquée ou anormalement lente, puis rétablie (son grave pour l'alerte) ;
// - notification du système (Notification API) si l'utilisateur l'a autorisée, même onglet en arrière-plan ;
// - message dans le site (toast) dans tous les cas.
// Les autres composants publient les leurs avec pushNotification() (ex. CSV de prédiction téléchargé).
// Le dernier modèle vu est gardé dans le navigateur : pas de notification pour l'historique.
const SEEN_KEY = 'leviathan:lastModelId'
const MUTE_KEY = 'leviathan:notificationsMuted'   // notifications système coupées
const SOUND_KEY = 'leviathan:notificationSound'    // '0' : son coupé
const HISTORY_KEY = 'leviathan:notificationHistory'
const HISTORY_MAX = 50
const POLL_MS = 30000
const supported = typeof window !== 'undefined' && 'Notification' in window

const store = {
  get: (k) => { try { return localStorage.getItem(k) } catch { return null } },
  set: (k, v) => { try { localStorage.setItem(k, v) } catch { /* stockage indisponible */ } },
}

const NOTIFY_EVENT = 'leviathan:notify'

// Publie une notification depuis n'importe quel composant (même circuit que les autres : toast, historique, son).
export function pushNotification(title, body = '', href = null, kind = 'success') {
  window.dispatchEvent(new CustomEvent(NOTIFY_EVENT, { detail: { title, body, href, kind } }))
}

const describe = (m) => `${cnnName(m.architecture)} v${m.version} · F1 ${pct(m.val_mean_f1)}`

export function useModelNotifications() {
  const [toasts, setToasts] = useState([])
  const [permission, setPermission] = useState(supported ? Notification.permission : 'unsupported')
  const [muted, setMuted] = useState(() => store.get(MUTE_KEY) === '1')
  const [sound, setSound] = useState(() => store.get(SOUND_KEY) !== '0')
  const [history, setHistory] = useState(() => {
    try { return JSON.parse(store.get(HISTORY_KEY) || '[]') } catch { return [] }
  })
  const soundRef = useRef(sound)
  soundRef.current = sound
  useEffect(() => store.set(HISTORY_KEY, JSON.stringify(history.slice(0, HISTORY_MAX))), [history])
  const seen = useRef(Number(store.get(SEEN_KEY)) || null)
  const champion = useRef(null)
  const mutedRef = useRef(muted)
  mutedRef.current = muted

  const health = useRef(null)
  const [pipeline, setPipeline] = useState(null)

  const toast = useCallback((t) => {
    const id = `${Date.now()}-${Math.random()}`
    setToasts((list) => [...list.slice(-3), { ...t, id }])
    setTimeout(() => setToasts((list) => list.filter((x) => x.id !== id)), 9000)
  }, [])

  // Chaque notification : historique + message dans le site + son, et notification système si autorisée.
  const notify = useCallback((title, body, href, kind = 'success') => {
    toast({ title, body, href, kind })
    setHistory((list) => [{ id: `${Date.now()}-${Math.random()}`, title, body, href, kind, at: Date.now(), read: false },
      ...list].slice(0, HISTORY_MAX))
    if (soundRef.current) playSound(kind)
    if (mutedRef.current || !supported || Notification.permission !== 'granted') return
    const n = new Notification(title, { body, icon: '/favicon.svg', tag: `leviathan-${title}` })
    n.onclick = () => { window.focus(); if (href) location.hash = href; n.close() }
  }, [toast])

  useEffect(() => {
    const onNotify = (e) => notify(e.detail.title, e.detail.body, e.detail.href, e.detail.kind)
    window.addEventListener(NOTIFY_EVENT, onNotify)
    return () => window.removeEventListener(NOTIFY_EVENT, onNotify)
  }, [notify])

  const check = useCallback(async () => {
    let models
    try { models = await api.models() } catch { return }
    if (!models.length) return
    const maxId = Math.max(...models.map((m) => m.id))
    const champ = models.find((m) => m.is_champion)

    if (seen.current == null) { // première visite : on part de l'état actuel
      seen.current = maxId
      store.set(SEEN_KEY, String(maxId))
    } else if (maxId > seen.current) {
      const fresh = models.filter((m) => m.id > seen.current).sort((a, b) => a.id - b.id)
      if (fresh.length === 1) {
        notify(`Nouveau modèle : ${cnnName(fresh[0].architecture)} v${fresh[0].version}`,
          `F1 macro ${pct(fresh[0].val_mean_f1)}`, `models/${fresh[0].architecture}`)
      } else {
        notify(`${fresh.length} nouveaux modèles`, fresh.map(describe).join('\n'), 'performances')
      }
      seen.current = maxId
      store.set(SEEN_KEY, String(maxId))
    }

    if (champ && champion.current != null && champ.id !== champion.current) {
      notify(`Nouveau champion : ${cnnName(champ.architecture)} v${champ.version}`,
        `F1 macro ${pct(champ.val_mean_f1)} · utilisé pour toutes les prédictions`, `models/${champ.architecture}`)
    }
    if (champ) champion.current = champ.id
  }, [notify])

  const checkHealth = useCallback(async () => {
    let h
    try { h = await api.pipelineHealth() } catch { return }
    setPipeline(h)
    const before = health.current
    health.current = h.state
    if (before == null || before === h.state) return
    if (h.state === 'blocked' || h.state === 'slow') {
      notify(h.state === 'blocked' ? 'Pipeline bloquée' : 'Pipeline anormalement lente', h.issues.join('\n'), 'drift', 'alert')
    } else if (h.state === 'ok' && (before === 'blocked' || before === 'slow')) {
      notify('Pipeline rétablie', 'Le watcher et les entraînements répondent normalement', 'drift')
    }
  }, [notify])

  useEffect(() => {
    checkHealth()
    const t = setInterval(checkHealth, POLL_MS)
    return () => clearInterval(t)
  }, [checkHealth])

  useEffect(() => {
    check()
    const t = setInterval(check, POLL_MS)
    return () => clearInterval(t)
  }, [check])

  // Notifications système : demande d'autorisation (au premier clic), puis marche / arrêt.
  const toggleSystem = async () => {
    if (!supported) return
    if (Notification.permission === 'granted') {
      const next = !muted
      setMuted(next)
      store.set(MUTE_KEY, next ? '1' : '0')
      return
    }
    setPermission(await Notification.requestPermission())
    setMuted(false)
    store.set(MUTE_KEY, '0')
  }
  const toggleSound = () => {
    const next = !sound
    setSound(next)
    store.set(SOUND_KEY, next ? '1' : '0')
    if (next) playSound('success') // aperçu du son
  }
  const markAllRead = () => setHistory((list) => list.map((n) => ({ ...n, read: true })))
  const clearHistory = () => setHistory([])

  const dismiss = (id) => setToasts((list) => list.filter((x) => x.id !== id))
  return { toasts, dismiss, permission, muted, sound, toggleSystem, toggleSound, pipeline, refreshHealth: checkHealth,
           history, markAllRead, clearHistory }
}

const ago = (t) => {
  const m = Math.round((Date.now() - t) / 60000)
  if (m < 1) return 'à l’instant'
  if (m < 60) return `il y a ${m} min`
  const h = Math.round(m / 60)
  if (h < 24) return `il y a ${h} h`
  return new Date(t).toLocaleDateString('fr-FR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
}

// Cloche de l'en-tête : pastille des non lues ; au clic, historique des notifications et réglages.
export function NotificationBell({ permission, muted, sound, toggleSystem, toggleSound, history, markAllRead, clearHistory }) {
  const [open, setOpen] = useState(false)
  const root = useRef(null)
  const unread = history.filter((n) => !n.read).length

  useEffect(() => {
    if (!open) return undefined
    const onDown = (e) => { if (root.current && !root.current.contains(e.target)) setOpen(false) }
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('pointerdown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('pointerdown', onDown); document.removeEventListener('keydown', onKey) }
  }, [open])

  const toggle = () => {
    if (open) markAllRead() // fermer le panneau = notifications lues
    setOpen(!open)
  }
  const systemOn = permission === 'granted' && !muted
  return (
    <div className="bell-wrap" ref={root}>
      <button className={`bell${open ? ' on' : ''}`} onClick={toggle} aria-expanded={open} aria-haspopup="dialog"
        aria-label={`Notifications${unread ? ` : ${unread} non lue(s)` : ''}`} title="Historique des notifications">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
          strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15z" />
          <path d="M10 20.5a2 2 0 0 0 4 0" />
        </svg>
        {unread > 0 && <span className="bell-count" aria-hidden="true">{unread > 9 ? '9+' : unread}</span>}
      </button>
      {open && (
        <div className="notif-panel" role="dialog" aria-label="Historique des notifications">
          <div className="notif-head">
            <h2>Notifications</h2>
            {history.length > 0 && <button className="ghost small-btn" onClick={clearHistory}>Effacer</button>}
          </div>
          {history.length ? (
            <ul className="notif-list">
              {history.map((n) => (
                <li key={n.id} className={`${n.kind === 'alert' ? 'alert' : ''}${n.read ? '' : ' unread'}`}>
                  <a href={n.href ? `#${n.href}` : undefined} onClick={() => setOpen(false)}>
                    <span className="notif-title">{n.title}</span>
                    {n.body.split('\n').map((line) => <span key={line} className="notif-body">{line}</span>)}
                    <span className="notif-time">{ago(n.at)}</span>
                  </a>
                </li>
              ))}
            </ul>
          ) : (
            <p className="notice notif-empty">Aucune notification pour l’instant. Les nouveaux modèles, les changements
              de champion et les blocages de la pipeline s’afficheront ici.</p>
          )}
          <div className="notif-settings">
            <label className="switch">
              <input type="checkbox" checked={sound} onChange={toggleSound} />
              <span>Son</span>
            </label>
            {permission !== 'unsupported' && (
              <label className="switch" title={permission === 'denied' ? 'Bloquées dans les réglages du navigateur pour ce site' : undefined}>
                <input type="checkbox" checked={systemOn} onChange={toggleSystem} disabled={permission === 'denied'} />
                <span>Notifications système{permission === 'denied' ? ' (bloquées par le navigateur)' : ''}</span>
              </label>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

// Messages dans le site, en haut à droite.
export function Toasts({ toasts, dismiss }) {
  return (
    <div className="toasts" role="status" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.kind === 'alert' ? 'alert' : ''}`}>
          <a className="toast-body" href={t.href ? `#${t.href}` : undefined} onClick={() => dismiss(t.id)}>
            <strong>{t.title}</strong>
            {t.body.split('\n').map((line) => <span key={line}>{line}</span>)}
          </a>
          <button className="ghost toast-close" onClick={() => dismiss(t.id)} aria-label="Fermer">×</button>
        </div>
      ))}
    </div>
  )
}

// Indicateur de santé de la pipeline (en-tête).
const PIPELINE = {
  ok: { label: 'Pipeline active', cls: 'ok' },
  slow: { label: 'Pipeline lente', cls: 'slow' },
  blocked: { label: 'Pipeline bloquée', cls: 'blocked' },
  unknown: { label: 'Pipeline : en attente', cls: '' },
}

export function PipelineStatus({ pipeline, onChange }) {
  const [busy, setBusy] = useState(false)
  if (!pipeline) return null
  // Bouton « Débloquer » : arrête dans Airflow les tâches figées signalées par l'état de santé.
  const unblock = async () => {
    setBusy(true)
    try {
      const res = await api.unblockPipeline()
      pushNotification(res.actions.length ? 'Pipeline débloquée' : 'Rien à débloquer',
        res.actions.length ? res.actions.join('\n') : res.message, 'drift')
    } catch (e) {
      pushNotification('Déblocage impossible', e.message, 'drift', 'alert')
    } finally {
      setBusy(false)
      onChange?.()
    }
  }
  const st = PIPELINE[pipeline.state] || PIPELINE.unknown
  const w = pipeline.watcher
  const lines = [
    w.minutes_ago == null ? 'Watcher : pas encore de passage' : `Watcher : dernier passage il y a ${w.minutes_ago < 1 ? 'moins d’une minute' : `${Math.round(w.minutes_ago)} min`}`,
    ...pipeline.trainings.map((t) => `Entraînement ${cnnName(t.arch)} : époque ${t.epoch}/${t.epochs}, ${Math.round(t.elapsed_min)} min`
      + (t.expected_min ? ` (habituellement ${Math.round(t.expected_min)} min)` : '')),
    ...pipeline.issues,
  ]
  return (
    <span className="pipeline-status-wrap">
    <a href="#drift" className={`pipeline-status ${st.cls}`} title={lines.join('\n')} aria-label={`${st.label}. ${lines.join('. ')}`}>
      <span className="pipeline-dot" aria-hidden="true" />
      {st.label}
      {pipeline.trainings.length > 0 && pipeline.state === 'ok' && (
        <span className="small"> · entraînement {cnnName(pipeline.trainings[0].arch)} {pipeline.trainings[0].epoch}/{pipeline.trainings[0].epochs}</span>
      )}
    </a>
    {pipeline.state === 'blocked' && (
      <button type="button" className="unblock-btn" onClick={unblock} disabled={busy} aria-busy={busy}
        title="Arrêter dans Airflow les tâches figées (watcher, entraînement) pour que la pipeline reparte">
        {busy ? 'Déblocage…' : 'Débloquer'}
      </button>
    )}
    </span>
  )
}
