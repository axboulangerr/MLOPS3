import { useCallback, useEffect, useState } from 'react'

// Charge une ressource de l'API ; `reload` pour rafraîchir après une action.
export function useLoad(fn, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const load = useCallback(() => {
    setState((s) => ({ ...s, loading: true }))
    fn()
      .then((data) => setState({ data, error: null, loading: false }))
      .catch((error) => setState({ data: null, error, loading: false }))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  useEffect(load, [load])
  return { ...state, reload: load }
}

export function Status({ loading, error, empty, children }) {
  if (error) return <p className="notice error">{error.message}</p>
  if (loading) return <p className="notice">Chargement…</p>
  if (empty) return <p className="notice">{empty}</p>
  return children
}
