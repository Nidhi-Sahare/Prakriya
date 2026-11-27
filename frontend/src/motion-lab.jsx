import { useEffect, useRef, useState } from 'react';
import { ChevronLeft, Film } from 'lucide-react';
import { demos, MEDIA, recordingPreviews, startSample } from './demos';
import { Alert, Button, go, useOperation } from './ui';
import { api } from './api';
import VoicePanel from './voice';
import CameraPreview from './camera';
import PapnetDemo from './papnet-demo';
import { answerStep, voiceIntent } from './voice-intents';

const MODES = ['Footage', 'Pose overlay', 'Movement trails'];
const BONES = [[0,11],[0,12],[11,12],[11,13],[13,15],[12,14],[14,16],[11,23],[12,24],[23,24],[23,25],[25,27],[24,26],[26,28]];
const AT_LEAST = 0.55;
const usable = point => point && Number.isFinite(point.x) && Number.isFinite(point.y) && (point.visibility ?? 1) >= AT_LEAST;

function findFrame(frames, t) {
  let low = 0, high = frames.length;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (frames[middle].t <= t) low = middle + 1;
    else high = middle;
  }
  return low - 1;
}

function drawPose(canvas, video, frames, index, mode) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const { width, height } = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  const w = Math.round(width * ratio), h = Math.round(height * ratio);
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  ctx.clearRect(0, 0, w, h);
  if (!w || !h || !video.videoWidth || index < 0 || mode === 'Footage') return;
  const frame = frames[index];
  if (Math.abs(video.currentTime - frame.t) > 0.3) return;
  const scale = Math.min(w / video.videoWidth, h / video.videoHeight);
  const vw = video.videoWidth * scale, vh = video.videoHeight * scale;
  const transform = point => [(w - vw) / 2 + point.x * vw, (h - vh) / 2 + point.y * vh];
  ctx.lineWidth = 2 * ratio;
  ctx.strokeStyle = '#ff8d6e';
  const line = (a, b) => {
    if (!usable(a) || !usable(b)) return;
    ctx.beginPath(); ctx.moveTo(...transform(a)); ctx.lineTo(...transform(b)); ctx.stroke();
  };
  for (const [a, b] of BONES) line(frame.landmarks[a], frame.landmarks[b]);
  if (mode === 'Movement trails') {
    ctx.strokeStyle = '#c7ed91';
    for (let i = Math.max(1, index - 9); i <= index; i += 1) {
      ctx.globalAlpha = 1 - (index - i) / 10;
      for (const joint of [15, 16]) line(frames[i - 1].landmarks[joint], frames[i].landmarks[joint]);
    }
    ctx.globalAlpha = 1;
  }
  ctx.fillStyle = '#fff8df';
  ctx.strokeStyle = '#bc4730';
  for (const joint of new Set(BONES.flat())) {
    const point = frame.landmarks[joint];
    if (!usable(point)) continue;
    ctx.beginPath(); ctx.arc(...transform(point), 4 * ratio, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
  }
}

function RecordedPlayer({ videoUrl, frames, mode, onFrame, onVideoError, playerRef, autoPlay }) {
  const videoRef = useRef(null), canvasRef = useRef(null);
  useEffect(() => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!canvas) return;
    let frameRequest, last = -2;
    const render = () => {
      let index = findFrame(frames, video.currentTime);
      const next = frames[index + 1];
      if (next && (index < 0 || next.t - video.currentTime < video.currentTime - frames[index].t)) index += 1;
      drawPose(canvas, video, frames, index, mode);
      const current = frames[index];
      const sample = current && Math.abs(video.currentTime - current.t) <= 0.3 ? current : null;
      const signal = sample ? index : -1;
      if (signal !== last) { last = signal; onFrame(sample); }
    };
    const frameLoop = () => {
      render();
      frameRequest = video.requestVideoFrameCallback(frameLoop);
    };
    const events = ['timeupdate', 'loadedmetadata', 'loadeddata', 'seeked'];
    for (const event of events) video.addEventListener(event, render);
    if (video.requestVideoFrameCallback) frameRequest = video.requestVideoFrameCallback(frameLoop);
    const resize = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(render);
    resize?.observe(canvas);
    render();
    return () => {
      for (const event of events) video.removeEventListener(event, render);
      if (frameRequest != null) video.cancelVideoFrameCallback(frameRequest);
      resize?.disconnect();
    };
  }, [frames, mode, onFrame]);
  return <><video ref={node => { videoRef.current = node; if (playerRef) playerRef.current = node; }}
    autoPlay={autoPlay} muted={autoPlay} controls playsInline preload="metadata" src={videoUrl} onError={onVideoError}/>
    {frames.length > 0 && <canvas ref={canvasRef} aria-hidden="true"/>}</>;
}

