import { useState } from 'react';
import { ArrowUpRight, Boxes, ChevronLeft, ChevronRight, Clock3, FileText, FolderOpen, Pencil, Play, Plus, Trash2, Upload, Wrench } from 'lucide-react';
import { api, assetUrl, projectPath } from './api';
import CameraPreview from './camera';
import { DemoShelf } from './samples';
import { Alert, Button, Dialog, Empty, Loading, Pill, go, niceDate, useOperation, useRemote } from './ui';
import PlanEditor from './plan-editor';

const projectRoute = id => '/projects/' + id;

function ProjectForm({ project, finish, close }) {
  const { run, busy, error } = useOperation();
  return <Dialog title={project ? 'Project details' : 'Create a project'} onClose={close}>
    <Alert error={error}/>
    <form className="field-stack" onSubmit={event => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      run('save', async () => {
        const data = { name: fields.get('name'), product: fields.get('product'), description: fields.get('description') || null };
        const saved = await api(project ? projectPath(project.id) : '/api/projects', { method: project ? 'PATCH' : 'POST', data });
        finish(saved);
      });
    }}>
      <label>Project name<input autoFocus name="name" maxLength={200} required defaultValue={project?.name} placeholder="e.g. Living room refresh"/></label>
      <label>Furniture name<input name="product" maxLength={200} required defaultValue={project?.product} placeholder="e.g. Oak side table"/></label>
      <label>Description <small>(optional)</small><textarea name="description" rows={3} maxLength={5000} defaultValue={project?.description ?? ''}/></label>
      <div className="button-row"><Button type="submit" busy={busy}>{project ? 'Save details' : 'Create project'}</Button>
        <Button type="button" kind="outline" onClick={close}>Cancel</Button></div>
    </form>
  </Dialog>;
}

export function Dashboard({ tab = 'all', embedded = false }) {
  const remote = useRemote('projects', signal => api('/api/projects', { signal }));
  const [creating, setCreating] = useState(false);
  const projects = (remote.value ?? []).filter(project => tab !== 'completed' || project.status === 'completed');
  const Shell = embedded ? 'section' : 'main';
  return <Shell className="wrap workspace">
    <div className="workspace-header">
      <div><p className="eyebrow"><span className="mini-rule"/> YOUR WORKBENCH</p>
        {embedded ? <h2>Let’s put it together.</h2> : <h1>Let’s put it together.</h1>}<p>Keep your manuals, plans, and assembly sessions in one place.</p></div>
      <Button icon={Plus} onClick={() => setCreating(true)}>New project</Button>
    </div>
    <div className={tab === 'completed' ? 'station-layout all-width' : 'station-layout'}>
    {tab !== 'completed' && <aside id="sample-builds"><DemoShelf/></aside>}
    <div className="station-content">
    <section className="project-library station-module">
      <div className="section-line"><h2>Projects</h2><div className="segmented" aria-label="Project filter">
        <a aria-current={tab !== 'completed' ? 'page' : undefined} href="#/workspace">All projects</a>
        <a aria-current={tab === 'completed' ? 'page' : undefined} href="#/workspace/completed">Completed</a>
      </div></div>
      {remote.loading && <Loading>Loading your projects…</Loading>}
      <Alert error={remote.error} onRetry={remote.reload}/>
      {!remote.loading && !remote.error && !projects.length && <Empty icon={FolderOpen} title={tab === 'completed' ? 'No completed builds yet' : 'No projects yet'}>
        <p>{tab === 'completed' ? 'Finished sessions will appear here.' : 'Create a project to upload your own furniture manual.'}</p>
      </Empty>}
      <div className="project-list">{projects.map(project => <a key={project.id} className="project-row" href={'#' + projectRoute(project.id)}>
        <span className="list-icon"><Boxes size={22}/></span><div><h3>{project.name}</h3><p>{project.product} · Updated {niceDate(project.updated_at)}</p></div>
        {project.latest_session && <span className="row-progress">{project.latest_session.confirmed_steps} / {project.latest_session.total_steps} confirmed</span>}
        <Pill value={project.status}/><ChevronRight size={20}/>
      </a>)}</div>
    </section>
    </div></div>
    {creating && <ProjectForm close={() => setCreating(false)} finish={p => go(projectRoute(p.id))}/>}
  </Shell>;
}

