import { useEffect, useRef, useState } from 'react';
import { Box, CircleAlert, LoaderCircle, X } from 'lucide-react';

export const statusLabel = status => ({
  not_started: 'Not started', in_progress: 'In progress', needs_confirmation: 'Ready to confirm',
  appears_complete: 'Ready to confirm', in_review: 'In review', pending: 'Upcoming',
}[status] ?? (status ? status[0].toUpperCase() + status.slice(1).replaceAll('_', ' ') : 'Unknown'));

export function useRemote(key, request) {
  const [state, set] = useState({ key, value: null, error: null });
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    request(controller.signal).then(value => {
      if (!controller.signal.aborted) set({ key, value, error: null });
    }).catch(error => {
      if (!controller.signal.aborted) set({ key, value: null, error });
    });
    return () => controller.abort();
  }, [key, version]);
  const current = state.key === key ? state : { value: null, error: null };
  return {
    ...current, loading: current.value === null && current.error === null,
    reload: () => setVersion(n => n + 1),
    setValue: value => set({ key, value, error: null }),
  };
}

export function useOperation() {
  const [busy, setBusy] = useState('');
  const [error, setError] = useState(null);
  const lock = useRef(false);
  async function run(label, operation) {
    if (lock.current) return;
    lock.current = true;
    setBusy(label);
    setError(null);
    try { return await operation(); }
    catch (failure) { setError(failure); }
    finally { lock.current = false; setBusy(''); }
  }
  return { busy, error, run };
}

export function Brand() {
  return <a className="brand" href="#/" aria-label="Prakriya home">
    prakriya
  </a>;
}
export function Pill({ value, children }) {
  return <span className={'pill ' + (value ?? '')}>{children ?? statusLabel(value)}</span>;
}
export function Button({ children, kind = 'primary', icon: Icon, busy, ...props }) {
  return <button className={'button ' + kind} {...props} aria-busy={busy ? true : undefined} disabled={props.disabled || !!busy}>
    {busy ? <LoaderCircle aria-hidden="true" size={17}/> : Icon && <Icon size={17}/>}
    {children}
  </button>;
}
export function Alert({ error, onRetry }) {
  if (!error) return null;
  return <div className="notice error" role="alert"><CircleAlert size={20}/><div>
    <strong>{error.message ?? error}</strong>
    {error.issues?.length > 0 && <ul>{error.issues.map((issue, i) => <li key={i}>{issue.message}</li>)}</ul>}
    {onRetry && <Button kind="outline" onClick={onRetry}>Try again</Button>}
  </div></div>;
}
export function Loading({ children = 'Loading…' }) {
  return <p className="loading" role="status">{children}</p>;
}
export function Empty({ icon: Icon = Box, title, children }) {
  return <div className="empty"><Icon size={27}/><div><h3>{title}</h3>{children}</div></div>;
}
export function Dialog({ title, children, onClose }) {
  const ref = useRef(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return <dialog ref={ref} className="dialog" onCancel={e => { e.preventDefault(); onClose(); }}
    aria-labelledby="dialog-title">
    <div className="dialog-top"><h2 id="dialog-title">{title}</h2>
      <button className="icon-button" onClick={onClose} aria-label="Close dialog"><X size={21}/></button>
    </div>
    {children}
  </dialog>;
}
export function niceDate(value) {
  return new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', year: 'numeric' }).format(new Date(value));
}
export function go(path) {
  if (window.location.hash.slice(1) !== path) window.location.hash = path;
}