const EMPTY_FRAMES = [];

const defaults = { hardware: [], tools: [], parts: [], warnings: [], source_pages: [], source_refs: [] };

function BuildTimeline({ plan, active, player, onStep }) {
  const step = { ...defaults, ...plan.steps[active] };
  return <section className="lab-timeline" aria-label="Build timeline">
    <div><p className="eyebrow">Scripted build steps</p><h2>{step.instruction}</h2>
      <p>{plan.parts.filter(part => step.parts.includes(part.id)).map(part => part.name).join(' · ')}</p>
      <ol>{plan.steps.map((item, i) => <li key={item.step_id}><button type="button" aria-current={i === active ? 'step' : undefined}
        onClick={() => onStep(i)}><b>{i + 1}</b> {item.instruction}</button></li>)}</ol></div>
    <VoicePanel stepKey={active} instruction={step.instruction} onPhrase={phrase => {
      const intent = voiceIntent(phrase);
      if (intent === 'next' || intent === 'back') {
        const index = active + (intent === 'next' ? 1 : -1);
        if (!plan.steps[index]) return 'You are at the end of the available steps in that direction.';
        onStep(index);
        return plan.steps[index].instruction;
      }
      if (intent === 'pause' || intent === 'resume') {
        if (!player.current) return 'This sample has no video controls.';
        if (intent === 'pause') { player.current.pause(); return 'Video paused.'; }
        return player.current.play().then(() => 'Video playing.').catch(() => 'Use the Play button to resume the video.');
      }
      return answerStep(intent, step, { ...defaults, ...plan }, { status: 'active', confirmation: {} });
    }}/>
  </section>;
}

const poseIndexes = [0, 11, 12, 13, 14, 15, 16, 23, 24];
const maxVideoBytes = 50 * 1024 ** 2;
const taskLabels = {
  Kallax_Shelf_Drawer: 'KALLAX shelf drawer',
  Lack_Coffee_Table: 'LACK coffee table',
  Lack_Side_Table: 'LACK side table',
  Lack_TV_Bench: 'LACK TV bench',
};

function analysisFrames(result) {
  if (!Array.isArray(result.times) || !result.times.length || result.joints?.length !== result.times.length) {
    throw new Error('The server returned incomplete video results. Try analyzing the clip again.');
  }
  return result.times.map((t, i) => {
    const landmarks = Array(33).fill(null);
    result.joints[i].forEach(([x, y, visibility], j) => {
      if (visibility >= 0) landmarks[poseIndexes[j]] = { x, y, visibility };
    });
    return { t, landmarks, progress: result.progress?.[i], verb: result.verb_top?.[i] };
  });
}

