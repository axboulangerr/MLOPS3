// Sons des notifications, synthétisés avec Web Audio (aucun fichier audio à charger).
// Les navigateurs n'autorisent le son qu'après une interaction : le contexte audio est créé
// (ou réveillé) au premier clic ou à la première touche sur la page.
let ctx = null

function audio() {
  if (ctx) return ctx
  const AC = window.AudioContext || window.webkitAudioContext
  if (!AC) return null
  ctx = new AC()
  return ctx
}

if (typeof window !== 'undefined') {
  const unlock = () => { const c = audio(); if (c?.state === 'suspended') c.resume() }
  window.addEventListener('pointerdown', unlock, { once: false, passive: true })
  window.addEventListener('keydown', unlock, { once: false, passive: true })
}

// Une note : attaque douce, décroissance exponentielle (son de clochette, pas de « bip » sec).
function note(c, freq, start, duration, gain, type = 'sine') {
  const osc = c.createOscillator()
  const amp = c.createGain()
  osc.type = type
  osc.frequency.setValueAtTime(freq, start)
  amp.gain.setValueAtTime(0.0001, start)
  amp.gain.exponentialRampToValueAtTime(gain, start + 0.015)
  amp.gain.exponentialRampToValueAtTime(0.0001, start + duration)
  osc.connect(amp).connect(c.destination)
  osc.start(start)
  osc.stop(start + duration + 0.05)
}

// kind : « success » (nouveau modèle, nouveau champion) ou « alert » (pipeline bloquée).
export function playSound(kind = 'success') {
  const c = audio()
  if (!c || c.state !== 'running') return // pas encore d'interaction : le navigateur refuserait le son
  const t = c.currentTime + 0.02
  if (kind === 'alert') {
    note(c, 440, t, 0.35, 0.12, 'triangle')
    note(c, 330, t + 0.22, 0.5, 0.12, 'triangle')
  } else {
    note(c, 880, t, 0.5, 0.09)          // la
    note(c, 1318.5, t + 0.12, 0.7, 0.07) // mi, une quinte au-dessus
  }
}
