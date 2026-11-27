import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { once } from 'node:events';
import { createServer as createVite } from 'vite';
import { api, projectPath, sessionPath, assetUrl } from '../frontend/src/api.js';
import { demos, recordingPreviews, sampleObservations } from '../frontend/src/demos.js';

const folder = await mkdtemp(join(tmpdir(), 'prakriya-frontend-'));
const venv = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python';
const python = process.env.PRAKRIYA_PYTHON ?? (existsSync(venv) ? venv : 'python');
const launch = `
from pathlib import Path
import sys
import uvicorn
from prakriya.api.app import create_app
from prakriya.settings import load_settings
folder = Path(sys.argv[1])
config = load_settings()
config["storage"].update(session_db=folder / "test.sqlite3", project_files=folder / "files")
config["ocr"]["enabled"] = False
config["llm"].update(text_model=None, vision_model=None)
uvicorn.run(create_app(config), host="127.0.0.1", port=0)
`;
let processHandle;
let vite;

async function start() {
  processHandle = spawn(python, ['-c', launch, folder], {
    stdio: ['ignore', 'ignore', 'pipe'], env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' },
  });
  return new Promise((resolve, reject) => {
    let output = '';
    const timeout = setTimeout(() => reject(new Error('FastAPI did not start: ' + output)), 15000);
    const finish = result => { clearTimeout(timeout); return result; };
    processHandle.on('error', error => finish(reject(error)));
    processHandle.on('exit', code => finish(reject(new Error('FastAPI exited: ' + code + '\n' + output))));
    processHandle.stderr.on('data', chunk => {
      output += chunk;
      const result = output.match(/Uvicorn running on (http:\/\/127\.0\.0\.1:\d+)/);
      if (result) finish(resolve(result[1]));
    });
  });
}
async function stop() {
  if (vite) { await vite.close(); vite = null; }
  if (processHandle && processHandle.exitCode === null && processHandle.signalCode === null && processHandle.pid) {
    const done = once(processHandle, 'exit');
    processHandle.kill();
    await done;
  }
}

async function startWithFrontend() {
  process.env.PRAKRIYA_API_TARGET = await start();
  vite = await createVite({ server: { host: '127.0.0.1', port: 0 } });
  await vite.listen();
  const { port } = vite.httpServer.address();
  const root = 'http://127.0.0.1:' + port;
  const page = await fetch(root + '/');
  assert.match(await page.text(), /<title>Prakriya/);
  const module = await fetch(root + '/src/demos.js');
  assert.equal(module.status, 200);
  const samplePath = (await module.text()).match(/from "([^"]*side_table_plan\.json[^"]*)"/)?.[1];
  assert.ok(samplePath, 'Vite resolves the repository example plan');
  assert.equal((await fetch(root + samplePath)).status, 200);
  const recordings = await fetch(root + '/media/recordings.json');
  const library = await recordings.json();
  assert.deepEqual(new Set(Object.keys(library)), new Set([...demos, ...recordingPreviews].map(sample => sample.id)));
  assert.equal(new Set(recordingPreviews.map(preview => library[preview.id].video)).size, 3);
  await Promise.all(recordingPreviews.map(async preview => {
    for (const [path, contentType] of [[library[preview.id].video, 'video/mp4'], ['/media/' + preview.still, 'image/webp']]) {
      const media = await fetch(root + path, { method: 'HEAD' });
      assert.equal(media.status, 200);
      assert.match(media.headers.get('content-type') ?? '', new RegExp('^' + contentType));
    }
  }));
  return root;
}

try {
  let root = await startWithFrontend();
  const get = path => api(root + path);
  const post = (path, data) => api(root + path, { method: 'POST', data });

  const project = await post('/api/projects', { name: 'Frontend check', product: 'Shelf' });
  const base = projectPath(project.id);
  const image = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAADAAAAAgCAIAAADbtmxLAAAAP0lEQVR4nO3OIQHAIAAAQaB/xRVAEWF+5iUTdwlunv2MP1m3A19CRagIFaEiVISKUBEqQkWoCBWhIlSEilB5AYiiAvdy3NBdAAAAAElFTkSuQmCC', 'base64');
  const upload = new FormData();
  upload.append('files', new Blob([image], { type: 'image/png' }), 'sample.png');
  assert.equal((await post(base + '/files', upload)).length, 1);
  const processed = await post(base + '/process', { generate_plan: true });
  assert.equal(processed.analysis.status, 'not_configured');
  assert.equal(processed.documents[0].pages[0].ocr_status, 'disabled');
  const diagram = processed.documents[0].pages[0].diagrams[0].id;
  assert.equal((await fetch(root + assetUrl(project.id, diagram))).headers.get('Content-Type'), 'image/jpeg');
  const draft = await api(root + base + '/plan?revision=' + processed.plan.revision, {
    method: 'PUT', data: {
      plan_id: project.id, product: 'Shelf', steps: [{ step_id: 1, instruction: 'Align the side panel.',
        expected_actions: [{ verb: 'align' }],
        source_refs: [{ file_id: processed.documents[0].file_id, page: 1, diagram_id: diagram }] }],
    },
  });
  const reviewed = await post(base + '/plan/review?revision=' + draft.revision);
  await post(base + '/plan/approve?revision=' + reviewed.revision);
  const created = await post(base + '/sessions', { manual_only: true });
  const session = sessionPath(created.state.session_id);
  const started = await post(session + '/start');
  assert.equal(started.state.current_step.tracking, 'manual');
  assert.equal((await get(session + '/plan')).steps[0].source_refs[0].diagram_id, diagram);

  await stop();
  root = await startWithFrontend();
  assert.deepEqual((await get(base + '/resume')).session_state, started.state);
  assert.equal((await post(session + '/confirm')).state.status, 'completed');
  assert.equal((await get('/api/projects'))[0].status, 'completed');
  assert.ok((await get(session + '/events')).events.some(event => event.kind === 'confirm'));

  for (const sample of demos) {
    const createdDemo = await post('/api/assembly/sessions', { plan: sample.plan });
    const demoSession = sessionPath(createdDemo.state.session_id);
    let { state } = await post(demoSession + '/start');
    for (let i = 0; i < sample.plan.steps.length; i += 1) {
      const observations = sampleObservations(state.current_step, state.last_observation_t);
      const replay = await post(demoSession + '/observations', { observations });
      assert.equal(replay.state.confirmation.required, true, sample.id + ' step ' + (i + 1));
      ({ state } = await post(demoSession + '/confirm'));
    }
    assert.equal(state.status, 'completed');
  }
  assert.equal((await get(base + '/sessions')).length, 1);
  console.log('Frontend proxy and HTTP workflow passed: upload, extraction fallback, diagrams, revisioned approval, persisted resume, history, and all three scripted builds.');
} finally {
  await stop();
  await rm(folder, { recursive: true, force: true });
}
