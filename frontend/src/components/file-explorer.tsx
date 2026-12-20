import { useState } from "react";
import { ChevronRight, Download, ExternalLink, FileText, Folder as FolderIcon, FolderPlus, Pencil, Search, Upload, X } from "lucide-react";
import { apiFetch, jsonRequest } from "@/lib/api";
import { Notice, useAction, useResource, type CaseFile, type Folder, type Matter, type Source } from "./workspace-data";

const DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

type Target = { kind: "folder" | "file"; id: number; name: string; parent: number | null };
type Panel = { kind: "upload" | "folder" } | { kind: "edit"; target: Target } | { kind: "sources"; file: CaseFile };

function ancestry(folders: Folder[], id: number | null) {
  const chain: Folder[] = [];
  let folder = folders.find(item => item.id === id);
  while (folder && !chain.some(item => item.id === folder!.id)) {
    chain.unshift(folder);
    const parent: number | null = folder.parent_id;
    folder = folders.find(item => item.id === parent);
  }
  return chain;
}

function UploadForm({ path, folder, done, label }: { path: `/${string}`; folder?: number | null; done: () => void; label: string }) {
  const action = useAction();
  return <form className="inline-form" onSubmit={e => {
    e.preventDefault(); const form = e.currentTarget; const data = new FormData(form);
    void action.run(async () => {
      const file = data.get("file");
      if (!(file instanceof File) || !file.size || !/\.(pdf|docx)$/i.test(file.name)) throw new Error("Choose a non-empty PDF or DOCX file.");
      if (file.size > 10 * 1024 * 1024) throw new Error("Choose a file no larger than 10 MiB.");
      if (folder != null) data.set("folder_id", String(folder));
      await apiFetch(path, { method: "POST", body: data }); form.reset(); done();
    });
  }}><label>PDF or DOCX · up to 10 MiB<input type="file" name="file" accept=".docx,.pdf" required/></label>
    <button className="primary" disabled={action.busy}><Upload/>{action.busy ? "Uploading…" : label}</button><Notice error={action.error}/></form>;
}

function Sources({ file, editable }: { file: CaseFile; editable: boolean }) {
  const [version, setVersion] = useState(0);
  const path = `/documents/${file.id}/sources` as const;
  const sources = useResource<Source[]>(path, version);
  return <><h3>{file.title}</h3><p className="muted">Source versions</p><Notice error={sources.error}/>
    {sources.error && <button onClick={() => setVersion(v=>v+1)}>Retry</button>}
    {!sources.data && !sources.error && <p role="status">Loading versions…</p>}
    {sources.data?.length === 0 && <p>No source versions yet.</p>}
    {sources.data?.some(source => source.media_type === DOCX_TYPE) &&
      <a className="button-link" href={`/editor?document=${file.id}`} target="_blank" rel="noopener noreferrer"><FileText/>Open draft editor</a>}
    <ul>{sources.data?.slice().reverse().map(source => <li key={source.version} className="source"><span><strong>v{source.version}</strong> {source.original_filename} <small>({Math.ceil(source.byte_size/1024)} KB)</small></span>
      <div className="tools">
        <a href={`${path}/${source.version}/preview`} target="_blank" rel="noopener noreferrer"><ExternalLink/>Preview</a>
      <a href={`${path}/${source.version}/download`} download><Download/>Download</a></div></li>)}</ul>
    {editable && <UploadForm path={path} done={() => setVersion(v=>v+1)} label="Upload new version"/>}</>;
}

function EditItem({ target, folders, done }: { target: Target; folders: Folder[]; done: () => void }) {
  const action = useAction();
  const isFolder = target.kind === "folder";
  return <><h3>Edit {target.kind}</h3><form className="inline-form" onSubmit={e => {
    e.preventDefault(); const data = new FormData(e.currentTarget);
    const parent = data.get("parent") ? Number(data.get("parent")) : null;
    void action.run(async () => {
      await apiFetch(`/${isFolder ? "folders" : "documents"}/${target.id}`, jsonRequest("PATCH", isFolder
        ? { name: data.get("name"), parent_id: parent } : { title: data.get("name"), folder_id: parent }));
      done();
    });
  }}><label>Name<input name="name" defaultValue={target.name} required maxLength={255}/></label>
    <label>Location<select name="parent" defaultValue={target.parent ?? ""}><option value="">Case root</option>
      {folders.map(folder => { const chain = ancestry(folders, folder.id);
        if (isFolder && chain.some(item => item.id === target.id)) return null;
        return <option key={folder.id} value={folder.id}>{chain.map(item => item.name).join(" / ")}</option>;
      })}</select></label><button className="primary" disabled={action.busy}>Save changes</button><Notice error={action.error}/></form></>;
}

