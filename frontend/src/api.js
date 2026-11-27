export const projectPath = id => '/api/projects/' + encodeURIComponent(id);
export const sessionPath = id => '/api/assembly/sessions/' + encodeURIComponent(id);
export const assetUrl = (project, diagram) => projectPath(project) + '/diagrams/' + encodeURIComponent(diagram);

export async function api(path, { method = 'GET', data, signal } = {}) {
  const form = data instanceof FormData;
  let response;
  try {
    response = await fetch(path, {
      method, signal, headers: data !== undefined && !form ? { 'Content-Type': 'application/json' } : undefined,
      body: form ? data : data === undefined ? undefined : JSON.stringify(data),
    });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Error('Could not reach Prakriya. Check that the local server is running.');
  }
  if (response.status === 204) return null;
  const value = await response.json().catch(() => null);
  if (response.ok && value !== null) return value;
  const detail = value?.detail;
  const message = Array.isArray(detail)
    ? detail.map(item => item.loc.slice(1).join('.') + ' — ' + item.msg).join('\n')
    : detail?.message ?? (typeof detail === 'string' ? detail : 'The server could not complete this request.');
  throw Object.assign(new Error(message), { status: response.status, code: detail?.code, issues: detail?.issues });
}
