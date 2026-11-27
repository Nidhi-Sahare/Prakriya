import { Play, Wrench } from 'lucide-react';
import { demos, MEDIA, recordingPreviews, startSample } from './demos';
import { Alert, Button, go, useOperation } from './ui';

export function DemoShelf({ selected }) {
  const { run, busy, error } = useOperation();
  return <section className="sample-shelf" aria-label="Sample builds">
    <h3>Sample builds</h3>
    <Alert error={error}/>
    <div className="sample-list">
      {recordingPreviews.map(preview => <article className="sample-item" key={preview.id}>
        <div className="sample-art"><img src={MEDIA + preview.still} alt={preview.alt}/></div>
        <h4>{preview.title}</h4>
        <a className="button outline" href={'#/showcase/' + preview.id + '?play=1'} aria-label={'Preview ' + preview.title}><Play size={13}/> Preview</a>
      </article>)}
    </div>
    <details className="sample-scripts"><summary>Try a guided build</summary>
      {demos.map(sample => <div className="sample-script" key={sample.id}>
        <p>{sample.title}</p>
        <Button kind="outline" icon={Wrench} disabled={!!busy || selected === sample.id} busy={busy === sample.id}
          aria-label={selected === sample.id ? 'Current build: ' + sample.title : 'Start ' + sample.title}
          onClick={() => run(sample.id, async () => go(await startSample(sample)))}>{selected === sample.id ? 'Current build' : 'Start'}</Button>
      </div>)}
    </details>
    <a className="sample-preview" href="#/showcase/papnet"><Play size={13}/> Try saved AI analysis</a>
  </section>;
}
