import { useEffect, useState } from 'react';
import { ArrowDown, ArrowUp, Check, ClipboardList, FileText, Plus, Save, Trash2 } from 'lucide-react';
import { api, assetUrl, projectPath } from './api';
import { Alert, Button, Empty, Pill, useOperation, useRemote } from './ui';

const variants = { parts: 'Parts', hardware: 'Hardware', tools: 'Tools' };
const emptyPlan = project => ({ plan_id: project.id, product: project.product, steps: [], parts: [], hardware: [], tools: [], warnings: [], source_refs: [], uncertainty: [] });
const blankStep = id => ({ step_id: id, instruction: '', orientation: '', parts: [], hardware: [], tools: [], prerequisites: [],
  warnings: [], expected_actions: [], source_pages: [], source_refs: [], uncertainty: [], repeat_count: 1, actions_ordered: true });
const textLines = value => value.split('\n').map(line => line.trim()).filter(Boolean);

function Uncertainties({ value = [], onChange }) {
  if (value.length === 0) return null;
  return <ul className="uncertainties">{value.map((item, index) => <li key={index}>
    <Pill value={item.severity}/><div><strong>{item.field}</strong><p>{item.reason}</p></div>
    <Button kind="outline" onClick={() => onChange(value.filter((_, position) => position !== index))}>Mark resolved</Button>
  </li>)}</ul>;
}

function Sources({ refs = [], projectId, documents, onChange }) {
  const [key, setKey] = useState('');
  const options = documents.flatMap(doc => doc.pages.map(page => ({
    value: doc.file_id + ':' + page.page, file: doc, page,
  })));
  function add() {
    const option = options.find(item => item.value === key);
    if (!option || refs.some(ref => key === ref.file_id + ':' + ref.page)) return;
    onChange([...refs, { file_id: option.file.file_id, page: option.page.page, diagram_id: option.page.diagrams[0]?.id ?? null }]);
    setKey('');
  }
  return <div className="source-reference">
    {refs.map((ref, index) => {
      const doc = documents.find(item => item.file_id === ref.file_id);
      const text = (doc?.filename ?? 'Manual') + ' · page ' + ref.page;
      return <div className="reference-chip" key={index}>
        {ref.diagram_id ? <a href={assetUrl(projectId, ref.diagram_id)} target="_blank" rel="noreferrer">{text}</a> : <span>{text}</span>}
        <button className="icon-button" aria-label={'Remove reference to ' + text} onClick={() => onChange(refs.filter((_, i) => i !== index))}><Trash2 size={15}/></button>
      </div>;
    })}
    {options.length > 0 && <div className="inline-field">
      <select aria-label="Manual page reference" value={key} onChange={e => setKey(e.target.value)}>
        <option value="">Choose a page…</option>
        {options.map(({ value, file, page }) => <option key={value} value={value}>{file.filename} · {page.page}</option>)}
      </select>
      <Button kind="outline" disabled={!key || refs.some(ref => key === ref.file_id + ':' + ref.page)} onClick={add}>Add reference</Button>
    </div>}
  </div>;
}

function ComponentEditor({ kind, entries, onChange, projectId, documents }) {
  const isTool = kind === 'tools';
  return <div className="inventory">
    <div className="section-line"><h3>{variants[kind]}</h3><Button kind="outline" icon={Plus} onClick={() => onChange([
      ...entries, isTool ? { name: '', required: true } : { id: '', name: '', quantity: null },
    ])}>Add {isTool ? 'tool' : kind === 'parts' ? 'part' : 'hardware'}</Button></div>
    {entries.length === 0 && <p className="muted">No {variants[kind].toLowerCase()} listed.</p>}
    {entries.map((item, index) => {
      const edit = patch => onChange(entries.map((row, i) => i === index ? { ...row, ...patch } : row));
      return <div className="inventory-entry" key={index}>
        <div className="inventory-row">
          {!isTool && <label>ID<input value={item.id} onChange={e => edit({ id: e.target.value })}/></label>}
          <label>Name<input value={item.name} onChange={e => edit({ name: e.target.value })}/></label>
          {!isTool && <label>Quantity<input type="number" min="1" value={item.quantity ?? ''} onChange={e => edit({ quantity: e.target.value ? Number(e.target.value) : null })}/></label>}
          {isTool && <label className="check-label"><input type="checkbox" checked={item.required} onChange={e => edit({ required: e.target.checked })}/> Required</label>}
          <button className="icon-button" aria-label={'Remove ' + (item.name || variants[kind].toLowerCase())} onClick={() => onChange(entries.filter((_, i) => i !== index))}><Trash2 size={18}/></button>
        </div>
        {kind === 'parts' && <label>Part description <small>(optional)</small><input value={item.description ?? ''} onChange={e => edit({ description: e.target.value })}/></label>}
        <Uncertainties value={item.uncertainty} onChange={uncertainty => edit({ uncertainty })}/>
        <Sources refs={item.source_refs} projectId={projectId} documents={documents} onChange={source_refs => edit({ source_refs })}/>
      </div>;
    })}
  </div>;
}