export function FileExplorer({ matter }: { matter: Matter }) {
  const path = `/matters/${matter.id}` as const;
  const editable = matter.role === "partner" || matter.role === "editor";
  const [folder, setFolder] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [version, setVersion] = useState(0);
  const [panel, setPanel] = useState<Panel | null>(null);
  const [notice, setNotice] = useState("");
  const create = useAction();
  const folders = useResource<Folder[]>(`${path}/folders`, version);
  const search = query.trim();
  const filter = search ? `q=${encodeURIComponent(search)}` : folder === null ? "root_only=true" : `folder_id=${folder}`;
  const files = useResource<CaseFile[]>(`${path}/documents?${filter}`, version);
  const all = folders.data ?? [];
  const children = search ? [] : all.filter(item => item.parent_id === folder);
  const openFolder = (id: number | null) => { setFolder(id); setQuery(""); setPanel(null); setNotice(""); };
  const done = (text: string) => { setVersion(v=>v+1); setPanel(null); setNotice(text); };
  const edit = (target: Target) => editable && <button className="icon-button" aria-label={`Edit ${target.name}`} onClick={() => setPanel({ kind: "edit", target })}><Pencil/></button>;
  return <section><div className="files-toolbar"><label className="search"><Search/><input value={query} type="search" aria-label="Search files in this case" placeholder="Search files in this case" onChange={e => { setQuery(e.target.value); setPanel(null); }}/></label>
    {editable && <div className="tools"><button onClick={() => setPanel({ kind: "folder" })}><FolderPlus/>New folder</button>
      <button className="primary" onClick={() => setPanel({ kind: "upload" })}><Upload/>Upload file</button></div>}</div>
    <nav className="crumbs" aria-label="Folder path"><button onClick={() => openFolder(null)}>Case root</button>
      {ancestry(all, folder).map(item => <span key={item.id}><ChevronRight/><button onClick={() => openFolder(item.id)}>{item.name}</button></span>)}</nav>
    {panel && <div className="panel" key={panel.kind === "edit" ? `edit-${panel.target.kind}-${panel.target.id}` : panel.kind === "sources" ? `source-${panel.file.id}` : panel.kind}>
      <button className="close icon-button" aria-label="Close details" onClick={() => setPanel(null)}><X/></button>
      {panel.kind === "upload" && <><h3>Upload to {all.find(f=>f.id===folder)?.name ?? "case root"}</h3>
        <UploadForm path={`${path}/documents`} folder={folder} label="Upload" done={() => done("File uploaded.")}/></>}
      {panel.kind === "sources" && <Sources file={panel.file} editable={editable}/>}
      {panel.kind === "edit" && <EditItem target={panel.target} folders={all} done={() => done("Changes saved.")}/>}
      {panel.kind === "folder" && <><h3>New folder in {all.find(f=>f.id===folder)?.name ?? "case root"}</h3><form className="inline-form" onSubmit={e => {
        e.preventDefault(); const name = new FormData(e.currentTarget).get("name");
        void create.run(async () => { await apiFetch(`${path}/folders`, jsonRequest("POST", {name, parent_id: folder})); done("Folder created."); });
      }}><label>Folder name<input name="name" maxLength={255} required/></label><button className="primary" disabled={create.busy}>Create folder</button><Notice error={create.error}/></form></>}
    </div>}
    {notice && <p role="status">{notice}</p>}
    <div className="section-line"><span>{search ? "Search results in this case" : "Folders & files"}</span>
      <span>{files.data && folders.data ? `${children.length + files.data.length} items` : "…"}</span></div>
    <Notice error={folders.error || files.error}/>{(folders.error || files.error) && <button onClick={() => setVersion(v=>v+1)}>Retry</button>}
    {(!folders.data || !files.data) && !folders.error && !files.error && <p role="status">Loading files…</p>}
    {folders.data && files.data && <ul className="rows">
      {children.map(item => <li key={`d${item.id}`}><button className="row-link" onClick={() => openFolder(item.id)}><FolderIcon className="folder-icon"/>{item.name}</button>
        {edit({kind:"folder",id:item.id,name:item.name,parent:item.parent_id})}</li>)}
      {files.data.map(file => <li key={`f${file.id}`}><button className="row-link" onClick={() => setPanel({kind:"sources",file})}><FileText/>
        <span>{file.title}{search && <small>{ancestry(all, file.folder_id).map(f=>f.name).join(" / ") || "Case root"}</small>}</span></button>
        {edit({kind:"file",id:file.id,name:file.title,parent:file.folder_id})}</li>)}
      {children.length + files.data.length === 0 && <li className="empty">{search ? "No files match this search." : "This folder is empty."}</li>}</ul>}
  </section>;
}
