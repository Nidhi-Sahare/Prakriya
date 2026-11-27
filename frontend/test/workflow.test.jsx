// @vitest-environment jsdom
import { act, cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import Landing from '../src/landing';
import { Dashboard, ProjectView } from '../src/workspace';
import Assembly from '../src/assembly';
import MotionLab, { LocalAnalysis } from '../src/motion-lab';
import CameraPreview from '../src/camera';
import VoicePanel from '../src/voice';
import { LOOP, workshopFrame, workshopMessage } from '../src/pixel-workshop';
import { answerStep, voiceIntent } from '../src/voice-intents';

const response = (value, status = 200) => new Response(JSON.stringify(value), { status });

beforeEach(() => {
  sessionStorage.clear();
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  }
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const project = {
  id: 'project-1', name: 'Oak desk', product: 'Desk', revision: 0, plan_status: 'unprocessed',
  status: 'not_started', updated_at: new Date().toISOString(), files: [],
  plan: { status: 'unprocessed', revision: 0, plan: null, issues: [] },
};

test('landing scrolls to the real workspace and exposes keyboard-accessible pixel controls', async () => {
  const user = userEvent.setup();
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
  render(<Landing><p>Real workspace</p></Landing>);
  expect(screen.getByRole('heading', { level: 1 }).textContent.replace(/\s+/g, ' ')).toBe('Less decoding.More building.');
  expect(screen.getByRole('link', { name: 'Start building' }).getAttribute('href')).toBe('#build-station');
  expect(document.getElementById('build-station')?.textContent).toBe('Real workspace');
  const builder = screen.getByRole('button', { name: 'Interact with the pixel builder' });
  builder.focus();
  await user.keyboard('{Enter}');
  expect(screen.getByRole('status').textContent).toBe('Hey there, builder!');
  await user.click(screen.getByRole('button', { name: 'Pause' }));
  expect(screen.getByRole('button', { name: 'Play' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Replay' }));
  expect(screen.getByRole('status').textContent).toBe('Manual looks complicated.');
  await user.click(screen.getByRole('button', { name: 'Play' }));
  expect(screen.getByRole('button', { name: 'Pause' })).toBeTruthy();
});

test('reduced motion starts paused and replay does not start motion', async () => {
  const user = userEvent.setup();
  vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
  render(<Landing/>);
  expect(screen.getByRole('button', { name: 'Play' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Replay' }));
  expect(screen.getByRole('button', { name: 'Play' })).toBeTruthy();
});

test('pixel story rejects the offcut, attaches five pieces individually, and loops', () => {
  const frames = Array.from({ length: LOOP * 100 }, (_, i) => workshopFrame(i / 100));
  expect(workshopMessage(frames[0])[0]).toBe('Manual looks complicated.');
  expect(frames.some(f => f.phase === 'scan')).toBe(true);
  expect(frames.find(f => f.phase === 'wrong')).toMatchObject({ index: 1, attached: 1, carry: false });
  expect([...new Set(frames.map(f => f.attached))]).toEqual([0, 1, 2, 3, 4, 5]);
  expect([...new Set(frames.filter(f => f.phase === 'fasten').map(f => f.index))]).toEqual([1, 2, 3, 4]);
  expect(frames.at(-1)).toMatchObject({ phase: 'complete', attached: 5 });
  expect(workshopFrame(LOOP)).toEqual(frames[0]);
});

test('dashboard shows exactly three independent demos and creates a real project via the API contract', async () => {
  const user = userEvent.setup();
  const fetcher = vi.fn(async (url, request) => {
    if (request.method === 'POST') return response(project, 201);
    return response([]);
  });
  vi.stubGlobal('fetch', fetcher);
  render(<Dashboard/>);
  const previews = screen.getAllByRole('link', { name: /^Preview / });
  expect(previews).toHaveLength(3);
  expect(new Set(previews.map(link => link.getAttribute('href'))).size).toBe(3);
  expect(screen.getByRole('region', { name: 'Sample builds' }).querySelectorAll('.sample-art img')).toHaveLength(3);
  await user.click(screen.getByText('Try a guided build'));
  expect(screen.getAllByRole('button', { name: /^Start The/ })).toHaveLength(3);
  expect(screen.getByRole('img', { name: /fitting a leg/ }).getAttribute('src')).toBe('/media/lack-side-table-dev3.webp');
  expect(await screen.findByText('No projects yet')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'New project' }));
  const form = within(screen.getByRole('dialog'));
  await user.type(form.getByLabelText('Project name'), 'Oak desk');
  await user.type(form.getByLabelText('Furniture name'), 'Desk');
  await user.click(form.getByRole('button', { name: 'Create project' }));
  expect(fetcher.mock.calls.find(([, options]) => options.method === 'POST')[0]).toBe('/api/projects');
  expect(JSON.parse(fetcher.mock.calls.find(([, options]) => options.method === 'POST')[1].body).name).toBe('Oak desk');
  expect(window.location.hash).toBe('#/projects/project-1');
});

test('dashboard can retry after a backend error', async () => {
  const user = userEvent.setup();
  const fetcher = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValue(response([]));
  vi.stubGlobal('fetch', fetcher);
  render(<Dashboard/>);
  expect(await screen.findByRole('alert')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Try again' }));
  expect(await screen.findByText('No projects yet')).toBeTruthy();
});

test('manual upload and processing render real returned provenance and preserve non-model fallback', async () => {
  const user = userEvent.setup();
  const documents = [{
    file_id: 'file-1', filename: 'manual.pdf', pages: [{
      page: 1, pdf_text: 'Attach panel A.', ocr_text: '', ocr_status: 'not_needed', diagrams: [{ id: 'd1', kind: 'page_render' }], warnings: [],
    }],
  }];
  let data = { ...project }, content = { documents: [], analysis: null };
  const fetcher = vi.fn(async (url, request) => {
    if (url.endsWith('/files') && request.method === 'POST') {
      data = { ...data, files: [{ id: 'file-1', filename: 'manual.pdf', size: 1200, processed: false }] };
      expect(request.body.getAll('files')).toHaveLength(1);
      return response(data.files, 201);
    }
    if (url.endsWith('/process')) {
      content = { documents, analysis: { status: 'not_configured', message: 'Configure a local model.' } };
      data.files[0].processed = true;
      return response(content);
    }
    return response(url.endsWith('/content') ? content : data);
  });
  vi.stubGlobal('fetch', fetcher);
  render(<ProjectView id="project-1"/>);
  await user.upload(await screen.findByLabelText('Choose manuals'), new File(['%PDF'], 'manual.pdf', { type: 'application/pdf' }));
  await user.click(screen.getByRole('button', { name: 'Upload 1' }));
  await user.click(await screen.findByRole('button', { name: 'Generate AI draft' }));
  expect(await screen.findByText('Local model not configured')).toBeTruthy();
  expect(await screen.findByText('Attach panel A.')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Write or edit a plan manually' })).toBeTruthy();
});

test('plan editor saves a draft with its revision, reviews it, and approves it', async () => {
  const user = userEvent.setup();
  let plan;
  const fetcher = vi.fn(async (url, request) => {
    if (url.endsWith('/content')) return response({ documents: [] });
    if (url.endsWith('/vocab')) return response({ model_verbs: ['attach'] });
    if (request.method === 'PUT') {
      expect(url.endsWith('revision=0')).toBe(true);
      plan = JSON.parse(request.body);
      return response({ status: 'draft', revision: 1, plan, issues: [] });
    }
    if (url.includes('/review?')) return response({ status: 'reviewed', revision: 2, plan, issues: [] });
    if (url.includes('/approve?')) return response({ status: 'approved', revision: 3, plan, issues: [] });
    return response(project);
  });
  vi.stubGlobal('fetch', fetcher);
  render(<ProjectView id="project-1" tab="plan"/>);
  await user.click(await screen.findByRole('button', { name: 'Add step' }));
  await user.type(screen.getByLabelText('Instruction'), 'Fit the left panel.');
  await user.click(screen.getByRole('button', { name: 'Save draft' }));
  await user.click(await screen.findByRole('button', { name: 'Mark reviewed' }));
  await user.click(await screen.findByRole('button', { name: 'Approve plan' }));
  expect(await screen.findByRole('button', { name: 'Start guided build' })).toBeTruthy();
  expect(plan.steps[0].instruction).toBe('Fit the left panel.');
});

const step = { step_id: 1, instruction: 'Attach panel A.', parts: ['A'], hardware: ['S1'], tools: ['Hex key'],
  prerequisites: [], warnings: ['Check the diagram.'], source_pages: [2], source_refs: [],
  orientation: 'Tab upwards.', expected_actions: [], };
const plan = { product: 'Oak desk', parts: [{ id: 'A', name: 'Panel' }], hardware: [{ id: 'S1', name: 'Short screw' }],
  tools: [{ name: 'Hex key' }], warnings: [], steps: [step] };
const current = { ...step, tracking: 'manual', state: 'needs_confirmation' };
const active = { session_id: 's1', status: 'active', plan: { plan_id: 'project-1' }, steps: [current], current_step: current,
  confirmation: { required: true }, guidance: null, can_back: false, can_undo: false };

test('assembly resumes the saved step, answers a contextual question, and records explicit completion', async () => {
  const user = userEvent.setup();
  const fetcher = vi.fn(async (url, request) => {
    if (url.endsWith('/plan')) return response(plan);
    if (url.endsWith('/events')) return response({ events: [{ seq: 1, t: null, kind: 'confirm', step_id: 1 }], recent_observations: [] });
    if (request.method === 'POST') return response({
      state: { ...active, status: 'completed', current_step: null, steps: [{ ...current, state: 'completed' }], confirmation: { required: false } },
    });
    return response(active);
  });
  vi.stubGlobal('fetch', fetcher);
  render(<Assembly id="s1" project="project-1"/>);
  expect(await screen.findByRole('heading', { name: 'Attach panel A.' })).toBeTruthy();
  const ask = screen.getByRole('textbox', { name: 'Ask about this step' });
  await user.type(ask, 'Which screw do I need?');
  await user.click(screen.getByRole('button', { name: 'Ask' }));
  expect(await screen.findByText(/Hardware listed for this step/)).toBeTruthy();
  await user.type(ask, 'Next step.');
  await user.click(screen.getByRole('button', { name: 'Ask' }));
  expect(await screen.findByText(/First check the current step/)).toBeTruthy();
  expect(fetcher.mock.calls.every(([, options]) => options.method !== 'POST')).toBe(true);
  await user.click(screen.getByRole('button', { name: 'Confirm completion' }));
  expect(await screen.findByRole('heading', { name: 'Build complete.' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Session history' }));
  expect(await screen.findByText('Confirm')).toBeTruthy();
});

test('motion lab shows real reference footage and keeps video controls out of scripted-only builds', async () => {
  const user = userEvent.setup();
  const manifest = {
    'side-table': { video: '/media/lack-side-table-dev3.mp4', poses: '/media/side-table.poses.json', source: 'IKEA ASM reference footage',
      reference: { credit: 'Dataset credit', dataset: 'https://ikeaasm.github.io/', license: 'https://creativecommons.org/licenses/by-nc/4.0/' } },
    bookshelf: {},
  };
  vi.stubGlobal('fetch', vi.fn(async url => response(url.endsWith('/media/recordings.json') ? manifest :
    url.endsWith('.poses.json') ? { frames: [{ t: 0, landmarks: Array(33).fill(null) }] } : { available: false })));
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
  const view = render(<MotionLab sampleId="side-table"/>);
  expect(await screen.findByText('IKEA ASM reference footage')).toBeTruthy();
  expect(view.container.querySelector('video').getAttribute('src')).toBe('/media/lack-side-table-dev3.mp4');
  await user.click(screen.getByRole('button', { name: 'Movement trails' }));
  expect(screen.getByRole('heading', { name: 'Movement trails' })).toBeTruthy();
  expect(screen.getByText(/This reference recording plays independently/)).toBeTruthy();
  view.rerender(<MotionLab sampleId="bookshelf"/>);
  expect(await screen.findByText('This build has scripted steps only.')).toBeTruthy();
  expect(view.container.querySelector('video')).toBeNull();
  expect(screen.getByRole('region', { name: 'Build timeline' })).toBeTruthy();
});

test('the saved PAPNet demo loads and seeks genuine pose results without requesting inference', async () => {
  const file = resolve(dirname(fileURLToPath(import.meta.url)), '../public/media/papnet-lack-side-table.json');
  const data = JSON.parse(readFileSync(file, 'utf8'));
  const fetch = vi.fn(async () => response(data));
  vi.stubGlobal('fetch', fetch);
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
  const user = userEvent.setup();
  render(<MotionLab sampleId="papnet"/>);
  expect(await screen.findByRole('img', { name: 'Reconstructed upper-body pose from tracked joints' })).toBeTruthy();
  expect(screen.queryByRole('video')).toBeNull();
  expect(screen.getByText(/End estimate 91%/)).toBeTruthy();
  const event = data.analysis.events.find(event => event.start_s > 1);
  await user.click(screen.getByRole('button', { name: event.explanation }));
  expect(Number(screen.getByRole('slider').value)).toBeCloseTo(event.start_s, 4);
  await user.click(screen.getByRole('button', { name: 'Reset' }));
  expect(Number(screen.getByRole('slider').value)).toBe(0);
  expect(fetch).toHaveBeenCalledExactlyOnceWith('/media/papnet-lack-side-table.json', expect.objectContaining({ method: 'GET' }));
});

test('voice intents distinguish tools, explicit commands, and unverified physical correctness', () => {
  expect(voiceIntent('Which screwdriver?')).toBe('tools');
  expect(voiceIntent('Pause assembly.')).toBe('pause');
  expect(voiceIntent('What do I do next?')).toBe('instruction');
  expect(voiceIntent('Go back.')).toBe('back');
  expect(voiceIntent('Confirm step.')).toBe('confirm');
  expect(voiceIntent('Please do not confirm this step')).toBe('unknown');
  expect(answerStep(voiceIntent('Am I doing this correctly?'), step, plan, active)).toContain('cannot verify');
  expect(answerStep('source', step, plan, active)).toContain('page 2');
});

test('hands-free recognition pauses while speaking, then rearms until explicitly stopped', async () => {
  const user = userEvent.setup();
  const engines = [];
  const spoken = [];
  class Recognition {
    constructor() { engines.push(this); }
    start() {}
    stop() { this.onend?.(); }
    abort() { this.onend?.(); }
  }
  class Utterance { constructor(text) { this.text = text; } }
  vi.stubGlobal('SpeechRecognition', Recognition);
  vi.stubGlobal('SpeechSynthesisUtterance', Utterance);
  vi.stubGlobal('speechSynthesis', { speak: value => spoken.push(value), cancel: () => {} });
  vi.stubGlobal('fetch', vi.fn(async url => response(url.endsWith('/plan') ? plan : active)));
  render(<Assembly id="s1" project="project-1"/>);
  await user.click(await screen.findByLabelText('Keep listening between replies'));
  await user.click(screen.getByRole('button', { name: 'Talk to Prakriya' }));
  expect(engines).toHaveLength(1);
  engines[0].onresult({ resultIndex: 0, results: [{ isFinal: true, 0: { transcript: 'Repeat this step' } }] });
  expect(await screen.findByText('Repeat this step')).toBeTruthy();
  expect(spoken[0].text).toContain('Attach panel A.');
  expect(engines).toHaveLength(1);
  spoken[0].onend();
  await vi.waitFor(() => expect(engines).toHaveLength(2));
  await user.click(screen.getByRole('button', { name: 'Stop microphone' }));
  expect(screen.getByRole('button', { name: 'Talk to Prakriya' })).toBeTruthy();
});


test('live view starts, stops, and releases a camera stream', async () => {
  const user = userEvent.setup();
  const stop = vi.fn();
  const getUserMedia = vi.fn(async () => ({ getTracks: () => [{ stop }] }));
  const existing = Object.getOwnPropertyDescriptor(navigator, 'mediaDevices');
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia } });
  try {
    const panel = render(<CameraPreview/>);
    await user.click(screen.getByRole('button', { name: 'Turn camera on' }));
    expect(await screen.findByLabelText('Local camera preview')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Turn camera off' }));
    expect(stop).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole('button', { name: 'Turn camera on' }));
    await screen.findByLabelText('Local camera preview');
    panel.unmount();
    expect(stop).toHaveBeenCalledTimes(2);
    expect(getUserMedia).toHaveBeenCalledWith({ video: { facingMode: { ideal: 'environment' } }, audio: false });
  } finally {
    if (existing) Object.defineProperty(navigator, 'mediaDevices', existing);
    else delete navigator.mediaDevices;
  }
});

test('voice guidance reads a new step while enabled and stops when turned off', async () => {
  const user = userEvent.setup();
  const speak = vi.fn(), cancel = vi.fn();
  vi.stubGlobal('SpeechSynthesisUtterance', class { constructor(text) { this.text = text; } });
  vi.stubGlobal('speechSynthesis', { speak, cancel });
  const onPhrase = vi.fn();
  const { rerender } = render(<VoicePanel instruction="Fit the first leg." onPhrase={onPhrase}/>);
  await user.click(screen.getByRole('button', { name: 'Voice guidance' }));
  expect(speak.mock.calls[0][0].text).toBe('Fit the first leg.');
  rerender(<VoicePanel instruction="Stand the table upright." onPhrase={onPhrase}/>);
  expect(speak.mock.calls[1][0].text).toBe('Stand the table upright.');
  await user.click(screen.getByRole('button', { name: 'Voice guidance' }));
  rerender(<VoicePanel instruction="Check the surface." onPhrase={onPhrase}/>);
  expect(speak).toHaveBeenCalledTimes(2);
  expect(cancel).toHaveBeenCalled();
});

test('read aloud retries when voices arrive and cancels stale callbacks on restart and pause', async () => {
  const user = userEvent.setup();
  const engine = Object.assign(new EventTarget(), { getVoices: vi.fn(() => []), speak: vi.fn(), cancel: vi.fn() });
  vi.stubGlobal('speechSynthesis', engine);
  vi.stubGlobal('SpeechSynthesisUtterance', class { constructor(text) { this.text = text; } });
  const instruction = 'Fit the first leg. Check the bracket and tighten both screws.';
  const { rerender } = render(<VoicePanel instruction={instruction}/>);
  const read = screen.getByRole('button', { name: 'Read this step' });
  await user.click(read);
  const first = engine.speak.mock.calls[0][0];
  expect(first.voice).toBeUndefined();
  await act(() => first.onerror({ error: 'synthesis-unavailable' }));
  const german = { name: 'German', voiceURI: 'de', lang: 'de-DE', default: true };
  const english = { name: 'English', voiceURI: 'en', lang: 'en-GB' };
  engine.getVoices.mockReturnValue([german, english]);
  await act(() => engine.dispatchEvent(new Event('voiceschanged')));
  const second = engine.speak.mock.calls[1][0];
  expect(second.voice).toBe(english);
  expect(second.text).toBe(instruction);
  await act(() => second.onstart());
  expect(screen.getByRole('status').textContent).toBe('Reading aloud…');
  await user.click(read);
  expect(engine.cancel).toHaveBeenCalledTimes(1);
  await act(() => second.onend());
  expect(screen.getByRole('status').textContent).toBe('Starting speech…');
  rerender(<VoicePanel instruction={instruction} speechPaused/>);
  expect(engine.cancel).toHaveBeenCalledTimes(2);
  expect(screen.getByRole('status').textContent).toBe('Speech stopped.');
  expect(read.disabled).toBe(true);
});

test('camera releases a stream that arrives after navigation and reports a busy device on retry', async () => {
  const user = userEvent.setup();
  const stop = vi.fn();
  let complete;
  const getUserMedia = vi.fn().mockImplementationOnce(() => new Promise(resolve => { complete = resolve; }))
    .mockRejectedValueOnce(new DOMException('Busy', 'NotReadableError'));
  const existing = Object.getOwnPropertyDescriptor(navigator, 'mediaDevices');
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia } });
  try {
    const first = render(<CameraPreview/>);
    await user.click(screen.getByRole('button', { name: 'Turn camera on' }));
    first.unmount();
    await act(async () => complete({ getTracks: () => [{ stop }] }));
    expect(stop).toHaveBeenCalledTimes(1);
    render(<CameraPreview/>);
    await user.click(screen.getByRole('button', { name: 'Turn camera on' }));
    expect((await screen.findByRole('alert')).textContent).toContain('Close other apps or tabs');
  } finally {
    if (existing) Object.defineProperty(navigator, 'mediaDevices', existing);
    else delete navigator.mediaDevices;
  }
});

test('upload rejects invalid files and supports retry after a backend analysis error', async () => {
  const user = userEvent.setup({ applyAccept: false });
  const fetch = vi.fn(async () => response({ available: true, tasks: ['Lack_Side_Table'] }));
  vi.stubGlobal('fetch', fetch);
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL() { return 'blob:audit'; }
    static revokeObjectURL() {}
  });
  render(<LocalAnalysis/>);
  const upload = await screen.findByLabelText(/Video \(MP4/);
  const analyze = screen.getByRole('button', { name: 'Analyze video', exact: true });
  await user.upload(upload, new File(['fixture'], 'notes.txt'));
  expect(screen.getByRole('alert').textContent).toContain('Choose an MP4, MOV, or WebM');
  expect(analyze.disabled).toBe(true);
  expect(fetch).toHaveBeenCalledTimes(1);
  await user.upload(upload, new File(['fixture'], 'sample.mp4'));
  await user.selectOptions(screen.getByRole('combobox'), 'Lack_Side_Table');
  fetch.mockResolvedValueOnce(response({ detail: { message: 'No person was detected in most of the video.' } }, 422));
  await user.click(analyze);
  expect((await screen.findByRole('alert')).textContent).toContain('No person was detected');
  expect(analyze.disabled).toBe(false);
  await user.upload(upload, new File(['fixture'], 'another.webm'));
  expect(screen.queryByRole('alert')).toBeNull();
  fetch.mockResolvedValueOnce(response({ times: [], joints: [] }));
  await user.click(analyze);
  expect((await screen.findByRole('alert')).textContent).toContain('incomplete video results');
  const [path, options] = fetch.mock.lastCall;
  expect(path).toBe('/api/vision/analyze?task=Lack_Side_Table');
  expect(options.body.get('files').name).toBe('another.webm');
});
