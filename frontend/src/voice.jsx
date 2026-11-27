import { useEffect, useRef, useState } from 'react';
import { AudioLines, Mic, Square, Volume2, VolumeX } from 'lucide-react';
import { Alert, Button } from './ui';

const preferenceKey = 'prakriya.voice.preferences';
const defaultPreferences = { voice: '', rate: 0.9, volume: 1 };
const readUnavailable = 'The browser could not read the instruction aloud. Check that your device has a speech voice installed, or follow the written step.';

function speechChunks(value) {
  const chunks = [];
  let chunk = '';
  for (const word of value.trim().split(/\s+/)) {
    if (chunk && chunk.length + word.length + 1 > 160) { chunks.push(chunk); chunk = ''; }
    chunk += chunk ? ' ' + word : word;
  }
  if (chunk) chunks.push(chunk);
  return chunks;
}

function savedPreferences() {
  try {
    const saved = JSON.parse(localStorage.getItem(preferenceKey)) ?? {};
    return {
      voice: typeof saved.voice === 'string' ? saved.voice : '',
      rate: saved.rate >= 0.6 && saved.rate <= 1.4 ? Number(saved.rate) : defaultPreferences.rate,
      volume: saved.volume >= 0.1 && saved.volume <= 1 ? Number(saved.volume) : defaultPreferences.volume,
    };
  } catch { return defaultPreferences; }
}