function StepEditor({ step, index, draft, verbs, projectId, documents, onChange, move, remove }) {
  const actionUpdate = (i, patch) => onChange({ expected_actions: step.expected_actions.map((action, position) => position === i ? { ...action, ...patch } : action) });
  function moveAction(i, offset) {
    const actions = [...step.expected_actions];
    [actions[i], actions[i + offset]] = [actions[i + offset], actions[i]];
    onChange({ expected_actions: actions });
  }
  const keys = { parts: draft.parts.map(item => item.id), hardware: draft.hardware.map(item => item.id), tools: draft.tools.map(item => item.name) };
  return <article className="step-editor">
    <div className="section-line"><h3>Step {index + 1} <small>· ID {step.step_id}</small></h3>
      <div className="button-row">
        <button className="icon-button" aria-label={'Move step ' + (index + 1) + ' up'} disabled={index === 0} onClick={() => move(-1)}><ArrowUp size={18}/></button>
        <button className="icon-button" aria-label={'Move step ' + (index + 1) + ' down'} disabled={index === draft.steps.length - 1} onClick={() => move(1)}><ArrowDown size={18}/></button>
        <button className="icon-button" aria-label={'Remove step ' + (index + 1)} onClick={remove}><Trash2 size={18}/></button>
      </div>
    </div>
    <div className="field-stack">
      <label>Instruction<textarea rows={3} value={step.instruction} onChange={e => onChange({ instruction: e.target.value })}/></label>
      <div className="field-grid">
        <label>Orientation<input value={step.orientation ?? ''} onChange={e => onChange({ orientation: e.target.value })}/></label>
        <label>Repeat count<input type="number" min="1" value={step.repeat_count ?? 1} onChange={e => onChange({ repeat_count: Number(e.target.value) })}/></label>
      </div>
      <label>Warnings <small>(one per line)</small><textarea rows={2} defaultValue={step.warnings?.join('\n') ?? ''}
        onChange={e => onChange({ warnings: textLines(e.target.value) })}/></label>
      <details className="editor-details" open={undefined}>
        <summary>Parts, tools, dependencies, and expected actions</summary>
        <div className="field-grid detail-grid">
          {Object.entries(keys).map(([field, values]) => <label key={field}>{variants[field]}
            <select multiple value={step[field]} onChange={e => onChange({ [field]: Array.from(e.target.selectedOptions, option => option.value) })}>
              {[...new Set([...values, ...step[field]])].filter(Boolean).map(name => <option key={name}>{name}</option>)}
            </select>
          </label>)}
          <label>Prerequisites
            <select multiple value={step.prerequisites.map(String)} onChange={e => onChange({ prerequisites: Array.from(e.target.selectedOptions, option => Number(option.value)) })}>
              {draft.steps.filter(item => item.step_id !== step.step_id).map(item =>
                <option key={item.step_id} value={item.step_id}>ID {item.step_id} · {item.instruction || 'Untitled'}</option>)}
            </select>
          </label>
          <label>Parallel step group <small>(optional)</small><input value={step.order_group ?? ''} onChange={e => onChange({ order_group: e.target.value || null })}/></label>
        </div>
        <div className="section-line"><label className="check-label"><input type="checkbox" checked={step.actions_ordered}
          onChange={e => onChange({ actions_ordered: e.target.checked })}/> Actions must happen in order</label>
          <Button kind="outline" icon={Plus} disabled={!verbs.length} onClick={() => onChange({
            expected_actions: [...step.expected_actions, { verb: verbs[0], optional: false, min_occurrences: 1, alternatives: [] }],
          })}>Add action</Button>
        </div>
        {step.expected_actions.map((action, i) => <div className="action-editor" key={i}>
          <label>Action<select value={action.verb} onChange={e => actionUpdate(i, { verb: e.target.value })}>
            {[...new Set([action.verb, ...verbs])].map(verb => <option key={verb}>{verb}</option>)}
          </select></label>
          <label>Occurrences<input type="number" min="1" value={action.min_occurrences ?? 1}
            onChange={e => actionUpdate(i, { min_occurrences: Number(e.target.value) })}/></label>
          <label>Alternatives<select multiple value={action.alternatives ?? []} onChange={e => actionUpdate(i, {
            alternatives: Array.from(e.target.selectedOptions, option => option.value),
          })}>{verbs.filter(verb => verb !== action.verb).map(verb => <option key={verb}>{verb}</option>)}</select></label>
          <label className="check-label"><input type="checkbox" checked={action.optional} onChange={e => actionUpdate(i, { optional: e.target.checked })}/> Optional</label>
          <div className="button-row">
            <button className="icon-button" aria-label="Move action up" disabled={i === 0} onClick={() => moveAction(i, -1)}><ArrowUp size={16}/></button>
            <button className="icon-button" aria-label="Move action down" disabled={i === step.expected_actions.length - 1} onClick={() => moveAction(i, 1)}><ArrowDown size={16}/></button>
            <button className="icon-button" aria-label="Remove expected action" onClick={() => onChange({ expected_actions: step.expected_actions.filter((_, j) => i !== j) })}><Trash2 size={16}/></button>
          </div>
        </div>)}
      </details>
      <Uncertainties value={step.uncertainty} onChange={uncertainty => onChange({ uncertainty })}/>
      <Sources refs={step.source_refs} projectId={projectId} documents={documents} onChange={source_refs => onChange({
        source_refs, source_pages: [...new Set(source_refs.map(ref => ref.page))],
      })}/>
      <label className="check-label"><input type="checkbox" checked={step.user_verified ?? false}
        onChange={e => onChange({ user_verified: e.target.checked })}/> I checked this step against the manual</label>
    </div>
  </article>;
}

