// Requests to the local server.
import {message, t} from './i18n.js';
import {state} from './state.js';

const key = new URLSearchParams(location.search).get('k') || '';
export const CONFLICT = 409;            // the open folder changed

export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.status = status;
  }
}

export const address = (path, query = {}) => `/api/${path}?` + new URLSearchParams({k: key, ...query});

async function request(path, query, options) {
  let reply;
  try {
    reply = await fetch(address(path, query), options);
  } catch {
    throw new ApiError(t('app.closed'));
  }
  const data = await reply.json();
  if (!reply.ok) throw new ApiError(message(data.error), reply.status);
  return data;
}

export const get = (path, query = {}) => request(path, query, {});
export const post = (path, body = {}) => request(path, {}, {method: 'POST', body: JSON.stringify(body)});
export const postData = (path, query, data) => request(path, query, {method: 'POST', body: data});

// Recording ids only make sense together with the key of the library they came from.
export const postAboutLibrary = (path, body) => post(path, {lib: state.library.key, ...body});

const POLL_INTERVAL = 400;
// Follows a job until it ends. Returns its last status.
export async function followJob(job, onStatus) {
  for (;;) {
    await new Promise(resolve => setTimeout(resolve, POLL_INTERVAL));
    const status = await get('job', {key: job});
    onStatus(status);
    if (status.state !== 'running') return status;
  }
}
