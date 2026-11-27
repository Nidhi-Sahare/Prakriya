import { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronLeft, Pause, Play, RotateCcw } from 'lucide-react';
import { api } from './api';
import { Alert, Button, Loading } from './ui';

const asset = '/media/papnet-lack-side-table.json';
const visible = ([x, y, confidence]) => confidence >= .5 &&
  Number.isFinite(x) && Number.isFinite(y) && x >= 0 && x <= 1 && y >= 0 && y <= 1;
const percent = value => Math.round(value * 100) + '%';

function clock(seconds) {
  const whole = Math.floor(seconds);
  return Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
}

function sampleAt(times, time) {
  let low = 0, high = times.length - 1;
  while (low < high) {
    const mid = Math.ceil((low + high) / 2);
    if (times[mid] <= time) low = mid;
    else high = mid - 1;
  }
  return low;
}

function PoseView({ demo, index }) {
  const canvas = useRef(null);
  const { joints } = demo.analysis;
  const bounds = useMemo(() => {
    const [width, height] = demo.source.frame_size;
    const bounds = [Infinity, Infinity, -Infinity, -Infinity];
    for (const frame of joints) for (const point of frame) {
      if (!visible(point)) continue;
      const x = point[0] * width, y = point[1] * height;
      bounds[0] = Math.min(bounds[0], x);
      bounds[1] = Math.min(bounds[1], y);
      bounds[2] = Math.max(bounds[2], x);
      bounds[3] = Math.max(bounds[3], y);
    }
    return bounds;
  }, [demo, joints]);
  useEffect(() => {
    const { width, height } = canvas.current;
    const ctx = canvas.current.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, width, height);
    for (let x = 24; x < width; x += 24) for (let y = 24; y < height; y += 24) {
      ctx.fillStyle = '#4f4637';
      ctx.fillRect(x, y, 1, 1);
    }
    const [left, top, right, bottom] = bounds;
    const [sourceWidth, sourceHeight] = demo.source.frame_size;
    const scale = Math.min((width - 72) / Math.max(1, right - left), (height - 72) / Math.max(1, bottom - top));
    const locate = ([x, y]) => [
      width / 2 + (x * sourceWidth - (right + left) / 2) * scale,
      height / 2 + (y * sourceHeight - (bottom + top) / 2) * scale,
    ];
    const frame = joints[index];
    ctx.strokeStyle = '#c9a56b';
    ctx.lineWidth = 4;
    ctx.lineCap = 'round';
    for (const [from, to] of demo.edges) {
      if (!visible(frame[from]) || !visible(frame[to])) continue;
      ctx.beginPath();
      ctx.moveTo(...locate(frame[from]));
      ctx.lineTo(...locate(frame[to]));
      ctx.stroke();
    }
    ctx.fillStyle = '#fff2d8';
    for (const point of frame) {
      if (!visible(point)) continue;
      ctx.beginPath();
      ctx.arc(...locate(point), 6, 0, Math.PI * 2);
      ctx.fill();
    }
  }, [bounds, demo, index, joints]);
  return <canvas ref={canvas} width="624" height="360" role="img" aria-label="Reconstructed upper-body pose from tracked joints"/>;
}

function ProgressView({ times, progress, index }) {
  const canvas = useRef(null);
  useEffect(() => {
    const { width, height } = canvas.current;
    const ctx = canvas.current.getContext('2d');
    if (!ctx) return;
    const x = time => 6 + time / times.at(-1) * (width - 12);
    const y = value => height - 6 - value * (height - 12);
    ctx.clearRect(0, 0, width, height);
    ctx.strokeStyle = '#756853';
    ctx.lineWidth = 1;
    for (const fraction of [0, .5, 1]) {
      ctx.beginPath(); ctx.moveTo(6, y(fraction)); ctx.lineTo(width - 6, y(fraction)); ctx.stroke();
    }
    ctx.strokeStyle = '#c9a56b';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(x(times[0]), y(progress[0]));
    for (let i = 1; i < times.length; i += 1) ctx.lineTo(x(times[i]), y(progress[i]));
    ctx.stroke();
    ctx.fillStyle = '#fff2d8';
    ctx.beginPath(); ctx.arc(x(times[index]), y(progress[index]), 4, 0, Math.PI * 2); ctx.fill();
  }, [times, progress, index]);
  return <canvas ref={canvas} width="368" height="78" role="img" aria-label="Recorded PAPNet progress estimate over the sequence"/>;
}

