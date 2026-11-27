import { Brand } from './ui';
import PixelBuilder from './pixel-builder';

export default function Landing({ children }) {
  return <div className="landing" id="top">
    <header className="landing-header">
      <div className="landing-nav wrap"><Brand/><a className="button outline" href="#build-station">Workspace</a></div>
    </header>
    <main>
      <section className="hero wrap">
        <div className="hero-copy">
          <p className="eyebrow">Your furniture assembly companion</p>
          <h1>Less<br/> decoding.<span>More<br/> building.</span></h1>
          <p className="hero-description">Confusing manuals? Prakriya turns your instructions into a plan you can check, then guides you through the build one step at a time.</p>
          <div className="button-row"><a className="button start-building" href="#build-station">Start building</a></div>
        </div>
        <PixelBuilder/>
      </section>
      <div id="build-station" className="workbench-surface" tabIndex={-1}>{children}</div>
    </main>
    <footer className="landing-footer workbench-surface"><div className="wrap"><Brand/><a href="#top">Back to top</a></div></footer>
  </div>;
}