export function SourceViewer({ id, documents, analysis }) {
  const [selected, setSelected] = useState('');
  const [pageIndex, setPageIndex] = useState(0);
  if (!documents?.length) return <Empty icon={FileText} title="No processed pages"><p>Process an uploaded file to view its text and diagrams.</p></Empty>;
  const doc = documents.find(item => item.file_id === selected) ?? documents[0];
  const index = Math.min(pageIndex, doc.pages.length - 1);
  const page = doc.pages[index];
  const notes = analysis?.visual_interpretations?.filter(note => note.file_id === doc.file_id && note.page === page.page) ?? [];
  return <div className="source-viewer">
    <div className="source-toolbar">
      <select aria-label="Source file" value={doc.file_id} onChange={e => { setSelected(e.target.value); setPageIndex(0); }}>
        {documents.map(item => <option value={item.file_id} key={item.file_id}>{item.filename}</option>)}
      </select>
      <div className="pager"><button className="icon-button" aria-label="Previous page" disabled={index === 0} onClick={() => setPageIndex(index - 1)}><ChevronLeft size={20}/></button>
        <span>Page {page.page} / {doc.pages.length}</span>
        <button className="icon-button" aria-label="Next page" disabled={index + 1 >= doc.pages.length} onClick={() => setPageIndex(index + 1)}><ChevronRight size={20}/></button></div>
    </div>
    <div className="source-contents">
      <div className="source-image">{page.diagrams.map((diagram, i) => <a key={diagram.id} href={assetUrl(id, diagram.id)} target="_blank" rel="noreferrer">
        <img loading="lazy" src={assetUrl(id, diagram.id)} alt={i === 0 ? 'Manual page ' + page.page : 'Embedded diagram on page ' + page.page}/></a>)}</div>
      <div className="source-text">
        <h4>PDF text</h4><p>{page.pdf_text || 'No embedded text on this page.'}</p>
        <h4>OCR text</h4><p>{page.ocr_text || 'OCR status: ' + page.ocr_status.replaceAll('_', ' ')}</p>
        {notes.map(note => <div key={note.model}><h4>Vision interpretation · {note.model}</h4><p>{note.interpretation}</p></div>)}
        {page.warnings.map(message => <p key={message} className="muted">{message}</p>)}
      </div>
    </div>
  </div>;
}

const analysisLabel = status => ({
  not_configured: 'Local model not configured', unavailable: 'Local model unavailable',
  invalid_output: 'Model output could not be used', completed: 'AI draft created',
  not_requested: 'Document processing only', plan_exists: 'Existing plan preserved',
}[status] ?? status);

