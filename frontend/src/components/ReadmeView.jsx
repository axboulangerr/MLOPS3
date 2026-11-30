import { useEffect, useRef, useState } from 'react'
import { api } from '../services/api.js'
import { Status, useLoad } from './useLoad.jsx'

const slug = (s) => s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
  .replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')

// #readme/<chemin du fichier> : document ouvert (lien partageable).
const routePath = () => decodeURIComponent(location.hash.slice(1).split('/').slice(1).join('/')) || null
const folder = (path) => (path.includes('/') ? path.replace(/\/[^/]+$/, '') : null)

// Résout un lien relatif d'un README vers un autre (ex. « ../services/README.md »).
function resolve(from, href) {
  const parts = (folder(from) || '').split('/').filter(Boolean)
  for (const seg of href.split('/')) {
    if (seg === '..') parts.pop()
    else if (seg && seg !== '.') parts.push(seg)
  }
  return parts.join('/')
}

// Page README : tous les README du projet (rendus en HTML par l'API, HTML brut échappé).
// À gauche la liste des documents, avec le sommaire du document ouvert.
export default function ReadmeView() {
  const docs = useLoad(api.readmes)
  const [path, setPath] = useState(routePath)
  const [toc, setToc] = useState([])
  const article = useRef(null)
  const list = docs.data || []
  const doc = list.find((d) => d.path === path) || list[0]

  useEffect(() => {
    const onHash = () => { setPath(routePath()); window.scrollTo({ top: 0 }) }
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  useEffect(() => {
    const el = article.current
    if (!el) return
    const heads = [...el.querySelectorAll('h2')]
    heads.forEach((h, i) => { h.id = `${slug(h.textContent) || 'section'}-${i}` })
    setToc(heads.map((h) => ({ id: h.id, text: h.textContent })))
    el.querySelectorAll('a[href^="http"]').forEach((a) => { a.target = '_blank'; a.rel = 'noreferrer' })
  }, [doc])

  const scrollTo = (e, id) => {
    e.preventDefault()
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  // Liens dans le document : ancres → défilement ; autre README → ouverture ici.
  const onArticleClick = (e) => {
    const a = e.target.closest('a[href]')
    if (!a || !doc) return
    const href = a.getAttribute('href')
    if (href.startsWith('#')) scrollTo(e, href.slice(1))
    else if (!/^[a-z]+:/i.test(href) && /readme(\.md)?$/i.test(href)) {
      e.preventDefault()
      location.hash = `readme/${resolve(doc.path, href)}`
    }
  }

  return (
    <Status loading={docs.loading && !docs.data} error={docs.error} empty={!list.length && 'Aucun README dans le projet.'}>
      {doc && (
        <div className="readme-layout">
          <nav className="readme-nav" aria-label="Documents">
            <ul>
              {list.map((d) => {
                const on = d === doc
                return (
                  <li key={d.path}>
                    <a href={`#readme/${d.path}`} aria-current={on ? 'page' : undefined} className="readme-doc">
                      <span className="readme-doc-name mono">{folder(d.path) || 'Vue d’ensemble'}</span>
                    </a>
                    {on && toc.length > 1 && (
                      <ul className="readme-toc">
                        {toc.map((t) => (
                          <li key={t.id}><a href={`#${t.id}`} onClick={(e) => scrollTo(e, t.id)}>{t.text}</a></li>
                        ))}
                      </ul>
                    )}
                  </li>
                )
              })}
            </ul>
          </nav>
          <article className="card markdown" ref={article} onClick={onArticleClick} key={doc.path}>
            <p className="readme-path mono small">{doc.path}</p>
            <div dangerouslySetInnerHTML={{ __html: doc.html }} />
          </article>
        </div>
      )}
    </Status>
  )
}