export function LocalAnalysis() {
  const [status, setStatus] = useState(null);
  const [statusError, setStatusError] = useState('');
  const [statusAttempt, setStatusAttempt] = useState(0);
  const [error, setError] = useState('');
  const [playbackError, setPlaybackError] = useState('');
  const [file, setFile] = useState(null);
  const [url, setUrl] = useState('');
  const [task, setTask] = useState('');
  const [job, setJob] = useState(null);
  const [result, setResult] = useState(null);
  const [frame, setFrame] = useState(null);
  const [source, setSource] = useState('');
  const [mode, setMode] = useState('Pose overlay');
  const [showCamera, setShowCamera] = useState(false);
  const player = useRef(null);
  const analysis = useRef(null);
  useEffect(() => {
    const control = new AbortController();
    setStatusError('');
    setStatus(null);
    api('/api/vision/status', { signal: control.signal }).then(value => {
      if (!control.signal.aborted) {
        setStatus(value);
        setTask(selected => value.tasks?.includes(selected) ? selected : '');
      }
    }).catch(failure => {
      if (!control.signal.aborted) setStatusError(failure.message);
    });
    return () => control.abort();
  }, [statusAttempt]);
  useEffect(() => () => analysis.current?.abort(), []);
  useEffect(() => {
    if (!file) { setUrl(''); return; }
    const link = URL.createObjectURL(file);
    setUrl(link);
    return () => URL.revokeObjectURL(link);
  }, [file]);

  function selectClip(candidate) {
    setResult(null); setFrame(null); setError(''); setPlaybackError(''); setSource('');
    setFile(null);
    if (!candidate) return;
    if (!/\.(mp4|mov|webm)$/i.test(candidate.name)) setError('Choose an MP4, MOV, or WebM video.');
    else if (!candidate.size) setError('This video is empty. Choose another file.');
    else if (candidate.size > maxVideoBytes) setError('This video is larger than 50 MB. Trim or compress it and try again.');
    else setFile(candidate);
  }

  async function runAnalysis(label, request, videoSource = '') {
    if (analysis.current) return;
    const control = new AbortController();
    analysis.current = control;
    setShowCamera(false);
    setJob(label); setError(''); setPlaybackError(''); setResult(null); setFrame(null); setSource('');
    try {
      const value = await request(control.signal);
      if (control.signal.aborted) return;
      setResult({ ...value, frames: analysisFrames(value) });
      setSource(videoSource);
    } catch (failure) {
      if (!control.signal.aborted) {
        setError(failure.status === 413 ? 'The video exceeds the 50 MB upload limit. Choose a smaller clip.' : failure.message);
      }
    } finally {
      if (analysis.current === control) {
        analysis.current = null;
        if (!control.signal.aborted) setJob(null);
      }
    }
  }

  function analyze(event) {
    event.preventDefault();
    if (!file || !status?.available) return;
    const data = new FormData();
    data.append('files', file);
    const path = '/api/vision/analyze' + (task ? '?' + new URLSearchParams({ task }) : '');
    void runAnalysis('Uploading and analyzing video…', signal => api(path, { method: 'POST', data, signal }));
  }

  return <section className="lab-upload" aria-labelledby="local-analysis-title">
    <h2 id="local-analysis-title">Analyze a local video</h2>
    <p>StepSense estimates upper-body movement in a video. It can flag pauses, repetition and poor tracking. Use the original manual to verify physical assembly.</p>
    <Button kind="outline" disabled={!!job} onClick={() => runAnalysis('Loading workshop analysis…',
      signal => api(MEDIA + 'carpentry.analysis.json', { signal }), MEDIA + 'carpentry.mp4')}>Open workshop tracking example</Button>
    {!status && !statusError && <p role="status">Checking the local video runtime…</p>}
    <Alert error={statusError || status?.reason || status?.model_warning} onRetry={() => setStatusAttempt(n => n + 1)}/>
    {status?.available && typeof MediaRecorder !== 'undefined' && <Button kind="outline" disabled={!!job} aria-expanded={showCamera}
      onClick={() => setShowCamera(!showCamera)}>{showCamera ? 'Close camera' : 'Record with camera'}</Button>}
    {showCamera && <CameraPreview onRecording={clip => { selectClip(clip); setShowCamera(false); }}/>}
    {status?.available && <form onSubmit={analyze} className="lab-upload-form">
      <label>Video (MP4, MOV or WebM, up to 50 MB)<input type="file" accept=".mp4,.mov,.webm" disabled={!!job}
        onChange={e => { selectClip(e.target.files[0]); e.currentTarget.value = ''; }}/></label>
      {!!status.tasks.length && <label>StepSense model task<select value={task} disabled={!!job} onChange={e => setTask(e.target.value)}>
        <option value="">Movement analysis</option>{status.tasks.map(value => <option key={value} value={value}>{taskLabels[value] ?? value}</option>)}
      </select></label>}
      <Button busy={!!job} type="submit" disabled={!file}>Analyze video</Button>
    </form>}
    {file && <p>Selected video: {file.name}</p>}
    {status?.available && <p>Use a clip between 5 seconds and 3 minutes with the upper body clearly visible.</p>}
    {job && <p role="status">{job}</p>}
    <Alert error={error}/>
    <Alert error={playbackError}/>
    {result && <div className="lab-console">
      <div className="lab-controls"><span>{source ? 'Recorded StepSense analysis' : result.cache_hit ? 'Reused local analysis' : 'Local analysis complete'}</span>
        <div className="segmented" aria-label="Local video views">{MODES.map(item => <button key={item} type="button"
          aria-pressed={item === mode} onClick={() => setMode(item)}>{item}</button>)}</div></div>
      <div className="lab-grid"><div className="recording-stage">
        <RecordedPlayer key={source || url} videoUrl={source || url} frames={result.frames} mode={mode} playerRef={player} onFrame={setFrame}
          onVideoError={() => setPlaybackError('The results are available below. To play and scrub the video in this browser, convert it to MP4 (H.264) and try again.')}/>
      </div><aside className="lab-data"><h3>Movement findings</h3>
        {result.status === 'low_confidence' && <p className="notice warning"><strong>Low-confidence estimate.</strong>{' '}
          For a more useful result, film the entire upper body in good light with fewer obstructions.</p>}
        <p>Mean upper-body tracking quality {Math.round(result.summary.mean_quality * 100)}%</p>
        {frame?.progress != null && <p>Estimated procedural progress {Math.round(frame.progress * 100)}%</p>}
        {result.summary.final_progress != null && <p>Final estimated procedural progress {Math.round(result.summary.final_progress * 100)}%</p>}
        {frame?.verb && frame.verb !== 'none' && <p>Top model verb {frame.verb}</p>}
        {result.warnings.map(warning => <p key={warning}>{warning}</p>)}
        {result.events.length ? <ul>{result.events.map(event => <li key={event.kind + event.start_s}>
          <button type="button" onClick={() => { if (player.current) player.current.currentTime = event.start_s; }}>
            {event.explanation}</button></li>)}</ul> : <p>No movement events were flagged.</p>}
      </aside></div>
      {source && <p className="lab-credit">“Carpentry works creation process” by Alvin Ategyeka, via Wikimedia Commons. Scaled and muted. <a href="https://commons.wikimedia.org/wiki/File:Carpentry_works_creation_process.webm">Source</a> · <a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a></p>}
    </div>}
  </section>;
}