function ManualPanel({ project, content, onChange }) {
  const [files, setFiles] = useState([]);
  const [dragging, setDragging] = useState(false);
  const [deleteFile, setDeleteFile] = useState(null);
  const [replacePlan, setReplacePlan] = useState(false);
  const [analysis, setAnalysis] = useState(null);
  const { run, busy, error } = useOperation();
  const id = project.id;
  const pick = list => setFiles(Array.from(list));
  const upload = e => {
    e.preventDefault();
    const form = e.currentTarget;
    run('upload', async () => {
      const data = new FormData();
      files.forEach(file => data.append('files', file));
      await api(projectPath(id) + '/files', { method: 'POST', data });
      form.reset();
      setFiles([]);
      setAnalysis(null);
      onChange();
    });
  };
  const process = (generate, replace = false) => run(generate ? 'generate' : 'process', async () => {
    const result = await api(projectPath(id) + '/process', { method: 'POST', data: { generate_plan: generate, replace_plan: replace } });
    setReplacePlan(false);
    setAnalysis(result.analysis);
    onChange();
  });
  const detail = analysis ?? content?.analysis;

  return <section className="panel-section">
    <div className="section-line"><div><h2>Manuals</h2><p>Upload the PDF or photos in the order you want to review them.</p></div></div>
    <Alert error={error}/>
    <form className={'dropzone ' + (dragging ? 'dragging' : '')} onSubmit={upload}
      onDragOver={e => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)}
      onDrop={e => { e.preventDefault(); setDragging(false); pick(e.dataTransfer.files); }}>
      <Upload size={26}/><div><label className="upload-label">Choose manuals<input aria-label="Choose manuals" type="file" multiple
        accept=".pdf,.png,.jpg,.jpeg" onChange={e => pick(e.target.files)}/></label>
        <p>{files.length ? files.map(file => file.name).join(', ') : 'Drop files here · PDF, PNG, or JPEG · up to 20 MB each'}</p></div>
      <Button type="submit" disabled={files.length === 0 || !!busy} busy={busy === 'upload'}>Upload {files.length || ''}</Button>
    </form>
    <div className="file-list">{project.files.map(file => <div className="file-row" key={file.id}>
      <FileText size={22}/><div><strong>{file.filename}</strong><p>{Math.max(1, Math.round(file.size / 1024))} KB</p></div>
      <Pill value={file.processed ? 'approved' : 'pending'}>{file.processed ? 'Processed' : 'Uploaded'}</Pill>
      <a className="icon-button" href={projectPath(id) + '/files/' + file.id + '/download'} aria-label={'Download ' + file.filename}><ArrowUpRight size={19}/></a>
      <button className="icon-button" disabled={!!busy} onClick={() => setDeleteFile(file)} aria-label={'Delete ' + file.filename}><Trash2 size={18}/></button>
    </div>)}</div>
    {project.files.length > 0 && <div className="button-row manual-actions">
      <Button onClick={() => process(false)} disabled={!!busy} busy={busy === 'process'}>Extract pages</Button>
      <Button kind="outline" onClick={() => project.plan.plan ? setReplacePlan(true) : process(true)} disabled={!!busy} busy={busy === 'generate'}>{project.plan.plan ? 'Replace with AI draft' : 'Generate AI draft'}</Button>
    </div>}
    {(busy === 'process' || busy === 'generate') && <p className="muted" role="status">Processing your manual. Scanned pages and local models can take a while.</p>}
    {detail && <div className="notice" role="status"><div><strong>{analysisLabel(detail.status)}</strong>
      {detail.message && <p>{detail.message}</p>}{detail.warnings?.map(message => <p key={message}>{message}</p>)}
      {(detail.status === 'not_configured' || detail.status === 'unavailable' || detail.status === 'invalid_output') && <a href={'#' + projectRoute(id) + '/plan'}>Write or edit a plan manually</a>}</div></div>}
    <SourceViewer id={id} documents={content?.documents} analysis={content?.analysis}/>
    {replacePlan && <Dialog title="Replace the current plan?" onClose={() => setReplacePlan(false)}>
      <p>A successful extraction replaces the project plan. Existing sessions keep their original plans.</p>
      <Alert error={error}/>
      <Button busy={busy === 'generate'} onClick={() => process(true, true)}>Generate replacement</Button>
    </Dialog>}
    {deleteFile && <Dialog title="Delete this manual?" onClose={() => setDeleteFile(null)}>
      <p>{deleteFile.filename} and its extracted pages will be removed.</p><Alert error={error}/>
      <Button kind="danger" busy={busy === 'delete'} onClick={() => run('delete', async () => {
        await api(projectPath(id) + '/files/' + deleteFile.id, { method: 'DELETE' });
        setDeleteFile(null); setAnalysis(null); onChange();
      })}>Delete manual</Button>
    </Dialog>}
  </section>;
}

function Sessions({ project }) {
  const remote = useRemote(project.id, signal => api(projectPath(project.id) + '/sessions', { signal }));
  return <section className="panel-section"><div className="section-line"><div><h2>Session history</h2><p>Open a saved build to continue or review its event log.</p></div></div>
    {remote.loading && <Loading/>}<Alert error={remote.error} onRetry={remote.reload}/>
    {remote.value?.length === 0 && <Empty icon={Clock3} title="No sessions yet"><p>Approve a plan and start a build to create a session.</p></Empty>}
    <div className="project-list">{remote.value?.map(session => <a className="project-row" key={session.session_id}
      href={'#/assembly/' + session.session_id + '?project=' + project.id}>
      <span className="list-icon"><Clock3 size={20}/></span>
      <div><h3>{niceDate(session.updated_at)}</h3><p>{session.confirmed_steps} confirmed · {session.skipped_steps} skipped · {session.total_steps} total</p></div>
      <Pill value={session.status}/><ChevronRight size={20}/>
    </a>)}</div>
  </section>;
}

