import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../services/api.js'
import { ATTRIBUTE_CLASSES, ATTRIBUTE_LABELS, ATTRIBUTE_SHORT } from '../utils/format.js'
import { Status, useLoad } from './useLoad.jsx'
import { pushNotification } from './ModelNotifications.jsx'

// Éditeur du labels.csv d'un lot : une ligne par image, une liste déroulante par attribut.
// Deux façons de remplir, au choix : image par image, ou en collant un tableau (le CSV des
// prédictions du bouton « Prédire », ou des colonnes copiées depuis un tableur).
// Les classes n'ont pas de nom dans le projet : on affiche les valeurs du CSV telles quelles.

const ATTRS = Object.keys(ATTRIBUTE_SHORT)
const EMPTY = ''

const blankRow = () => Object.fromEntries(ATTRS.map((a) => [a, EMPTY]))
const isComplete = (row) => ATTRS.every((a) => row[a] !== EMPTY && row[a] != null)
const sameRow = (a, b) => ATTRS.every((x) => String(a[x] ?? '') === String(b[x] ?? ''))

export default function LabelsEditor({ lot, onClose, onSaved }) {
  const { data, error, loading } = useLoad(() => api.lotImages(lot), [lot])
  const [draft, setDraft] = useState(null)
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState(null)
  const [showPaste, setShowPaste] = useState(false)
  const closeRef = useRef(null)

  // État initial : les étiquettes déjà présentes dans labels.csv.
  const initial = useMemo(() => {
    if (!data) return null
    return Object.fromEntries(data.map((r) => [r.filename,
      Object.fromEntries(ATTRS.map((a) => [a, r.labels?.[a] ?? EMPTY]))]))
  }, [data])
  useEffect(() => { if (initial) setDraft(initial) }, [initial])

  // Échap ferme, et le focus part sur le bouton de fermeture (lecteurs d'écran, clavier).
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    closeRef.current?.focus()
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  if (!draft) {
    return (
      <Shell lot={lot} onClose={onClose} closeRef={closeRef}>
        <Status loading={loading} error={error}><p className="notice">Chargement…</p></Status>
      </Shell>
    )
  }

  const setCell = (filename, attr, value) =>
    setDraft((d) => ({ ...d, [filename]: { ...d[filename], [attr]: value } }))

  const clearRow = (filename) => setDraft((d) => ({ ...d, [filename]: blankRow() }))

  // Lignes complètes ET modifiées : seules celles-là partent à l'API.
  const changed = Object.entries(draft).filter(([f, row]) => isComplete(row) && !sameRow(row, initial[f]))
  const incomplete = Object.entries(draft).filter(([f, row]) =>
    !isComplete(row) && ATTRS.some((a) => row[a] !== EMPTY) && !sameRow(row, initial[f]))
  const nFilled = Object.values(draft).filter(isComplete).length

  const save = async () => {
    setSaving(true)
    setMessage(null)
    try {
      const labels = Object.fromEntries(changed.map(([f, row]) =>
        [f, Object.fromEntries(ATTRS.map((a) => [a, Number(row[a])]))]))
      const res = await api.saveLabels(lot, labels)
      pushNotification(`labels.csv mis à jour : ${lot}`, `${res.n_saved} image(s) annotée(s)\n${res.message}`)
      onSaved?.()
      onClose()
    } catch (e) {
      setMessage({ tone: 'fail', text: e.message })
    } finally {
      setSaving(false)
    }
  }

  const applyPaste = (text) => {
    const { rows, matched, ignored, bad } = parsePaste(text, new Set(Object.keys(draft)))
    if (!matched) {
      setMessage({ tone: 'fail', text: "Aucune ligne reconnue. Attendu : nom de fichier puis les 7 valeurs, séparés par des virgules, des points-virgules ou des tabulations." })
      return
    }
    setDraft((d) => ({ ...d, ...Object.fromEntries(Object.entries(rows).map(([f, r]) => [f, { ...d[f], ...r }])) }))
    setShowPaste(false)
    setMessage({ tone: 'ok', text: `${matched} ligne(s) reprise(s)`
      + (ignored ? ` · ${ignored} nom(s) de fichier hors du lot` : '')
      + (bad ? ` · ${bad} ligne(s) mal formée(s) ou hors bornes` : '')
      + ' — rien n’est enregistré tant que vous n’avez pas cliqué sur Enregistrer.' })
  }

  return (
    <Shell lot={lot} onClose={onClose} closeRef={closeRef}
      foot={
        <>
          <span className="small">
            {nFilled} / {Object.keys(draft).length} images annotées
            {changed.length > 0 && <> · <strong>{changed.length} modification(s) à enregistrer</strong></>}
            {incomplete.length > 0 && <span className="fail"> · {incomplete.length} ligne(s) incomplète(s), non enregistrée(s)</span>}
          </span>
          <span className="labels-foot-actions">
            <button type="button" className="ghost" onClick={onClose} disabled={saving}>Annuler</button>
            <button type="button" onClick={save} disabled={saving || !changed.length} aria-busy={saving}>
              {saving ? 'Enregistrement…' : 'Enregistrer'}
            </button>
          </span>
        </>
      }>
      <div className="labels-bar">
        <button type="button" className="secondary" onClick={() => setShowPaste((v) => !v)}>
          {showPaste ? 'Fermer le collage' : 'Coller un tableau'}
        </button>
        <span className="small">
          Remplissez image par image, ou collez un tableau (CSV du bouton « Prédire », ou colonnes copiées depuis un tableur).
        </span>
      </div>
      {showPaste && <PasteBox onApply={applyPaste} onCancel={() => setShowPaste(false)} />}
      {message && <p className={`notice ${message.tone === 'fail' ? 'error' : 'ok'}`} role="status">{message.text}</p>}

      <div className="table-wrap flat labels-scroll">
        <table className="labels-table">
          <thead>
            <tr>
              <th>Image</th>
              {ATTRS.map((a) => (
                <th key={a} className="n" title={`${ATTRIBUTE_LABELS[a]} · ${ATTRIBUTE_CLASSES[a]} classes (0 à ${ATTRIBUTE_CLASSES[a] - 1})`}>
                  {ATTRIBUTE_SHORT[a]}
                </th>
              ))}
              <th />
            </tr>
          </thead>
          <tbody>
            {data.map((r) => {
              const row = draft[r.filename]
              const complete = isComplete(row)
              const dirty = !sameRow(row, initial[r.filename])
              return (
                <tr key={r.filename} className={dirty ? 'dirty' : ''}>
                  <th scope="row" className="labels-img">
                    <img src={api.imageUrl(r.id)} alt="" loading="lazy" width="78" height="48" />
                    <span className="mono small">{r.filename}</span>
                    {!complete && <span className="small todo-tag">à annoter</span>}
                  </th>
                  {ATTRS.map((a) => (
                    <td key={a} className="n">
                      <select aria-label={`${ATTRIBUTE_LABELS[a]} de ${r.filename}`} value={row[a]}
                        className={row[a] === EMPTY ? 'empty' : ''}
                        onChange={(e) => setCell(r.filename, a, e.target.value)}>
                        <option value={EMPTY}>—</option>
                        {Array.from({ length: ATTRIBUTE_CLASSES[a] }, (_, k) => (
                          <option key={k} value={k}>{k}</option>
                        ))}
                      </select>
                    </td>
                  ))}
                  <td>
                    <button type="button" className="ghost small-btn" onClick={() => clearRow(r.filename)}
                      disabled={ATTRS.every((a) => row[a] === EMPTY)}>Vider</button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </Shell>
  )
}

function Shell({ lot, onClose, closeRef, children, foot }) {
  return (
    <div className="labels-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className="labels-panel" role="dialog" aria-modal="true" aria-label={`Annotations du lot ${lot}`}>
        <header className="labels-head">
          <h2>{lot} · <span className="mono">labels.csv</span></h2>
          <button type="button" className="ghost" ref={closeRef} onClick={onClose} aria-label="Fermer">✕</button>
        </header>
        <div className="labels-body">{children}</div>
        {foot && <footer className="labels-foot">{foot}</footer>}
      </div>
    </div>
  )
}

function PasteBox({ onApply, onCancel }) {
  const [text, setText] = useState('')
  return (
    <div className="paste-box">
      <label className="small" htmlFor="paste-area">
        Une ligne par image : nom du fichier puis les 7 valeurs ({ATTRS.join(', ')}).
        Séparateur virgule, point-virgule ou tabulation. Une ligne d’en-tête est ignorée.
      </label>
      <textarea id="paste-area" rows="6" value={text} onChange={(e) => setText(e.target.value)} autoFocus
        placeholder={'fish_00000.png,0,1,0,0,5,0,1\nfish_00001.png,2,1,1,1,0,1,0'} />
      <div className="paste-actions">
        <button type="button" className="ghost" onClick={onCancel}>Annuler</button>
        <button type="button" className="secondary" onClick={() => onApply(text)} disabled={!text.trim()}>
          Reprendre dans le tableau
        </button>
      </div>
    </div>
  )
}

// Analyse un collage CSV/TSV. Ne renvoie que les lignes dont le nom de fichier appartient au lot et
// dont les 7 valeurs sont des entiers dans les bornes de leur attribut.
export function parsePaste(text, known) {
  const rows = {}
  let matched = 0, ignored = 0, bad = 0
  for (const line of text.split(/\r?\n/)) {
    if (!line.trim()) continue
    const cells = line.split(/[\t;,]/).map((c) => c.trim().replace(/^"|"$/g, ''))
    if (cells.length < ATTRS.length + 1) { bad += 1; continue }
    const filename = cells[0]
    if (filename === 'filename') continue            // en-tête
    if (!known.has(filename)) { ignored += 1; continue }
    const values = {}
    let ok = true
    ATTRS.forEach((a, i) => {
      const v = Number(cells[i + 1])
      if (!Number.isInteger(v) || v < 0 || v >= ATTRIBUTE_CLASSES[a]) ok = false
      else values[a] = String(v)
    })
    if (!ok) { bad += 1; continue }
    rows[filename] = values
    matched += 1
  }
  return { rows, matched, ignored, bad }
}
