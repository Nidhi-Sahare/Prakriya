import { lazy, Suspense, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Aperture, Boxes } from 'lucide-react';
import '@fontsource-variable/space-grotesk';
import '@fontsource-variable/manrope';
import './styles.css';
import Landing from './landing';
import { Brand, Empty, Loading } from './ui';

const Dashboard = lazy(() => import('./workspace').then(module => ({ default: module.Dashboard })));
const ProjectView = lazy(() => import('./workspace').then(module => ({ default: module.ProjectView })));
const Assembly = lazy(() => import('./assembly'));
const MotionLab = lazy(() => import('./motion-lab'));

function readRoute() {
  const hash = window.location.hash.slice(1);
  if (!hash.startsWith('/')) return { pathname: '/', parts: [], query: new URLSearchParams(), anchor: hash };
  const [pathname, search] = hash.split('?');
  return { pathname, parts: pathname.split('/').filter(Boolean), query: new URLSearchParams(search) };
}

function App() {
  const [route, setRoute] = useState(readRoute);
  useEffect(() => {
    const sync = () => setRoute(readRoute());
    window.addEventListener('hashchange', sync);
    return () => window.removeEventListener('hashchange', sync);
  }, []);
  useEffect(() => {
    const anchor = route.anchor || (route.pathname === '/workspace/demos' ? 'sample-builds' : '');
    if (anchor) {
      const scroll = () => {
        const target = document.getElementById(anchor);
        if (target) {
          if (anchor === 'build-station') target.focus({ preventScroll: true });
          target.scrollIntoView();
        }
        return Boolean(target);
      };
      if (scroll()) return;
      const observer = new MutationObserver(() => { if (scroll()) observer.disconnect(); });
      observer.observe(document.getElementById('root'), { childList: true, subtree: true });
      return () => observer.disconnect();
    }
    window.scrollTo({ top: 0, behavior: 'instant' });
  }, [route.pathname, route.anchor]);
  const [group, id, tab] = route.parts;
  if (!group) return <Landing>
    <Suspense fallback={<div className="wrap workspace"><Loading/></div>}><Dashboard embedded/></Suspense>
  </Landing>;

  let content;
  if (group === 'workspace') content = <Dashboard tab={id}/>;
  else if (group === 'projects' && id) content = <ProjectView key={id} id={id} tab={tab}/>;
  else if (group === 'assembly' && id) content = <Assembly key={id} id={id} project={route.query.get('project')} demo={route.query.get('demo')}/>;
  else if (group === 'showcase') content = <MotionLab sampleId={id} autoPlay={route.query.get('play') === '1'}/>;
  else content = <main className="wrap workspace"><Empty title="Page not found"><a href="#/workspace">Return to workspace</a></Empty></main>;

  return <div className="app-shell workbench-surface"><header className="app-header"><div className="wrap app-nav">
    <Brand/><nav aria-label="Workspace">
      <a className={group !== 'showcase' ? 'active' : ''} href="#/workspace"><Boxes size={18}/> Workspace</a>
      <a className={group === 'showcase' ? 'active' : ''} href="#/showcase"><Aperture size={18}/> Motion lab</a>
    </nav>
  </div></header>
    <div key={group} className="surface">
      <Suspense fallback={<main className="wrap workspace"><Loading/></main>}>{content}</Suspense>
    </div>
    <footer className="app-footer"><div className="wrap"><span>Prakriya</span><a href="#/">Back to home</a></div></footer>
  </div>;
}

const root = createRoot(document.getElementById('root'));
root.render(<App/>);
if (import.meta.hot) import.meta.hot.dispose(() => root.unmount());
