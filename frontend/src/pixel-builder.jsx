import { useEffect, useRef, useState } from 'react';
import { Pause, Play, RotateCcw, Volume2, VolumeX } from 'lucide-react';
import { paintWorkshop, workshopFrame, workshopMessage } from './pixel-workshop';

const openingFrame = .35;

export default function PixelBuilder() {
  const canvas = useRef(null);
  const controls = useRef({});
  const audio = useRef(null);
  const enabled = useRef(false);
  const [paused, setPaused] = useState(() => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false);
  const pausedRef = useRef(paused);
  pausedRef.current = paused;
  const [sound, setSound] = useState(false);
  const [message, setMessage] = useState('Manual looks complicated.');

  function chime(reward = false) {
    const engine = audio.current;
    if (!enabled.current || !engine || engine.state !== 'running') return;
    const addNote = (pitch, offset) => {
      const start = engine.currentTime + offset;
      const oscillator = engine.createOscillator();
      const gain = engine.createGain();
      oscillator.type = 'triangle'; oscillator.frequency.value = pitch;
      gain.gain.setValueAtTime(.035, start);
      gain.gain.exponentialRampToValueAtTime(.001, start + .18);
      oscillator.connect(gain).connect(engine.destination);
      oscillator.start(start); oscillator.stop(start + .2);
    };
    addNote(reward ? 523 : 440, 0);
    if (reward) { addNote(659, .1); addNote(784, .2); }
  }

  useEffect(() => {
    const surface = canvas.current;
    const ctx = surface.getContext('2d');
    const motion = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    let elapsed = openingFrame, last = null, animation = 0, hopAt = null, visible = true, phase = '', count = 0;
    function draw(now) {
      if (last !== null && !pausedRef.current && visible) elapsed += Math.min((now - last) / 1000, .1);
      last = now;
      const frame = workshopFrame(elapsed);
      const hop = hopAt === null ? 0 : Math.min(1, (now - hopAt) / 530);
      if (hop === 1) hopAt = null;
      if (ctx) paintWorkshop(ctx, frame, hop);
      if (phase !== frame.phase) {
        phase = frame.phase; setMessage(workshopMessage(frame)[0]);
        if (phase === 'complete') chime(true);
      }
      if (frame.attached > count) chime();
      count = frame.attached;
    }
    function tick(now) {
      animation = 0;
      draw(now);
      if (visible && (!pausedRef.current || hopAt !== null)) schedule();
    }
    function schedule() {
      if (!animation) animation = requestAnimationFrame(tick);
    }
    controls.current = {
      play() { last = null; schedule(); },
      rewind() { elapsed = openingFrame; phase = ''; count = 0; last = null; hopAt = null; draw(performance.now()); },
      hop() {
        if (!motion?.matches) { hopAt = performance.now(); schedule(); }
        chime();
      },
    };
    const onMotion = e => { if (e.matches) setPaused(true); };
    motion?.addEventListener?.('change', onMotion);
    const observer = typeof IntersectionObserver !== 'undefined' ? new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      last = null;
      if (visible) schedule();
    }) : null;
    observer?.observe(surface);
    draw(performance.now());
    if (!pausedRef.current) schedule();
    return () => {
      cancelAnimationFrame(animation);
      observer?.disconnect();
      motion?.removeEventListener?.('change', onMotion);
      void audio.current?.close();
      audio.current = null;
    };
  }, []);

  async function toggleSound() {
    if (enabled.current) {
      enabled.current = false; setSound(false);
      if (audio.current?.state === 'running') await audio.current.suspend().catch(() => {});
      return;
    }
    try {
      const Audio = window.AudioContext ?? window.webkitAudioContext;
      if (!Audio) return;
      audio.current ??= new Audio();
      await audio.current.resume();
      enabled.current = true; setSound(true); chime();
    } catch { enabled.current = false; setSound(false); }
  }

  return <figure className="pixel-game">
    <figcaption><span>The little workshop</span><span>Side table</span></figcaption>
    <button className="pixel-stage" type="button" aria-label="Interact with the pixel builder"
      onClick={() => { controls.current.hop?.(); setMessage('Hey there, builder!'); }}>
      <canvas ref={canvas} width="320" height="240" aria-hidden="true"/>
    </button>
    <div className="pixel-toolbar">
      <p role="status">{message}</p>
      <div className="pixel-controls">
        {(window.AudioContext || window.webkitAudioContext) && <button type="button" aria-label="Workshop sound" aria-pressed={sound} onClick={toggleSound}>
          {sound ? <Volume2 size={15}/> : <VolumeX size={15}/>}<span>Sound {sound ? 'on' : 'off'}</span></button>}
        <button type="button" onClick={() => controls.current.rewind?.()}><RotateCcw size={15}/>Replay</button>
        <button type="button" onClick={() => { setPaused(!paused); if (paused) controls.current.play?.(); }}>
          {paused ? <Play size={15}/> : <Pause size={15}/>} {paused ? 'Play' : 'Pause'}</button>
      </div>
    </div>
  </figure>;
}