export default function PlanEditor({ project, documents, onSaved, onReload }) {
  const view = project.plan;
  const storageKey = 'prakriya.draft.' + project.id + '.' + view.revision;
  const [localDraft] = useState(() => {
    try { return JSON.parse(sessionStorage.getItem(storageKey)); }
    catch { return null; }
  });
  const [draft, setDraft] = useState(localDraft ?? view.plan ?? emptyPlan(project));
  const [dirty, setDirty] = useState(Boolean(localDraft));
  useEffect(() => {
    try {
      if (dirty) sessionStorage.setItem(storageKey, JSON.stringify(draft));
      else sessionStorage.removeItem(storageKey);
    } catch { /* The draft remains editable when browser storage is unavailable. */ }
  }, [draft, dirty, storageKey]);
  const [inventory, setInventory] = useState(false);
  const verbs = useRemote('vocab', signal => api('/api/vocab', { signal }));
  const { run, busy, error } = useOperation();
  function edit(patch) { setDraft(current => ({ ...current, ...patch })); setDirty(true); }
  const editStep = (index, patch) => edit({ steps: draft.steps.map((step, i) => i === index ? { ...step, ...patch } : step) });
  function move(index, offset) {
    const steps = [...draft.steps];
    [steps[index], steps[index + offset]] = [steps[index + offset], steps[index]];
    edit({ steps });
  }
  function remove(id) {
    if (draft.steps.some(step => step.prerequisites.includes(id)) &&
        !window.confirm('This also removes the dependency from other steps. Continue?')) return;
    edit({ steps: draft.steps.filter(step => step.step_id !== id).map(step => ({
      ...step, prerequisites: step.prerequisites.filter(prerequisite => prerequisite !== id),
    })) });
  }
  function send(action) {
    return run(action, async () => {
      const base = projectPath(project.id) + '/plan';
      const updated = await api(base + (action === 'save' ? '' : '/' + action) + '?revision=' + view.revision,
        action === 'save' ? { method: 'PUT', data: draft } : { method: 'POST' });
      try { sessionStorage.removeItem(storageKey); } catch { /* Already saved on the server. */ }
      setDirty(false); onSaved(updated);
    });
  }
  const blocking = view.issues.some(issue => issue.severity === 'blocking');
  const add = () => edit({ steps: [...draft.steps, blankStep(Math.max(0, ...draft.steps.map(step => step.step_id)) + 1)] });
  return <section className="panel-section">
    <div className="section-line"><div><h2>Assembly plan</h2><p>Edit the draft, check its sources, and approve it for assembly.</p></div><Pill value={view.status}/></div>
    <Alert error={error}/><Alert error={verbs.error} onRetry={verbs.reload}/>
    {error?.code === 'revision_conflict' && <Button kind="outline" onClick={onReload}>Reload saved version</Button>}
    {view.issues.length > 0 && <details className="issues" open={blocking}>
      <summary>{view.issues.length} validation {view.issues.length === 1 ? 'issue' : 'issues'}</summary>
      <ul>{view.issues.map((issue, i) => <li key={i}><Pill value={issue.severity}/><span>{issue.message}</span></li>)}</ul>
    </details>}
    <div className="editor-top">
      <label>Plan product name<input value={draft.product} onChange={e => edit({ product: e.target.value })}/></label>
      <Button kind="outline" icon={ClipboardList} onClick={() => setInventory(!inventory)} aria-expanded={inventory}>Parts, hardware & tools</Button>
    </div>
    {inventory && <div className="inventory-panel">
      {Object.keys(variants).map(kind => <ComponentEditor key={kind} kind={kind} entries={draft[kind]} projectId={project.id}
        documents={documents} onChange={value => edit({ [kind]: value })}/>)}
      <label>Plan warnings <small>(one per line)</small><textarea rows={3} defaultValue={draft.warnings.join('\n')} onChange={e => edit({ warnings: textLines(e.target.value) })}/></label>
      <Sources refs={draft.source_refs} documents={documents} projectId={project.id} onChange={source_refs => edit({ source_refs })}/>
    </div>}
    <Uncertainties value={draft.uncertainty} onChange={uncertainty => edit({ uncertainty })}/>
    {draft.steps.length === 0 && <Empty icon={FileText} title="Start with a step"><p>Write your own instructions or generate a draft from the Manuals tab.</p></Empty>}
    <div className="steps-editor">{draft.steps.map((step, index) => <StepEditor key={step.step_id} step={step} index={index} draft={draft}
      verbs={verbs.value?.model_verbs?.filter(verb => verb !== 'none' && verb !== 'other') ?? []} projectId={project.id}
      documents={documents} onChange={patch => editStep(index, patch)} move={offset => move(index, offset)} remove={() => remove(step.step_id)}/>)}</div>
    <Button kind="outline" icon={Plus} onClick={add}>Add step</Button>
    <div className="editor-actions">
      <p role="status">{dirty ? 'Unsaved edits' : view.status === 'approved' ? 'Approved for assembly' : 'Draft and review changes are saved to this project.'}</p>
      <div className="button-row">
        <Button kind="outline" icon={Save} disabled={!dirty || !!busy} busy={busy === 'save'} onClick={() => send('save')}>Save draft</Button>
        {view.status === 'draft' && <Button disabled={dirty || !!busy} busy={busy === 'review'} onClick={() => send('review')}>Mark reviewed</Button>}
        {view.status === 'reviewed' && <Button icon={Check} disabled={dirty || blocking || !!busy} busy={busy === 'approve'} onClick={() => send('approve')}>Approve plan</Button>}
      </div>
    </div>
  </section>;
}