export default function VoicePanel({ instruction, stepKey = instruction, onPhrase, disabled, speechPaused = false }) {
  const BrowserRecognition = window.SpeechRecognition ?? window.webkitSpeechRecognition;
  const synthesis = Boolean(window.speechSynthesis && window.SpeechSynthesisUtterance);
  const recognition = useRef(null);
  const handlePhrase = useRef(onPhrase);
  handlePhrase.current = onPhrase;
  const alive = useRef(true);
  const reading = useRef(null);
  const loop = useRef(false);
  const restarting = useRef(null);
  const replying = useRef(false);
  const startLatest = useRef(null);
  const readLatest = useRef(null);
  const pendingPhrase = useRef(null);
  const pendingInstruction = useRef(null);
  const [continuous, setContinuous] = useState(false);
  const [armed, setArmed] = useState(false);
  const [listening, setListening] = useState(false);
  const [speechState, setSpeechState] = useState('');
  const speaking = speechState === 'Reading aloud…' || speechState === 'Starting speech…';
  const [muted, setMuted] = useState(false);
  const [autoRead, setAutoRead] = useState(false);
  const lastInstruction = useRef({ stepKey, instruction });
  const [transcript, setTranscript] = useState('');
  const [reply, setReply] = useState('');
  const [error, setError] = useState('');
  const [text, setText] = useState('');
  const [answering, setAnswering] = useState(false);
  const [preferences, setPreferences] = useState(savedPreferences);
  const [voices, setVoices] = useState([]);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      loop.current = false;
      clearTimeout(restarting.current);
      recognition.current?.abort();
      stopReading('');
    };
  }, []);

  useEffect(() => {
    if (!synthesis) return;
    const engine = window.speechSynthesis;
    const update = () => {
      const available = engine.getVoices?.() ?? [];
      setVoices(available);
      if (available.length) reading.current?.retry?.();
    };
    update();
    engine.addEventListener?.('voiceschanged', update);
    return () => engine.removeEventListener?.('voiceschanged', update);
  }, [synthesis]);

  function updatePreference(name, value) {
    const next = { ...preferences, [name]: value };
    setPreferences(next);
    try { localStorage.setItem(preferenceKey, JSON.stringify(next)); } catch { /* current tab still works */ }
  }

  function rearm() {
    if (!alive.current || !loop.current || recognition.current || replying.current || reading.current ||
        restarting.current !== null) return;
    restarting.current = setTimeout(() => {
      restarting.current = null;
      if (loop.current) startLatest.current();
    }, 300);
  }

  function stopLoop() {
    loop.current = false;
    clearTimeout(restarting.current);
    restarting.current = null;
    setArmed(false);
  }

  function stopReading(state = 'Speech stopped.') {
    const job = reading.current;
    if (!job) return;
    reading.current = null;
    clearTimeout(job.timer);
    window.speechSynthesis.cancel();
    if (alive.current) setSpeechState(state);
  }
  function read(value) {
    if (!value?.trim() || !synthesis || muted || speechPaused) return;
    stopReading('');
    const engine = window.speechSynthesis;
    const chunks = speechChunks(value);
    const job = { index: 0, timer: null, retry: null };
    reading.current = job;
    setError('');
    setSpeechState('Starting speech…');

    function failed() {
      if (reading.current !== job) return;
      stopReading('Speech unavailable.');
      setError(readUnavailable);
      rearm();
    }

    function speakChunk() {
      clearTimeout(job.timer);
      job.retry = null;
      const available = engine.getVoices?.() ?? [];
      const voice = available.find(option => option.voiceURI === preferences.voice)
        ?? available.find(option => option.default && /^en\b/i.test(option.lang))
        ?? available.find(option => /^en\b/i.test(option.lang))
        ?? available.find(option => option.default);
      const next = new SpeechSynthesisUtterance(chunks[job.index]);
      if (voice) { next.voice = voice; next.lang = voice.lang; }
      next.rate = preferences.rate;
      next.volume = preferences.volume;
      job.utterance = next;
      const current = () => reading.current === job && job.utterance === next;
      next.onstart = () => {
        if (!current()) return;
        setSpeechState('Reading aloud…');
        clearTimeout(job.timer);
        job.timer = setTimeout(failed, 30000);
      };
      next.onend = () => {
        if (!current()) return;
        clearTimeout(job.timer);
        job.index += 1;
        if (job.index < chunks.length) { speakChunk(); return; }
        reading.current = null;
        setSpeechState('Speech finished.');
        rearm();
      };
      next.onerror = event => {
        if (!current()) return;
        clearTimeout(job.timer);
        if (['canceled', 'interrupted'].includes(event.error)) {
          reading.current = null;
          setSpeechState('Speech stopped.');
          rearm();
        } else if (!available.length && !job.waitedForVoices) {
          job.waitedForVoices = true;
          job.utterance = null;
          job.retry = speakChunk;
          if (engine.getVoices?.().length) speakChunk();
          else job.timer = setTimeout(failed, 1500);
        } else {
          failed();
        }
      };
      job.timer = setTimeout(failed, 5000);
      try {
        if (engine.paused) engine.resume();
        engine.speak(next);
      } catch { failed(); }
    }

    speakChunk();
  }
  readLatest.current = read;
  useEffect(() => {
    const last = lastInstruction.current;
    if (speechPaused) {
      pendingInstruction.current = null;
      stopReading();
    }
    if (last.stepKey === stepKey && last.instruction === instruction) return;
    lastInstruction.current = { stepKey, instruction };
    pendingInstruction.current = null;
    stopReading();
    if (autoRead && !muted && !replying.current && !speechPaused) {
      if (recognition.current) pendingInstruction.current = instruction;
      else read(instruction);
    }
  }, [stepKey, instruction, autoRead, muted, speechPaused]);

  function toggleGuidance() {
    if (autoRead) {
      setAutoRead(false);
      pendingInstruction.current = null;
      stopReading();
      rearm();
    } else {
      setAutoRead(true);
      if (recognition.current) pendingInstruction.current = instruction;
      else if (!replying.current) read(instruction);
    }
  }

  async function respond(phrase, spoken) {
    if (replying.current) return;
    replying.current = true;
    setTranscript(phrase); setError(''); setAnswering(true);
    try {
      const answer = await handlePhrase.current(phrase);
      if (!alive.current) return;
      setReply(answer);
      if (spoken) readLatest.current(answer);
    } catch (failure) {
      if (alive.current) setError(failure.message);
    } finally {
      replying.current = false;
      if (alive.current) { setAnswering(false); rearm(); }
    }
  }
  function start() {
    if (recognition.current || !BrowserRecognition) return;
    setError(''); stopReading(); setListening(true);
    const engine = new BrowserRecognition();
    recognition.current = engine;
    engine.lang = 'en';
    engine.continuous = false;
    engine.interimResults = true;
    engine.onresult = event => {
      if (!alive.current) return;
      const result = event.results[event.resultIndex];
      setTranscript(result[0].transcript);
      if (result.isFinal) {
        pendingPhrase.current = result[0].transcript;
        engine.stop();
      }
    };
    engine.onerror = event => {
      if (!alive.current || event.error === 'aborted') return;
      if (event.error === 'no-speech' && loop.current) return;
      stopLoop();
      const messages = {
        'not-allowed': 'Microphone permission was denied. Allow microphone access or type your question.',
        'service-not-allowed': 'The browser blocked speech recognition. You can type your question.',
        'audio-capture': 'No microphone was found. You can type your question.',
        'no-speech': 'No speech was detected. Try again or type your question.',
        network: 'The browser speech service could not connect. You can type your question.',
      };
      setError(messages[event.error] ?? 'Speech recognition is unavailable. You can type your question.');
    };
    engine.onend = () => {
      if (recognition.current === engine) recognition.current = null;
      if (!alive.current) return;
      setListening(false);
      const phrase = pendingPhrase.current;
      const queued = pendingInstruction.current;
      pendingPhrase.current = null;
      pendingInstruction.current = null;
      if (phrase) void respond(phrase, true);
      else { if (queued) readLatest.current(queued); rearm(); }
    };
    try { engine.start(); }
    catch {
      recognition.current = null; stopLoop(); setListening(false); setError('Could not start the microphone. You can type your question.');
    }
  }
  startLatest.current = start;
  function toggleMicrophone() {
    if (listening || armed) {
      stopLoop();
      pendingPhrase.current = null;
      pendingInstruction.current = null;
      recognition.current?.abort();
      stopReading();
      return;
    }
    loop.current = continuous;
    setArmed(continuous);
    start();
  }
  const state = listening ? 'Listening…' : answering ? 'Checking this step…' : armed && !speaking ? 'Hands-free on' : speechState || 'Voice ready';
  return <section className="voice-panel">
    <div className="section-line"><h3><AudioLines size={19}/> Hands-free help</h3><span role="status">{BrowserRecognition || synthesis ? state : 'Typed help'}</span></div>
    <div className="button-row">
      {BrowserRecognition && <Button kind={listening || armed ? 'danger' : 'dark'} icon={listening || armed ? Square : Mic}
        disabled={(!listening && !armed) && (answering || disabled)} onClick={toggleMicrophone}>{listening || armed ? 'Stop microphone' : 'Talk to Prakriya'}</Button>}
      {synthesis && <><Button kind="outline" aria-label="Voice guidance" aria-pressed={autoRead}
        disabled={muted || speechPaused} onClick={toggleGuidance}>Voice guidance {autoRead ? 'on' : 'off'}</Button>
        <Button kind="outline" icon={Volume2} disabled={!instruction || muted || listening || speechPaused}
          onClick={() => read(instruction)}>Read this step</Button>
        {speaking && <Button kind="outline" icon={Square} onClick={() => { stopReading(); rearm(); }}>Stop reading</Button>}
        <button className="icon-button" aria-label={muted ? 'Unmute speech' : 'Mute speech'} aria-pressed={muted}
          onClick={() => { if (!muted) { pendingInstruction.current = null; stopReading(); rearm(); } setMuted(!muted); }}>{muted ? <VolumeX size={19}/> : <Volume2 size={19}/>}</button></>}
    </div>
    {synthesis && <details className="voice-preferences"><summary>Voice settings</summary>
      <label>Spoken voice<select value={preferences.voice} onChange={e => updatePreference('voice', e.target.value)}>
        <option value="">Browser default</option>
        {voices.map(voice => <option key={voice.voiceURI} value={voice.voiceURI}>{voice.name} ({voice.lang})</option>)}
      </select></label>
      <label>Speech rate ({preferences.rate}×)<input type="range" min="0.6" max="1.4" step="0.1"
        value={preferences.rate} onChange={e => updatePreference('rate', Number(e.target.value))}/></label>
      <label>Speech volume ({Math.round(preferences.volume * 100)}%)<input type="range" min="0.1" max="1" step="0.1"
        value={preferences.volume} onChange={e => updatePreference('volume', Number(e.target.value))}/></label>
    </details>}
    {BrowserRecognition && <label className="check-label hands-free-option">
      <input type="checkbox" checked={continuous} onChange={event => {
        if (!event.target.checked) stopLoop();
        setContinuous(event.target.checked);
      }}/> Keep listening between replies
    </label>}
    {BrowserRecognition && <p className="muted">Microphone input uses your browser’s speech recognition service.</p>}
    {!BrowserRecognition && <p className="muted">Speech recognition is unavailable in this browser. Use typed help.</p>}
    {!synthesis && <p className="muted">Read-aloud is unavailable in this browser. Follow the written step or use a browser with speech synthesis.</p>}
    <Alert error={error}/>
    {(transcript || reply) && <div className="voice-transcript" aria-live="polite">
      {transcript && <p><b>You</b> {transcript}</p>}{reply && <p><b>Prakriya</b> {reply}</p>}
    </div>}
    <form className="inline-field" onSubmit={event => {
      event.preventDefault();
      if (text.trim()) { respond(text.trim(), false); setText(''); }
    }}>
      <input aria-label="Ask about this step" placeholder="e.g. Which screw do I need?" value={text} onChange={e => setText(e.target.value)}/>
      <Button kind="outline" type="submit" disabled={!text.trim() || listening || armed || answering || disabled}>Ask</Button>
    </form>
  </section>;
}
