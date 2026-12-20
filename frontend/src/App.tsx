import { useState } from 'react'
import { HashRouter, NavLink, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth'
import { pretty } from './components'
import { AuthPage } from './pages/AuthPage'
import { Dashboard } from './pages/Dashboard'
import { DocumentDetail, Documents } from './pages/Documents'
import { Jobs } from './pages/Jobs'
import { ExplanationPage, ReportPage, RunPage, Runs } from './pages/Runs'
import { AuditEvents, Users } from './pages/Admin'
import { Account } from './pages/Account'

function Workspace() {
  const { user, logout } = useAuth()
  const [signingOut, setSigningOut] = useState(false)
  const location = useLocation()
  if (!user) return <AuthPage/>
  const admin = user.role === 'ADMIN'
  const links = [
    { to: '/', label: 'Overview', icon: '▦' },
    { to: '/documents', label: 'Documents', icon: '▤' },
    { to: '/jobs', label: 'Processing jobs', icon: '◷' },
    { to: '/runs', label: 'Reconciliations', icon: '⇄' },
  ]
  return <div className="workspace">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark">L<span>.</span></div><div><strong>LedgerWorks</strong><span>Finance workspace</span></div></div>
      <nav aria-label="Primary navigation"><p className="nav-heading">Workspace</p>{links.map(link => <NavLink key={link.to} to={link.to} end={link.to === '/'}><span aria-hidden="true" className="nav-icon">{link.icon}</span>{link.label}</NavLink>)}
      {admin && <><p className="nav-heading">Administration</p><NavLink to="/users"><span className="nav-icon" aria-hidden="true">♙</span>Users</NavLink><NavLink to="/audit"><span className="nav-icon" aria-hidden="true">≡</span>Audit trail</NavLink></>}
      <p className="nav-heading">Settings</p><NavLink to="/account"><span className="nav-icon" aria-hidden="true">⚙</span>My account</NavLink></nav>
      <div className="side-bottom"><div className="avatar">{user.email.substring(0,1).toUpperCase()}</div><div className="identity"><strong>{user.email}</strong><span>{pretty(user.role)}</span></div></div>
    </aside>
    <div className="main-shell"><header className="topbar"><span>Enterprise reconciliation</span><button className="secondary small" disabled={signingOut} onClick={async () => {setSigningOut(true); await logout(); setSigningOut(false)}}>Sign out</button></header>
    <main className="content" key={location.pathname}>
      <Routes>
        <Route path="/" element={<Dashboard/>}/>
        <Route path="/documents" element={<Documents/>}/>
        <Route path="/documents/:id" element={<DocumentDetail/>}/>
        <Route path="/jobs" element={<Jobs/>}/>
        <Route path="/runs" element={<Runs/>}/>
        <Route path="/runs/:id" element={<RunPage/>}/>
        <Route path="/reports/:id" element={<ReportPage/>}/>
        <Route path="/anomalies/:id" element={<ExplanationPage/>}/>
        <Route path="/users" element={admin ? <Users/> : <Navigate to="/" replace/>}/>
        <Route path="/audit" element={admin ? <AuditEvents/> : <Navigate to="/" replace/>}/>
        <Route path="/account" element={<Account/>}/>
        <Route path="*" element={<Navigate to="/" replace/>}/>
      </Routes>
    </main></div>
  </div>
}
export default function App() { return <HashRouter><AuthProvider><Workspace/></AuthProvider></HashRouter> }
