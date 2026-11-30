import { useRef, useState } from 'react'
import { api } from '../services/api.js'
import { IconUpload } from './icons.jsx'

// Zone de dépôt d'un nouveau lot (bas de la sidebar) : un zip glissé ou choisi est envoyé à l'API,
// qui crée app/data/lotN ; le watcher Airflow lance ensuite la pipeline.
export default function LotDrop() {
  const input = useRef(null)
  const [over, setOver] = useState(false)
  const [state, setState] = useState({ busy: false, error: null, done: null })

  const send = async (file) => {
    if (!file) return
    if (!file.name.toLowerCase().endsWith('.zip')) {
      setState({ busy: false, error: 'Déposez une archive .zip', done: null })
      return
    }
    setState({ busy: true, error: null, done: null })
    try {
      setState({ busy: false, error: null, done: await api.uploadLot(file) })
    } catch (e) {
      setState({ busy: false, error: e.message.replace(/^\d+ — /, ''), done: null })
    } finally {
      if (input.current) input.current.value = ''
    }
  }

  const onDrop = (e) => {
    e.preventDefault()
    setOver(false)
    send(e.dataTransfer.files?.[0])
  }

  const { busy, error, done } = state
  return (
    <div className="lot-drop-wrap">
      <label
        className={`lot-drop${over ? ' over' : ''}${busy ? ' busy' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true) }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
        aria-busy={busy}
      >
        <input ref={input} type="file" accept=".zip,application/zip" className="sr-only" disabled={busy}
          onChange={(e) => send(e.target.files?.[0])} />
        <IconUpload className="lot-drop-icon" />
        <span className="lot-drop-text">
          <span className="lot-drop-title">{busy ? 'Envoi…' : 'Nouveau lot'}</span>
          <span className="lot-drop-hint">Glissez un .zip ou cliquez</span>
        </span>
      </label>
      <p className="lot-drop-status" role="status" aria-live="polite">
        {done && <span className="ok">{done.lot} ajouté · {done.n_images} images{done.has_labels ? ' + labels' : ''}</span>}
        {error && <span className="err">{error}</span>}
      </p>
    </div>
  )
}
