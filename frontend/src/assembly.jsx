import { useState } from 'react';
import { AlertTriangle, Check, ChevronLeft, CircleHelp, ClipboardList, History, Pause, Play, RotateCcw, SkipForward, Undo2 } from 'lucide-react';
import { api, assetUrl, sessionPath } from './api';
import { demos, sampleObservations } from './demos';
import { Alert, Button, Dialog, Loading, Pill, statusLabel, useOperation, useRemote } from './ui';
import VoicePanel from './voice';
import CameraPreview from './camera';
import { DemoShelf } from './samples';
import { answerStep, voiceIntent } from './voice-intents';

function HistoryLog({ id, version }) {
  const remote = useRemote(id + ':' + version, signal => api(sessionPath(id) + '/events', { signal }));
  return <section className="history-log" aria-label="Session event history">
    <h3>Session events</h3>
    {remote.loading && <Loading/>}<Alert error={remote.error} onRetry={remote.reload}/>
    {remote.value?.events.length === 0 && <p className="muted">There are no events for this session yet.</p>}
    {remote.value?.events.slice().reverse().map(event => <div className="event-row" key={event.seq}>
      <span>{event.t === null ? '—' : event.t.toFixed(1) + 's'}</span>
      <div><strong>{statusLabel(event.kind)}</strong><p>{event.detail?.message || event.detail?.reason || (event.step_id ? 'Step ID ' + event.step_id : '')}</p></div>
    </div>)}
    {remote.value?.recent_observations.length > 0 && <details className="issues">
      <summary>{remote.value.recent_observations.length} recent observations</summary>
      {remote.value.recent_observations.slice().reverse().map((row, i) => <div className="event-row" key={i}>
        <span>{row.t.toFixed(1)}s</span><div><strong>{row.verb}</strong><p>{statusLabel(row.decision)} · {Math.round(row.confidence * 100)}% confidence</p></div></div>)}
    </details>}
  </section>;
}

function StepMaterials({ step, plan }) {
  const parts = plan.parts.filter(item => step.parts.includes(item.id));
  const hardware = plan.hardware.filter(item => step.hardware.includes(item.id));
  const itemText = item => (item.name || item.id) + (item.name && item.id ? ' (' + item.id + ')' : '');
  const sections = [['Parts', parts.map(itemText)], ['Hardware', hardware.map(itemText)], ['Tools', step.tools],
    ['Prerequisites', step.prerequisites.map(id => 'Step ID ' + id)]];

  return <dl className="step-materials">{sections.filter(([, items]) => items.length).map(([title, items]) =>
    <div key={title}><dt>{title}</dt><dd>{items.join(', ')}</dd></div>)}</dl>;
}

function StepDiagrams({ step, project }) {
  if (!project) return null;
  const diagrams = [...new Set([...(step.source_refs ?? []).map(item => item.diagram_id),
    /^[a-f0-9]{32}$/.test(step.diagram_reference ?? '') ? step.diagram_reference : null].filter(Boolean))];
  return <div className="assembly-diagrams">
    {diagrams.map(id => <a key={id} href={assetUrl(project, id)} target="_blank" rel="noreferrer">
      <img src={assetUrl(project, id)} alt="Manual diagram for this assembly step"/></a>)}
    {step.source_pages.length > 0 && <p className="muted">Manual pages {step.source_pages.join(', ')}</p>}
  </div>;
}