export function ProjectView({ id, tab = 'manuals' }) {
  const remote = useRemote(id, signal => api(projectPath(id), { signal }));
  const content = useRemote(id, signal => api(projectPath(id) + '/content', { signal }));
  const [dialog, setDialog] = useState('');
  const { run, busy, error } = useOperation();
  const project = remote.value;
  if (!project) return <main className="wrap workspace">
    <a className="back-link" href="#/workspace"><ChevronLeft size={18}/> Projects</a>
    {remote.loading && <Loading>Loading the project…</Loading>}<Alert error={remote.error} onRetry={remote.reload}/>
  </main>;
  const refresh = () => { remote.reload(); content.reload(); };
  const start = () => run('start', async () => {
    const { state } = await api(projectPath(id) + '/sessions', { method: 'POST', data: { manual_only: true } });
    go('/assembly/' + state.session_id + '?project=' + id);
  });
  return <main className="wrap workspace">
    <a className="back-link" href="#/workspace"><ChevronLeft size={18}/> Projects</a>
    <div className="workspace-header compact">
      <div><p className="eyebrow"><span className="mini-rule"/> {project.product}</p><h1>{project.name}</h1>
        <div className="button-row"><Pill value={project.status}/>{project.description && <p>{project.description}</p>}</div>
      </div>
      <div className="button-row">
        <Button kind="outline" icon={Pencil} onClick={() => setDialog('edit')}>Edit project</Button>
        {project.latest_session && <a className="button outline" href={'#/assembly/' + project.latest_session.session_id + '?project=' + id}><Play size={17}/>{project.status === 'completed' ? 'View latest session' : 'Resume session'}</a>}
        {project.plan_status === 'approved' && <Button icon={Wrench} busy={busy === 'start'} onClick={start}>Start guided build</Button>}
      </div>
    </div>
    <Alert error={error}/><Alert error={content.error} onRetry={content.reload}/>
    <nav className="tabs" aria-label="Project sections">
      {[['manuals', 'Manuals'], ['plan', 'Assembly plan'], ['sessions', 'Session history']].map(([key, title]) =>
        <a key={key} aria-current={tab === key ? 'page' : undefined} href={'#' + projectRoute(id) + '/' + key}>{title}</a>)}
    </nav>
    {tab === 'manuals' && <div className="project-station">
      <ManualPanel project={project} content={content.value} onChange={refresh}/>
      <aside>
        <CameraPreview/>
        <section className="station-module guide-entry">
          <h3>Assembly guide</h3>
          <p className="muted">{project.latest_session
            ? project.latest_session.confirmed_steps + ' of ' + project.latest_session.total_steps + ' steps confirmed.'
            : 'Review and approve your plan before starting a guided build.'}</p>
          <a className="button outline" href={'#' + projectRoute(id) + '/plan'}>Open assembly plan</a>
        </section>
      </aside>
    </div>}
    {tab === 'plan' && <PlanEditor key={id + '-' + project.plan.revision} project={project}
      documents={content.value?.documents ?? []} onSaved={plan => remote.setValue({ ...project, plan, plan_status: plan.status })} onReload={refresh}/>}
    {tab === 'sessions' && <Sessions project={project}/>}
    <div className="project-footer"><Button kind="ghost" icon={Trash2} onClick={() => setDialog('delete')}>Delete project</Button></div>
    {dialog === 'edit' && <ProjectForm project={project} close={() => setDialog('')} finish={() => { setDialog(''); refresh(); }}/>}
    {dialog === 'delete' && <Dialog title="Delete this project?" onClose={() => setDialog('')}>
      <p>This removes {project.name}, its manuals, and its linked sessions.</p><Alert error={error}/>
      <Button kind="danger" busy={busy === 'delete'} onClick={() => run('delete', async () => {
        await api(projectPath(id), { method: 'DELETE' }); go('/workspace');
      })}>Delete project</Button>
    </Dialog>}
  </main>;
}
