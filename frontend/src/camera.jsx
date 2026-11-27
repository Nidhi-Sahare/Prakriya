import { useEffect, useRef, useState } from 'react';
import { Camera } from 'lucide-react';
import { Alert, Button, Pill } from './ui';

const maxCaptureMs = 30000;
let cameraOwner = null;

function cameraError(cause) {
  switch (cause?.name) {
    case 'NotAllowedError':
    case 'SecurityError': return 'Camera access was denied. Allow camera access in your browser’s site settings and try again.';
    case 'NotFoundError': return 'No camera was found. Connect one and try again.';
    case 'NotReadableError':
    case 'AbortError': return 'The camera could not start. Close other apps or tabs using it, then try again.';
    case 'OverconstrainedError': return 'The selected camera is unavailable. Choose the default camera and try again.';
    default: return 'Could not start the camera. Check the connection and try again.';
  }
}

export default function CameraPreview({ onRecording }) {
  const video = useRef(null);
  const session = useRef(null);
  const capture = useRef(null);
  const mounted = useRef(false);
  const [state, setState] = useState('off');
  const [error, setError] = useState('');
  const [devices, setDevices] = useState([]);
  const [deviceId, setDeviceId] = useState('');
  const [recording, setRecording] = useState(false);

  function releaseCamera() {
    const job = session.current;
    session.current = null;
    const activeCapture = capture.current;
    capture.current = null;
    if (activeCapture) {
      clearTimeout(activeCapture.timer);
      if (activeCapture.recorder.state !== 'inactive') activeCapture.recorder.stop();
    }
    if (!job) return;
    for (const track of job.stream?.getTracks() ?? []) {
      track.removeEventListener?.('ended', job.ended);
      track.stop();
    }
    if (video.current) video.current.srcObject = null;
    if (job.stream && cameraOwner === job) cameraOwner = null;
  }

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      releaseCamera();
    };
  }, []);

  function turnOff(message = '') {
    releaseCamera();
    setState('off');
    setRecording(false);
    setError(message);
  }

  async function start() {
    if (session.current || cameraOwner) {
      if (!session.current) setError('Another camera request is still open. Close it, then try again.');
      return;
    }
    const media = navigator.mediaDevices;
    if (!media?.getUserMedia) {
      setError('Camera access requires a supported browser and a secure page such as localhost or HTTPS.');
      return;
    }
    const job = {};
    session.current = job;
    cameraOwner = job;
    setState('starting');
    setError('');
    try {
      const videoOptions = deviceId ? { deviceId: { exact: deviceId } } : { facingMode: { ideal: 'environment' } };
      const stream = await media.getUserMedia({ video: videoOptions, audio: false });
      if (session.current !== job) {
        stream.getTracks().forEach(track => track.stop());
        if (cameraOwner === job) cameraOwner = null;
        return;
      }
      job.stream = stream;
      job.ended = () => {
        if (session.current === job) turnOff('The camera connection ended. Reconnect it and try again.');
      };
      stream.getVideoTracks?.().forEach(track => track.addEventListener?.('ended', job.ended));
      if (video.current) video.current.srcObject = stream;
      setState('on');
      if (media.enumerateDevices) {
        void media.enumerateDevices().then(list => {
          if (session.current === job) setDevices(list.filter(device => device.kind === 'videoinput'));
        }).catch(() => {});
      }
    } catch (cause) {
      if (cameraOwner === job) cameraOwner = null;
      if (session.current === job) turnOff(cameraError(cause));
    }
  }

  function record() {
    if (capture.current) {
      if (capture.current.recorder.state === 'recording') capture.current.recorder.stop();
      return;
    }
    const stream = session.current?.stream;
    if (!stream) return;
    const format = ['video/webm;codecs=vp8', 'video/webm', 'video/mp4'].find(type => MediaRecorder.isTypeSupported(type));
    if (!format) { setError('This browser cannot record a compatible clip. Upload an MP4 or WebM instead.'); return; }

    try {
      const recorder = new MediaRecorder(stream, { mimeType: format, videoBitsPerSecond: 2000000 });
      const job = { recorder, chunks: [], started: performance.now(), timer: null };
      capture.current = job;
      recorder.ondataavailable = event => { if (event.data.size) job.chunks.push(event.data); };
      recorder.onerror = () => {
        if (capture.current === job) turnOff('Camera recording failed. Start the camera and try again, or upload a video.');
      };
      recorder.onstop = () => {
        if (capture.current !== job || !mounted.current) return;
        clearTimeout(job.timer);
        capture.current = null;
        setRecording(false);
        if (performance.now() - job.started < 5500 || !job.chunks.length) {
          setError('Record at least six seconds so the movement can be analyzed.');
          return;
        }
        const extension = format.startsWith('video/webm') ? 'webm' : 'mp4';
        const clip = new File(job.chunks, 'camera-recording.' + extension, { type: recorder.mimeType });
        turnOff();
        onRecording(clip);
      };
      recorder.start();
      job.timer = setTimeout(() => { if (recorder.state === 'recording') recorder.stop(); }, maxCaptureMs);
      setRecording(true);
      setError('');
    } catch {
      capture.current = null;
      setError('Camera recording could not start. Try again, or upload a video.');
    }
  }

  return <section className="camera-panel station-module" aria-label="Live view">
    <div className="section-line"><h3>Live view</h3><Pill value={state === 'on' ? 'active' : 'pending'}>
      {state === 'on' ? 'Local preview' : state === 'starting' ? 'Requesting camera…' : 'Camera off'}</Pill></div>
    <div className="camera-frame">
      <video hidden={state !== 'on'} autoPlay muted playsInline ref={video} aria-label={state === 'on' ? 'Local camera preview' : undefined}/>
      {state !== 'on' && <Camera size={38} strokeWidth={1.3} aria-hidden="true"/>}
    </div>
    <Alert error={error}/>
    <p className="muted">{onRecording ? 'Record six to thirty seconds. Analysis starts when you submit the recording.' : 'Camera preview stays on this device.'}</p>
    {devices.length > 1 && <label>Camera<select disabled={state !== 'off'} value={deviceId} onChange={e => setDeviceId(e.target.value)}>
      <option value="">Default camera</option>{devices.map((device, index) =>
        <option key={device.deviceId} value={device.deviceId}>{device.label || 'Camera ' + (index + 1)}</option>)}
    </select></label>}
    <div className="button-row">
      <Button kind="outline" icon={Camera} type="button" busy={state === 'starting'}
        onClick={state === 'on' ? () => turnOff() : start}>{state === 'on' ? 'Turn camera off' : 'Turn camera on'}</Button>
      {onRecording && state === 'on' && typeof MediaRecorder !== 'undefined' &&
        <Button kind="outline" type="button" onClick={record}>{recording ? 'Stop recording' : 'Record video'}</Button>}
    </div>
    {recording && <p role="status">Recording…</p>}
  </section>;
}
