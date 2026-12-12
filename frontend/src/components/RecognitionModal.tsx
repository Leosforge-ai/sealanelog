import { useEffect, useRef, useState, type FormEvent } from 'react'
import { API_BASE_URL } from '../config'

type Result =
  | { model_status: 'ready'; ship_class: string; confidence: number }
  | { model_status: 'weights_not_configured'; message: string }

export default function RecognitionModal({ onClose }: { onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const pending = useRef<AbortController>(null)
  const [file, setFile] = useState<File>()
  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState<Result>()
  const [error, setError] = useState('')

  useEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => {
      pending.current?.abort()
      element.close()
    }
  }, [])

  async function recognize(event: FormEvent) {
    event.preventDefault()
    if (!file || loading) return
    if (!['image/jpeg', 'image/png'].includes(file.type) || file.size > 10 * 1024 * 1024) {
      setError('Choose a JPEG or PNG image up to 10 MiB.')
      return
    }
    const controller = new AbortController()
    pending.current = controller
    setLoading(true)
    setResult(undefined)
    setError('')
    const data = new FormData()
    data.append('image', file)
    try {
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(20_000)])
      const response = await fetch(`${API_BASE_URL}/api/recognize/image`, {
        method: 'POST', body: data, signal,
      })
      const body = await response.json()
      if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : '')
      setResult(body)
    } catch (failure) {
      if (!controller.signal.aborted) {
        setError(failure instanceof Error && failure.message
          ? failure.message : 'Recognition is unavailable.')
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }

  return (
    <dialog ref={dialog} className="recognition glass rounded-2xl text-slate-100" aria-labelledby="recognition-title"
      onCancel={(event) => { event.preventDefault(); onClose() }}>
      <div className="inspector-heading">
        <h2 id="recognition-title">Recognize a vessel</h2>
        <button type="button" className="close" aria-label="Close recognition" onClick={onClose}>×</button>
      </div>
      <form className="inspector-body recognition-form" onSubmit={recognize}>
        <label htmlFor="vessel-image">Vessel photo (JPEG or PNG)</label>
        <input id="vessel-image" type="file" accept="image/jpeg,image/png" disabled={loading}
          onChange={(event) => {
            setFile(event.currentTarget.files?.[0])
            setError('')
            setResult(undefined)
          }} />
        <button className="pill" type="submit" disabled={!file || loading}>
          {loading ? 'Recognizing…' : 'Recognize'}
        </button>
        {error && <p role="alert">{error}</p>}
        {result && <p role="status">{result.model_status === 'ready'
          ? `${result.ship_class} · ${(result.confidence * 100).toFixed(1)}% confidence`
          : `Model weights not configured. ${result.message}`}</p>}
      </form>
    </dialog>
  )
}
