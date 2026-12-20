import { useState, type FormEvent } from 'react'
import { useAuth } from '../auth'
import { useAction } from '../hooks'
import { Notice } from '../components'

export function AuthPage() {
  const { login, register, message } = useAuth()
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const action = useAction()
  function submit(event: FormEvent) {
    event.preventDefault()
    void action.run(async () => {
      if (mode === 'login') await login(email, password)
      else { await register(email, password); setPassword('') }
    }, mode === 'register' ? 'Registration received. An administrator must approve your account before sign-in.' : '')
  }
  return <main className="auth-screen">
    <section className="auth-brand">
      <div className="brand-mark">L<span>.</span></div>
      <div className="auth-hero"><p className="eyebrow">LEDGERWORKS</p><h1>Reconcile with<br/>confidence.</h1><p>Review purchasing documents, resolve invoice discrepancies and trace decisions back to their source.</p><div className="auth-feature">Document intake</div><div className="auth-feature">Three-way matching</div><div className="auth-feature">Evidence-based review</div></div>
      <p className="text-sm text-slate-300">Enterprise AI Document &amp; Reconciliation Platform</p>
    </section>
    <section className="auth-form-area"><div className="auth-form">
      <p className="eyebrow">Finance workspace</p><h2>{mode === 'login' ? 'Welcome back' : 'Request access'}</h2>
      <p className="muted">{mode === 'login' ? 'Sign in to your approved account.' : 'Your account will remain inactive until an administrator approves it.'}</p>
      <Notice error={action.error || message} success={action.success}/>
      <form onSubmit={submit} className="form-stack">
        <label>Email<input type="email" value={email} onChange={e => setEmail(e.target.value)} autoComplete="email" required maxLength={254}/></label>
        <label>Password<input type="password" value={password} onChange={e => setPassword(e.target.value)} required minLength={mode === 'register' ? 15 : 1} maxLength={128} autoComplete={mode === 'login' ? 'current-password' : 'new-password'}/></label>
        {mode === 'register' && <p className="muted text-xs">Use 15–128 characters.</p>}
        <button className="primary w-full" disabled={action.busy} type="submit">{action.busy ? 'Please wait…' : mode === 'login' ? 'Sign in' : 'Request access'}</button>
      </form>
      <button className="link-button mt-6" onClick={() => {setMode(mode === 'login' ? 'register' : 'login'); setPassword('')}} disabled={action.busy}>{mode === 'login' ? 'Request a new account' : 'Return to sign in'}</button>
      <p className="text-xs muted mt-8">Session tokens expire automatically. Reloading the page requires signing in again.</p>
    </div></section>
  </main>
}
