import { useState } from "react";
import { UserPlus, Users } from "lucide-react";
import { apiFetch, jsonRequest } from "@/lib/api";
import { Notice, roles, useAction, useResource, type Matter, type Member, type Role } from "./workspace-data";

function RoleOptions() {
  return Object.entries(roles).map(([value, label]) => <option key={value} value={value}>{label}</option>);
}

function MemberRow({ member, manage, change }: {
  member: Member; manage: boolean; change: (role?: Role) => Promise<void>;
}) {
  const [role, setRole] = useState(member.role);
  const [confirm, setConfirm] = useState(false);
  const action = useAction();
  return <li className="member"><div className="row-name"><span className="avatar">{member.name.slice(0,1)}</span>
    <div><strong>{member.name}</strong><small>{roles[member.role]}</small></div></div>
    {manage && <div className="tools"><select aria-label={`Role for ${member.name}`} value={role} onChange={e => setRole(e.target.value as Role)}><RoleOptions/></select>
      <button disabled={action.busy || role === member.role} onClick={() => void action.run(() => change(role))}>Save role</button>
      {confirm ? <><button className="danger" disabled={action.busy} onClick={() => void action.run(() => change())}>Confirm removal</button><button onClick={() => setConfirm(false)}>Cancel</button></>
      : <button onClick={() => setConfirm(true)}>Remove access</button>}</div>}
    <Notice error={action.error}/></li>;
}

export function Team({ matter, userId, refreshCases }: { matter: Matter; userId: number; refreshCases: () => void }) {
  const [version, setVersion] = useState(0);
  const path = `/matters/${matter.id}` as const;
  const roster = useResource<Member[]>(`${path}/team`, version);
  const manage = matter.role === "partner";
  const invite = useAction();
  const [code, setCode] = useState<{ token: string; expires_at: string }>();
  const [notice, setNotice] = useState("");
  return <section><div className="section-line"><span><Users/> Case team</span><span>{roster.data?.length ?? "…"} {roster.data?.length === 1 ? "member" : "members"}</span></div>
    {manage && <div className="panel"><h3>Invite a member</h3><form className="inline-form" onSubmit={e => {
      e.preventDefault(); const form = e.currentTarget; const data = new FormData(form);
      void invite.run(async () => {
        setCode(undefined);
        const result = await apiFetch<{token: string; expires_at: string}>(`${path}/invitations`, jsonRequest("POST", Object.fromEntries(data)));
        setCode(result); form.reset();
      });
    }}><label>Email address<input type="email" name="email" required/></label><label>Case role<select defaultValue="invited_reviewer" name="role"><RoleOptions/></select></label>
      <button disabled={invite.busy} className="primary"><UserPlus/>Create invitation</button></form><Notice error={invite.error}/>
      {code && <div className="invite-code"><label>Share this invitation code<input readOnly value={code.token} onFocus={e => e.target.select()}/></label>
        <small>The recipient can use it on the sign-in page until {new Date(code.expires_at).toLocaleString()}.</small></div>}</div>}
    <Notice error={roster.error}/>{roster.error && <button onClick={() => setVersion(v=>v+1)}>Retry</button>}
    {!roster.data && !roster.error && <p role="status">Loading members…</p>}
    {notice && <p role="status">{notice}</p>}
    <ul className="rows">{roster.data?.map(member => <MemberRow key={member.id} member={member} manage={manage} change={async role => {
      await apiFetch(`${path}/team/${member.id}`, role ? jsonRequest("PATCH", { role }) : { method: "DELETE" });
      setNotice(role ? `Updated the role for ${member.name}.` : `Removed case access for ${member.name}.`);
      setVersion(v=>v+1); if (userId === member.id) refreshCases();
    }}/>)}</ul>
  </section>;
}
