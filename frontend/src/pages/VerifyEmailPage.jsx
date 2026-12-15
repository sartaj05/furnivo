import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { verifyEmail } from '../lib/api'

export default function VerifyEmailPage() {
  const [params] = useSearchParams()
  const [token, setToken] = useState(params.get('token') || '')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  async function submit(event) {
    event.preventDefault()
    setError('')
    setMessage('')
    setLoading(true)
    try {
      const result = await verifyEmail(token)
      setMessage(result.message || 'Email verified. You can now sign in.')
    } catch (err) {
      setError(err.message || 'Unable to verify email.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="login-layout">
      <section className="login-story">
        <Link className="brand brand-light" to="/"><span className="brand-mark brand-mark-light">F</span><span>Furnivo</span></Link>
        <div className="login-story-copy"><p className="eyebrow eyebrow-light">Account security</p><h1>One quick confirmation, then you are ready to work.</h1><p>Verify the email address connected to your Furnivo account.</p></div>
      </section>
      <section className="login-panel">
        <form className="login-card" onSubmit={submit}>
          <Link className="back-link" to="/login">← Back to sign in</Link>
          <div className="login-heading"><p className="eyebrow">Verify email</p><h2>Confirm your email address</h2><p>Use the token from your Furnivo verification email.</p></div>
          <label>Verification token<input value={token} onChange={(event) => setToken(event.target.value)} required /></label>
          {error && <div className="form-error">{error}</div>}
          {message && <div className="success-message">{message}<br /><Link to="/login">Continue to sign in</Link></div>}
          <button className="button login-button" disabled={loading}>{loading ? 'Verifying…' : 'Verify email'}</button>
        </form>
      </section>
    </div>
  )
}