function PosePlayer({ demo }) {
  const { times, progress, quality, events, model, summary } = demo.analysis;
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const currentTime = useRef(0);
  const end = times.at(-1);
  const index = sampleAt(times, time);
  function seek(value) {
    currentTime.current = value;
    setTime(value);
  }
  useEffect(() => {
    if (!playing) return;
    let last = performance.now(), requestId;
    const tick = now => {
      const next = Math.min(end, currentTime.current + (now - last) / 1000);
      last = now;
      seek(next);
      if (next < end) requestId = requestAnimationFrame(tick);
      else setPlaying(false);
    };
    requestId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(requestId);
  }, [end, playing]);

  return <>
    <div className="lab-console pose-demo">
      <div className="lab-controls"><strong>LACK side table</strong><span>Saved research example</span></div>
      <div className="lab-grid">
        <div className="pose-demo-stage">
          <PoseView demo={demo} index={index}/>
          <div className="pose-demo-transport">
            <Button kind="outline" icon={playing ? Pause : Play} onClick={() => {
              if (!playing && time >= end) seek(0);
              setPlaying(!playing);
            }}>{playing ? 'Pause pose' : 'Play pose'}</Button>
            <Button kind="ghost" icon={RotateCcw} onClick={() => { setPlaying(false); seek(0); }}>Reset</Button>
            <label className="pose-demo-timeline">Pose timeline <span>{clock(time)} / {clock(end)}</span>
              <input type="range" min="0" max={end} step="any" value={time} aria-valuetext={clock(time)}
                onChange={event => { setPlaying(false); seek(Number(event.target.value)); }}/>
            </label>
          </div>
        </div>
        <aside className="lab-data">
          <h2>Estimated build progress</h2>
          <p><strong className="pose-demo-estimate">{percent(progress[index])}</strong> at {clock(time)}</p>
          <ProgressView times={times} progress={progress} index={index}/>
          <p>End estimate {percent(summary.final_progress)}. You still confirm each assembly step yourself.</p>
          <h3>Movement findings</h3>
          <ul>{events.map(event => <li key={event.kind + event.start_idx}>
            <button type="button" onClick={() => { setPlaying(false); seek(Math.min(end, event.start_s)); }}>{event.explanation}</button>
          </li>)}</ul>
          <details><summary>Model and source details</summary>
            <dl><dt>Model</dt><dd>PAPNet, {model.ensemble_size} trained seeds</dd>
              <dt>Pose quality</dt><dd>{percent(summary.mean_quality)} mean joint coverage, {percent(quality[index])} at this time</dd>
              <dt>Sequence</dt><dd>{times.length} samples at {demo.analysis.analysis_fps} Hz</dd>
              <dt>Dataset scan</dt><dd>{demo.source.scan_id} · held-out test split · {demo.source.camera}</dd></dl>
          </details>
        </aside>
      </div>
    </div>
    <p className="lab-credit">Pose data from the IKEA ASM Dataset by {demo.source.attribution}. Joint positions were normalized, displayed as a skeleton, and analyzed by Prakriya for this non-commercial research demo. <a href={demo.source.url}>Dataset</a> · <a href={demo.source.license_url}>{demo.source.license}</a></p>
  </>;
}

export default function PapnetDemo() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    api(asset, { signal: controller.signal }).then(value => {
      if (value.version !== 1 || value.source?.kind !== 'dataset_pose_sequence' ||
          value.analysis?.mode !== 'model' || value.analysis.model?.ensemble_size !== 5 || !value.analysis.times?.length) {
        throw new Error('The saved demo could not be read.');
      }
      if (!controller.signal.aborted) setData(value);
    }).catch(() => {
      if (!controller.signal.aborted) setError('Could not open the saved demo. Try loading it again.');
    });
    return () => controller.abort();
  }, [attempt]);

  return <main className="wrap lab-page">
    <a className="back-link" href="#/showcase"><ChevronLeft size={18}/> Back to Motion Lab</a>
    <div className="workspace-header compact"><div><h1>See how the AI follows a build.</h1>
      <p>Play real tracked body movements from a side-table assembly and scrub through the saved progress estimate. This view shows pose data only.</p>
    </div></div>
    {error ? <Alert error={error} onRetry={() => { setError(''); setAttempt(value => value + 1); }}/>
      : data ? <PosePlayer demo={data}/> : <Loading>Loading the saved analysis…</Loading>}
  </main>;
}
