import { useCallback, useEffect, useState } from 'react'

/** Simple data-fetching hook: { data, error, loading, reload } */
export function useApi(fn, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true })

  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(fn, deps)

  const reload = useCallback(async () => {
    setState((s) => ({ ...s, loading: true, error: null }))
    try {
      const data = await load()
      setState({ data, error: null, loading: false })
      return data
    } catch (error) {
      setState({ data: null, error, loading: false })
      return null
    }
  }, [load])

  useEffect(() => {
    reload()
  }, [reload])

  return { ...state, reload, setData: (data) => setState((s) => ({ ...s, data })) }
}
