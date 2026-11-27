import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { createServer } from 'node:net';
import { createServer as createVite } from 'vite';

async function availablePort() {
  const listener = createServer();
  await new Promise((resolve, reject) => listener.once('error', reject).listen(0, '127.0.0.1', resolve));
  const { port } = listener.address();
  await new Promise(resolve => listener.close(resolve));
  return port;
}

let api;
if (!process.env.PRAKRIYA_API_TARGET) {
  const port = await availablePort();
  const venv = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python';
  const python = process.env.PRAKRIYA_PYTHON ?? (existsSync(venv) ? venv : 'python');
  process.env.PRAKRIYA_API_TARGET = 'http://127.0.0.1:' + port;
  api = spawn(python, ['-m', 'uvicorn', 'prakriya.api.app:app', '--host', '127.0.0.1', '--port', String(port)],
    { stdio: 'inherit', env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' } });
  api.on('error', error => console.error('Could not launch Prakriya API:', error.message));
}

const args = process.argv.slice(2);
const portFlag = args.indexOf('--port');
const hostFlag = args.indexOf('--host');
const port = Number(portFlag >= 0 ? args[portFlag + 1] : process.env.PORT ?? 5173);
const host = hostFlag >= 0 ? args[hostFlag + 1] : process.env.PRAKRIYA_WEB_HOST;
const vite = await createVite({ server: { port, ...(host ? { host } : {}) } });
const stop = async () => {
  api?.kill();
  await vite.close();
  process.exit(0);
};
process.on('SIGINT', stop);
process.on('SIGTERM', stop);
try {
  await vite.listen();
  vite.printUrls();
} catch (error) {
  api?.kill();
  throw error;
}
