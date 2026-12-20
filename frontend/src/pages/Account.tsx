import { useState, type FormEvent } from 'react'
import { useAuth } from '../auth'
import { post } from '../api'
import { useAction } from '../hooks'
import { Notice, PageTitle, Panel, pretty } from '../components'

export function Account() {
  const { user, api, clearSession } = useAuth()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const action = useAction()
  function submit(event: FormEvent) {
    event.preventDefault()
    void action.run(async () => {
      await api('/auth/change-password', post({ current_password: current, new_password: next }))
      // The successful password change already revoked all tokens.
      clearSession()
    })
  }
  return <><PageTitle title="My account"/><Panel title="Profile"><p>{user?.email}</p><p className="muted">{pretty(user!.role)} · User #{user?.id}</p></Panel><Panel title="Change password"><Notice error={action.error}/><form className="form-stack max-w-md" onSubmit={submit}><label>Current password<input type="password" autoComplete="current-password" value={current} maxLength={128} onChange={event => setCurrent(event.target.value)} required/></label><label>New password<input type="password" autoComplete="new-password" value={next} minLength={15} maxLength={128} onChange={event => setNext(event.target.value)} required/></label><p className="muted text-xs">Changing your password signs out every session.</p><button className="primary self-start" disabled={action.busy}>Update password</button></form></Panel></>
}
