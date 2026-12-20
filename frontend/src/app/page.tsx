"use client";

import { useEffect, useState } from "react";
import { Archive, ArrowRight, BriefcaseBusiness, FolderOpen, History, Landmark, LayoutGrid, LogOut, Users } from "lucide-react";
import { apiFetch, ApiError, jsonRequest } from "@/lib/api";
import { message, Notice, roles, useAction, useResource, type Matter, type User } from "@/components/workspace-data";
import { FileExplorer } from "@/components/file-explorer";
import { Team } from "@/components/case-team";
import { CaseActivity } from "@/components/case-activity";

function Brand() {
  return <div className="brand"><Landmark aria-hidden="true" /><span>Folio</span></div>;
}

function Entry({ onLogin }: { onLogin: (user: User) => void }) {
  const [join, setJoin] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const action = useAction();
  return <main className="entry">
    <div className="cover"><Brand/><div className="cover-title"><div className="gold-rule"/><h1>Legal <br/>workspace</h1></div>
      <div className="archive-art" aria-hidden="true"><i/><i/><i/><i/></div>
    </div>
    <section className="entry-form"><div className="entry-inner">
      <Landmark aria-hidden="true" className="entry-icon"/>
      <h2>{join ? "Accept an invitation" : "Sign in"}</h2>
      <p className="muted">{join ? "Use the invitation code shared by your case partner." : "Open your cases, files, and team workspace."}</p>
      {accepted && <p role="status">Invitation accepted. Sign in with your invited email.</p>}
      <form key={String(join)} onSubmit={e => {
        e.preventDefault();
        const form = new FormData(e.currentTarget);
        void action.run(async () => {
          if (join) {
            await apiFetch("/invitations/accept", jsonRequest("POST", Object.fromEntries(form)));
            setAccepted(true); setJoin(false);
          } else {
            onLogin(await apiFetch<User>("/auth/login", jsonRequest("POST", Object.fromEntries(form))));
          }
        });
      }}>
        {join ? <><label>Invitation code<input name="token" required autoComplete="off"/></label>
          <label>Name for a new account<input name="name" autoComplete="name" maxLength={200}/></label></>
          : <label>Email address<input type="email" name="email" autoComplete="username" placeholder="you@firm.com" required/></label>}
        <label>{join ? "Account password" : "Password"}<input type="password" name="password" autoComplete={join ? "off" : "current-password"} required/></label>
        <Notice error={action.error}/>
        <button className="primary" disabled={action.busy}>{join ? "Accept invitation" : "Sign in"}<ArrowRight/></button>
      </form>
      <button className="text-button" disabled={action.busy} onClick={() => { setJoin(!join); setAccepted(false); }}>{join ? "Back to sign in" : "Use an invitation code"}</button>
    </div></section>
  </main>;
}

function Dashboard({ user, onLogout }: { user: User; onLogout: () => void }) {
  const [selected, setSelected] = useState<number | null>(null);
  const [tab, setTab] = useState<"files" | "team" | "activity">("files");
  const [version, setVersion] = useState(0);
  const cases = useResource<Matter[]>(`/firms/${user.firm_id}/matters`, version);
  const matter = cases.data?.find(item => item.id === selected);
  const logout = useAction();
  const open = (id: number | null) => { setSelected(id); setTab("files"); };
  return <div className="shell"><aside className="rail"><Brand/>
    <nav aria-label="Workspace"><button className={!matter ? "current" : ""} onClick={() => open(null)}><LayoutGrid/> Dashboard</button>
      <p className="eyebrow">My cases</p>
      {cases.data?.map(item => <button key={item.id} className={selected === item.id ? "current" : ""} onClick={() => open(item.id)}><BriefcaseBusiness/>{item.code}</button>)}
    </nav>
    <div className="identity"><strong>{user.name}</strong><small>{user.email}</small>
      <button disabled={logout.busy} onClick={() => void logout.run(async () => { await apiFetch("/auth/logout", { method: "POST" }); onLogout(); })}><LogOut/>Sign out</button><Notice error={logout.error}/></div>
  </aside>
  <main className="desk"><header className="mast"><span><Archive/> Case workspace</span><span>Folio / {matter ? matter.code : "Dashboard"}</span></header>
    <div className="content"><p className="eyebrow">{matter ? matter.code : "Dashboard"}</p><h1>{matter?.name ?? "My cases"}</h1>
      {cases.error && <><Notice error={cases.error}/><button onClick={() => setVersion(v => v+1)}>Retry</button></>}
      {!cases.data && !cases.error && <p role="status">Loading cases…</p>}
      {cases.data && !matter && <><div className="section-line"><span>Case directory</span><span>{cases.data.length} accessible</span></div>
        <div className="case-grid">{cases.data.map(item => <button className="case-card" key={item.id} onClick={() => open(item.id)}>
          <div className="card-top"><BriefcaseBusiness/><span>{item.code}</span></div><h2>{item.name}</h2>
          <div className="card-foot"><span>{roles[item.role]}</span><ArrowRight/></div></button>)}</div>
        {cases.data.length === 0 && <p>You have no case memberships yet.</p>}</>}
      {matter && <div key={matter.id}><div className="tabs"><button aria-pressed={tab === "files"} onClick={() => setTab("files")}><FolderOpen/>Files</button>
        <button aria-pressed={tab === "team"} onClick={() => setTab("team")}><Users/>Team</button>
        <button aria-pressed={tab === "activity"} onClick={() => setTab("activity")}><History/>Activity</button><span>{roles[matter.role]}</span></div>
        {tab === "files" && <FileExplorer matter={matter}/>}
        {tab === "team" && <Team matter={matter} userId={user.id} refreshCases={() => setVersion(v => v+1)}/>}
        {tab === "activity" && <CaseActivity matter={matter}/>}</div>}
    </div>
  </main></div>;
}

export default function Home() {
  const [user, setUser] = useState<User | null>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    apiFetch<User>("/auth/me", { signal: controller.signal }).then(
      value => { if (!controller.signal.aborted) setUser(value); },
      cause => { if (!controller.signal.aborted) {
        if (cause instanceof ApiError && cause.status === 401) setUser(null);
        else setError(message(cause));
      } },
    );
    const ended = () => setUser(null);
    window.addEventListener("workspace-session-ended", ended);
    return () => { controller.abort(); window.removeEventListener("workspace-session-ended", ended); };
  }, []);
  if (user === undefined) return <main className="loading"><Brand/>{error ? <><Notice error={error}/><button onClick={() => location.reload()}>Retry</button></> : <p role="status">Opening workspace…</p>}</main>;
  return user ? <Dashboard key={user.id} user={user} onLogout={() => setUser(null)}/> : <Entry onLogin={setUser}/>;
}