export default function Assembly({ id, project, demo }) {
  const remote = useRemote(id, signal => Promise.all([api(sessionPath(id), { signal }), api(sessionPath(id) + '/plan', { signal })]));
  const { run, busy, error } = useOperation();
  const [history, setHistory] = useState(false);
  const [logVersion, setLogVersion] = useState(0);
  const [modal, setModal] = useState(null);
  const [hint, setHint] = useState(false);
  const sample = demos.find(item => item.id === demo);
  const exit = project ? '#/projects/' + project : '#/workspace/demos';
  if (!remote.value) return <main className="wrap workspace">
    <a className="back-link" href={exit}><ChevronLeft size={18}/> Leave assembly</a>
    {remote.loading && <Loading>Opening saved assembly…</Loading>}<Alert error={remote.error} onRetry={remote.reload}/>
  </main>;
  const [state, plan] = remote.value;
  const current = state.current_step && plan.steps.find(step => step.step_id === state.current_step.step_id);
  const stepNumber = current ? state.steps.findIndex(step => step.step_id === current.step_id) + 1 : 0;
  const completed = state.steps.filter(step => step.state === 'completed').length;
  const skipped = state.steps.filter(step => step.state === 'skipped').length;
  const available = state.status === 'active';
  const confirmable = available && state.confirmation.required;
  const demoCanReplay = sample && available && state.current_step?.tracking === 'camera' && !confirmable &&
    state.plan.plan_id === sample.plan.plan_id;
  const displayedInstruction = current ? answerStep('instruction', current, plan, state) : '';

  async function send(operation, data) {
    const result = await api(sessionPath(id) + '/' + operation, { method: 'POST', data });
    remote.setValue([result.state, plan]);
    setLogVersion(n => n + 1);
    if (result.requires_acknowledgement) setModal({ kind: 'skip', message: result.guidance?.message });
    return result;
  }
  function command(operation, data) { return run(operation, () => send(operation, data)); }
  async function voice(phrase) {
    const intent = voiceIntent(phrase);
    const allowed = { pause: available, resume: state.status === 'paused', back: state.can_back, confirm: confirmable };
    if (Object.hasOwn(allowed, intent)) {
      if (!allowed[intent]) return intent === 'confirm' ? 'This step is not ready for confirmation.' : 'That command is unavailable in the current session state.';
      const result = await command(intent);
      return result?.guidance?.message ?? 'Check the session controls for the current status.';
    }
    return answerStep(intent, current, plan, state);
  }

  return <main className="wrap assembly-page">
    <a className="back-link" href={exit}><ChevronLeft size={18}/> {project ? 'Back to project' : 'Sample library'}</a>
    <div className="assembly-heading"><div><p className="eyebrow"><span className="mini-rule"/> {sample ? 'SCRIPTED DEMO' : 'ASSEMBLY MODE'}</p>
      <h1>{plan.product || 'Your assembly'}</h1></div><Pill value={state.status}/></div>
    {sample && <p className="muted">This sample uses scripted observations to demonstrate action matching.</p>}
    <Alert error={error}/>
    <div className="assembly-layout">
      <aside className="assembly-sidebar">
        <div className="section-line"><h2>Build steps</h2><strong>{completed + skipped}/{state.steps.length}</strong></div>
        <progress className="visually-hidden" aria-label="Resolved steps" max={state.steps.length} value={completed + skipped}/>
        <div className="step-segments" aria-hidden="true">{state.steps.map(step =>
          <span key={step.step_id} data-state={step.state}/>)}</div>
        <ol>{state.steps.map((step, i) => <li key={step.step_id} aria-current={step.step_id === current?.step_id ? 'step' : undefined}>
          <span>{step.state === 'completed' ? <Check size={17}/> : i + 1}</span><div><strong>{step.instruction}</strong><small>{statusLabel(step.state)}</small></div>
        </li>)}</ol>
        <Button kind="outline" icon={History} onClick={() => setHistory(!history)} aria-expanded={history}>{history ? 'Hide history' : 'Session history'}</Button>
        <details className="assembly-samples"><summary>Sample builds</summary><DemoShelf selected={sample?.id}/></details>
      </aside>
      <div className="assembly-main">
        {state.status === 'idle' && <div className="instruction-board setup-board">
          <ClipboardList size={32}/><h2>Ready for the first step?</h2><p>Set out the parts and tools listed in the plan before starting.</p>
          <Button icon={Play} disabled={!!busy} busy={busy === 'start'} onClick={() => command('start')}>Begin assembly</Button>
        </div>}
        {current && <article className="instruction-board">
          <div className="section-line"><p className="eyebrow">STEP {stepNumber} OF {state.steps.length}</p><Pill value={state.current_step.state}/></div>
          <h2>{current.instruction}</h2>
          {current.orientation && <p className="instruction-orientation">{current.orientation}</p>}
          <StepMaterials step={current} plan={plan}/>
          {[...plan.warnings, ...current.warnings].map((warning, i) => <div className="notice warning" key={i}><AlertTriangle size={20}/><strong>{warning}</strong></div>)}
          <StepDiagrams step={current} project={project}/>
          {state.guidance && <p className="guidance" role="status">{state.guidance.message}</p>}
          {demoCanReplay && <Button kind="dark" icon={Play} disabled={!!busy} busy={busy === 'observations'} onClick={() => command('observations', {
            observations: sampleObservations(state.current_step, state.last_observation_t),
          })}>Replay scripted observations</Button>}
          {available && !confirmable && !sample && state.current_step.tracking === 'camera' && <div className="notice">
            <div><strong>This session expects action observations.</strong><p>Start a guided build from the project for manual confirmation.</p></div>
          </div>}
          <div className="assembly-actions">
            {state.status === 'paused' ? <Button icon={Play} disabled={!!busy} busy={busy === 'resume'} onClick={() => command('resume')}>Resume assembly</Button> : <>
              <Button icon={Check} disabled={!confirmable || !!busy} busy={busy === 'confirm'} onClick={() => command('confirm')}>Confirm completion</Button>
              {confirmable && <Button kind="outline" icon={SkipForward} disabled={!!busy} busy={busy === 'next'} onClick={() => command('next')}>Confirm & next</Button>}
              <Button kind="outline" icon={Pause} disabled={!available || !!busy} onClick={() => command('pause')}>Pause</Button>
            </>}
          </div>
          <div className="assembly-secondary">
            <Button kind="ghost" icon={ChevronLeft} disabled={!state.can_back || !!busy} onClick={() => command('back')}>Previous step</Button>
            <Button kind="ghost" icon={Undo2} disabled={!state.can_undo || !!busy} onClick={() => command('undo')}>Undo</Button>
            <Button kind="ghost" icon={CircleHelp} onClick={() => setHint(!hint)} aria-expanded={hint}>Step help</Button>
            <Button kind="ghost" disabled={!available || !!busy || state.current_step.state === 'appears_complete'}
              onClick={() => command('skip')}>Skip step</Button>
          </div>
          {hint && <div className="notice"><div><strong>Step help</strong><p>{answerStep('help', current, plan, state)}</p>
            <Button kind="outline" disabled={!!busy} onClick={() => command('repeat')}>Repeat instruction</Button>
            {confirmable && <Button kind="ghost" disabled={!!busy} onClick={() => command('reject')}>Keep working on this step</Button>}
          </div></div>}
        </article>}
        {state.status === 'completed' && <div className="instruction-board setup-board">
          <Check size={36}/><h2>Build complete.</h2><p>{completed} confirmed {completed === 1 ? 'step' : 'steps'}{skipped ? ' · ' + skipped + ' skipped' : ''}.</p>
          <div className="button-row"><Button kind="outline" icon={Undo2} disabled={!state.can_undo || !!busy} onClick={() => command('undo')}>Undo last action</Button>
            <a className="button dark" href={exit}>Back to {project ? 'project' : 'samples'}</a></div>
        </div>}
        <div className="station-pair">
          <CameraPreview/>
          {sample?.id === 'side-table' && <a className="button outline" href="#/showcase/side-table">Watch the reference video</a>}
          <VoicePanel key={id} stepKey={current?.step_id} instruction={displayedInstruction} onPhrase={voice}
            disabled={!!busy} speechPaused={state.status === 'paused' || busy === 'pause'}/>
        </div>
        {history && <HistoryLog id={id} version={logVersion}/>}
        <Button kind="ghost" icon={RotateCcw} disabled={!!busy} onClick={() => setModal({ kind: 'reset', message: 'Reset step progress and return to the beginning. Session events are kept.' })}>Reset session</Button>
      </div>
    </div>
    {modal && <Dialog title={modal.kind === 'skip' ? 'Skip this step?' : 'Reset assembly?'} onClose={() => setModal(null)}>
      <p>{modal.message}</p><Alert error={error}/>
      <Button kind="danger" busy={busy} onClick={() => run(modal.kind, async () => {
        await send(modal.kind, modal.kind === 'skip' ? { acknowledge: true } : undefined);
        setModal(null);
      })}>{modal.kind === 'skip' ? 'Acknowledge and skip' : 'Reset session'}</Button>
    </Dialog>}
  </main>;
}
