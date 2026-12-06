import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../services/api'

const POLL_MS = 1000

// The analysis runs on the server; this follows it and survives a page reload while it is still running.
export function useAnalysisJob(assessmentId, onDone) {
  const [job, setJob] = useState(null)
  const [error, setError] = useState(null)
  const timer = useRef(null)
  const done = useRef(onDone)
  done.current = onDone

  const follow = useCallback(
    (current) => {
      clearTimeout(timer.current)
      setJob(current)
      if (current.state === 'queued' || current.state === 'running') {
        timer.current = setTimeout(async () => {
          try {
            follow(await api.getDiagnosisJob(assessmentId))
          } catch (err) {
            setError(err)
          }
        }, POLL_MS)
      } else if (current.state === 'done') {
        done.current?.(current.result)
      } else if (current.state === 'failed') {
        setError(new Error(current.error))
      }
    },
    [assessmentId],
  )

  useEffect(() => {
    api
      .getDiagnosisJob(assessmentId)
      .then((current) => (current?.state === 'queued' || current?.state === 'running') && follow(current))
      .catch(() => {})
    return () => clearTimeout(timer.current)
  }, [assessmentId, follow])

  async function start() {
    setError(null)
    try {
      follow(await api.runDiagnosis(assessmentId))
    } catch (err) {
      setError(err)
    }
  }

  const running = job?.state === 'queued' || job?.state === 'running'
  return { job, running, error, start }
}