const sampleOptions = [...recordingPreviews, ...demos.filter(item => !recordingPreviews.some(preview => preview.id === item.id))];

function RecordedSamples({ sampleId, autoPlay }) {
  const entry = sampleOptions.find(item => item.id === sampleId) ?? sampleOptions[0];
  const sample = demos.find(item => item.id === entry.id);
  const demo = useOperation();
  const [mode, setMode] = useState('Footage');
  const [recording, setRecording] = useState({ id: '', loading: true, frames: EMPTY_FRAMES });
  const [frame, setFrame] = useState(null);
  const [videoError, setVideoError] = useState(false);
  const [active, setActive] = useState(0);
  const player = useRef(null);
  useEffect(() => {
    const controller = new AbortController();
    setFrame(null); setVideoError(false); setActive(0); setMode('Footage');
    async function load() {
      const options = { signal: controller.signal };
      const response = await fetch(MEDIA + 'recordings.json', options);
      if (!response.ok) throw new Error('Could not load recordings');
      const manifest = await response.json();
      const clip = manifest[entry.id];
      if (!clip?.video) return { video: null, frames: EMPTY_FRAMES };
      const metadata = { video: clip.video, source: clip.source, reference: clip.reference };
      if (!clip.poses) return { ...metadata, frames: EMPTY_FRAMES };
      try {
        const data = await fetch(clip.poses, options).then(response => {
          if (!response.ok) throw new Error('Could not load landmarks');
          return response.json();
        });
        if (!Array.isArray(data.frames) || data.frames.some((item, i) =>
          !Number.isFinite(item.t) || item.t < 0 || (i > 0 && item.t <= data.frames[i - 1].t) ||
          !Array.isArray(item.landmarks) || item.landmarks.length !== 33)) throw new Error('Invalid landmarks');
        return { ...metadata, frames: data.frames };
      } catch (error) {
        if (error.name === 'AbortError') throw error;
        return { ...metadata, frames: EMPTY_FRAMES, warning: 'The landmark data could not be loaded.' };
      }
    }
    load().then(value => {
      if (!controller.signal.aborted) setRecording({ ...value, id: entry.id });
    }).catch(error => {
      if (error.name !== 'AbortError' && !controller.signal.aborted) setRecording({
        id: entry.id, video: null, frames: EMPTY_FRAMES, warning: 'The recording library could not be loaded.',
      });
    });
    return () => controller.abort();
  }, [entry.id]);
  const current = recording.id === entry.id ? recording : { loading: true, frames: EMPTY_FRAMES };
  const tracks = frame?.landmarks ?? [];
  const hasVideo = current.video && !videoError;
  return <main className="wrap lab-page">
    <a className="back-link" href="#/workspace/demos"><ChevronLeft size={18}/> Sample library</a>
    <div className="workspace-header compact"><div>
      <h1>Motion lab.</h1><p>Explore an example or analyze a recording of your build.</p></div>
      <label>Sample build<select value={entry.id} onChange={e => { window.location.hash = '/showcase/' + e.target.value; }}>
        {sampleOptions.map(item => <option value={item.id} key={item.id}>{item.title}</option>)}
      </select></label>
    </div>
    <div className="button-row"><a className="button outline" href="#/showcase/papnet">Try saved AI analysis</a></div>
    {current.loading && <p role="status">Loading recording…</p>}
    {!current.loading && !hasVideo && <p>{current.warning || (entry.still ? 'The reference recording could not be played.' : 'This build has scripted steps only.')}</p>}
    {hasVideo && <div className="lab-console">
      <div className="lab-controls"><span><Film size={17}/> {entry.title}</span>
        {(current.frames.length > 0 || current.warning) && <div className="segmented" aria-label="Recording views">
          {MODES.map(item => <button key={item} type="button" onClick={() => setMode(item)} aria-pressed={item === mode}>{item}</button>)}
        </div>}
      </div>
      <div className={current.frames.length || current.warning ? 'lab-grid' : undefined}>
        <div className="recording-stage">
          <RecordedPlayer key={entry.id} videoUrl={current.video} frames={current.frames} mode={mode} autoPlay={autoPlay}
            playerRef={player} onFrame={setFrame} onVideoError={() => { setVideoError(true); setFrame(null); }}/>
        </div>
        {(current.frames.length > 0 || current.warning) && <aside className="lab-data"><h2>{mode}</h2>
          <p>{current.source}</p>
          <dl><dt>Tracked joints</dt><dd>{tracks.length ? tracks.filter(usable).length + (current.reference ? ' / 9' : ' / 33') : 'Unavailable'}</dd></dl>
          {current.warning && <p>{current.warning}</p>}
        </aside>}
      </div>
    </div>}
    <Alert error={demo.error}/>
    {sample && <Button kind="outline" busy={demo.busy} onClick={() => demo.run(sample.id, async () => go(await startSample(sample)))}>
      Try this scripted build
    </Button>}
    {current.reference && <p className="lab-credit">
      {sample ? 'This reference recording plays independently of the scripted steps. ' : current.source + '. '}
      {current.reference.credit}{' '}
      <a href={current.reference.dataset}>Dataset</a> · <a href={current.reference.license}>CC BY-NC 4.0</a>
    </p>}
    {sample && <BuildTimeline key={sample.id} plan={sample.plan} active={active} player={player} onStep={setActive}/>}
    <LocalAnalysis/>
  </main>;
}

export default function MotionLab({ sampleId, autoPlay }) {
  return sampleId === 'papnet' ? <PapnetDemo/> : <RecordedSamples sampleId={sampleId} autoPlay={autoPlay}/>;
}
