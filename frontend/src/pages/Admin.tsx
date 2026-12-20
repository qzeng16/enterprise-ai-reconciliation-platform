import { useState, type FormEvent } from 'react'
import { useAuth } from '../auth'
import { pageQuery, patch } from '../api'
import { useAction, useQuery } from '../hooks'
import { date, Empty, Json, Notice, PageTitle, Pager, Panel, pretty, QueryState, Status, Table } from '../components'
import type { Audit, Role, User } from '../types'

function UserRow({ user, refresh }: { user: User; refresh: () => void }) {
  const { user: current, api } = useAuth()
  const [role, setRole] = useState<Role>(user.role)
  const [active, setActive] = useState(user.is_active)
  const action = useAction()
  function save(event: FormEvent) {
    event.preventDefault()
    void action.run(async () => { await api(`/users/${user.id}`, patch({ role, is_active: active })); refresh() }, 'Access updated.')
  }
  return <tr><td>{user.email}<div className="muted text-xs">#{user.id}</div></td><td><Status value={user.is_active ? 'ACTIVE' : 'INACTIVE'}/></td><td>{pretty(user.role)}</td><td>{user.id === current?.id ? <span className="muted">Your account</span> : <form className="flex gap-2 items-center flex-wrap" onSubmit={save}><label className="sr-only" htmlFor={`role-${user.id}`}>Role for {user.email}</label><select id={`role-${user.id}`} value={role} onChange={event => setRole(event.target.value as Role)}>{(['ADMIN','ANALYST','REVIEWER','VIEWER'] as Role[]).map(item => <option key={item} value={item}>{pretty(item)}</option>)}</select><label className="check-label"><input type="checkbox" checked={active} onChange={event => setActive(event.target.checked)}/>Active</label><button className="secondary small" disabled={action.busy || (role === user.role && active === user.is_active)}>Save</button><Notice error={action.error} success={action.success}/></form>}</td></tr>
}
export function Users() {
  const [offset, setOffset] = useState(0)
  const query = useQuery<User[]>(`/users${pageQuery(offset)}`)
  return <><PageTitle title="User management" description="Verify account ownership before approval and grant the minimum required role."/><Panel title="Workspace accounts" action={<button className="secondary small" onClick={query.refresh}>Refresh</button>}><QueryState {...query} retry={query.refresh}/>{query.data?.length ? <Table columns={['Email', 'Status', 'Role', 'Change access']}>{query.data.map(user => <UserRow key={`${user.id}-${user.role}-${user.is_active}`} user={user} refresh={query.refresh}/>)}</Table> : query.data && <Empty>No users found.</Empty>}{query.data && <Pager offset={offset} count={query.data.length} change={setOffset}/>}</Panel></>
}
export function AuditEvents() {
  const [offset, setOffset] = useState(0)
  const query = useQuery<Audit[]>(`/audit-events${pageQuery(offset)}`)
  return <><PageTitle title="Audit trail" description="Inspect recorded access changes, business operations and review decisions."/><Panel title="Audit events" action={<button className="secondary small" onClick={query.refresh}>Refresh</button>}><QueryState {...query} retry={query.refresh}/>{query.data?.length ? <Table columns={['Occurred', 'Actor', 'Action', 'Resource', 'Details']}>{query.data.map(event => <tr key={event.id}><td>{date(event.created_at)}</td><td>{event.actor_id === null ? 'System' : `User #${event.actor_id}`}</td><td>{pretty(event.action)}</td><td>{event.resource_type} #{event.resource_id}</td><td><details><summary>Details</summary><Json value={event.details}/></details></td></tr>)}</Table> : query.data && <Empty>No audit events.</Empty>}{query.data && <Pager offset={offset} count={query.data.length} change={setOffset}/>}</Panel></>
}
