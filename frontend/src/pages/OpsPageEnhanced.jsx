import { useEffect, useState } from 'react'
import AppShell from '../components/AppShell'
import { createBackup, getBackups, getDeploymentChecks, getOpsHealth, pruneBackupRetention, restoreBackup, restoreTestBackup, verifyBackup } from '../lib/api'
import '../styles/deployment.css'
import '../styles/backup-actions.css'

function BackupActions({ item, onDone }) {
  const [working, setWorking] = useState(false); const [message, setMessage] = useState('')
  async function verify() { setWorking(true); try { const result = await verifyBackup(item.filename); setMessage(result.item.valid ? `Verified · ${result.item.sha256.slice(0, 10)}…` : 'Invalid') } catch (error) { setMessage(error.message) } finally { setWorking(false) } }
  async function restoreTest() { setWorking(true); try { const result = await restoreTestBackup(item.filename); setMessage(result.item.valid ? `Restore test passed · ${result.item.mode}` : 'Restore test failed') } catch (error) { setMessage(error.message) } finally { setWorking(false) } }
  async function restore() { setWorking(true); try { const result = await restoreBackup(item.filename); setMessage(`Restored. Safety backup: ${result.item.safety_backup}`); onDone() } catch (error) { setMessage(error.message) } finally { setWorking(false) } }
  return <span className="backup-actions"><button className="button-link" onClick={verify} disabled={working}>Verify</button><button className="button-link" onClick={restoreTest} disabled={working}>Test restore</button><button className="button-link" onClick={restore} disabled={working}>Restore</button>{message && <small>{message}</small>}</span>
}
import '../styles/deployment.css'

function DeploymentReadiness({ deployment }) {
  if (!deployment) return null

  return (
    <section className="panel deployment-checks">
      <div className="panel-heading">
        <div>
          <p className="eyebrow">Environment readiness</p>
          <h3>{deployment.environment} · {deployment.ready ? 'Ready' : 'Action required'}</h3>
        </div>
        <span className={deployment.ready ? 'status status-complete' : 'status status-overdue'}>
          {deployment.ready ? 'Pass' : 'Review'}
        </span>
      </div>
      {(deployment.checks || []).map((check) => (
        <div className="deployment-check" key={check.name}>
          <span><strong>{check.name}</strong><small>{check.detail}</small></span>
          <b className={check.ok ? 'check-good' : 'check-warning'}>{check.ok ? 'OK' : 'Fix'}</b>
        </div>
      ))}
    </section>
  )
}

export default function OpsPageEnhanced() {
  const [health, setHealth] = useState(null)
  const [backups, setBackups] = useState([])
  const [deployment, setDeployment] = useState(null)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [working, setWorking] = useState(false)

  async function load() {
    const [healthResult, backupResult, deploymentResult] = await Promise.all([
      getOpsHealth(), getBackups(), getDeploymentChecks(),
    ])
    setHealth(healthResult)
    setBackups(backupResult.items || [])
    setDeployment(deploymentResult)
  }

  useEffect(() => { load().catch((err) => setError(err.message)) }, [])

  async function backup() {
    setWorking(true)
    setError('')
    try { await createBackup(); await load() } catch (err) { setError(err.message) } finally { setWorking(false) }
  }

  async function prune() {
    setWorking(true)
    setError('')
    setMessage('')
    try {
      const result = await pruneBackupRetention()
      setMessage(`Retention applied: ${result.item.local_removed || 0} local, ${result.item.remote_removed || 0} remote backup(s) removed.`)
      await load()
    } catch (err) { setError(err.message) } finally { setWorking(false) }
  }

  return (
    <AppShell title="Operations" eyebrow="Deployment health & backups" actions={<button className="button button-small" onClick={backup} disabled={working}>{working ? 'Creating…' : 'Create backup'}</button>}>
      {error && <div className="form-error">{error}</div>}
      {message && <div className="success-message">{message}</div>}
      <DeploymentReadiness deployment={deployment} />
      <section className="ops-health-grid">
        {health && <>
          <article className="panel ops-health-card"><span className="eyebrow">Application</span><strong>{health.status}</strong><small>{health.version} · {health.environment}</small></article>
          <article className="panel ops-health-card"><span className="eyebrow">Database</span><strong>{health.database}</strong><small>Auto-seed: {String(health.auto_seed)}</small></article>
          <article className="panel ops-health-card"><span className="eyebrow">Payments</span><strong>{health.payment_provider}</strong><small>Rate limit: {health.rate_limit_per_minute}/min</small></article>
        </>}
      </section>
      <section className="panel">
        <div className="panel-heading"><div><p className="eyebrow">Recovery points</p><h3>Database backups</h3></div><span className="card-actions"><span className="mode-chip">Admin only</span><button className="button secondary button-small" onClick={prune} disabled={working}>Apply retention</button></span></div>
        {backups.length ? <div className="backup-list">{backups.map((item) => <div className="backup-row" key={item.filename}><span><strong>{item.filename}</strong><small>{new Date(item.created_at).toLocaleString()}</small></span><span className="backup-actions"><b>{Math.round(Number(item.size_bytes || 0) / 1024)} KB</b><BackupActions item={item} onDone={load} /></span></div>)}</div> : <div className="empty-state"><h3>No backups created yet</h3><p>Create a backup before deploying schema or configuration changes.</p></div>}
      </section>
      <section className="panel ops-checklist"><p className="eyebrow">Production checklist</p><h3>Before go-live</h3><div><span>Set long SECRET_KEY and JWT_SECRET_KEY</span><span>Set AUTO_SEED=false</span><span>Run flask db upgrade against PostgreSQL</span><span>Configure PAYMENT_WEBHOOK_SECRET and provider keys</span><span>Store backups outside the application server</span></div></section>
    </AppShell>
  )
}
