const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/+$/, '');
const API_BASE_MISSING_IN_PRODUCTION = import.meta.env.PROD && !API_BASE;

export class ApiError extends Error {
  constructor(message, status = 0, payload = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.payload = payload;
  }
}

function getErrorMessage(payload, status) {
  const detail = payload?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map((item) => item.msg || JSON.stringify(item)).join(' · ');
  }
  if (detail && typeof detail === 'object') return JSON.stringify(detail);
  return `Request failed (${status}). Please try again or contact the workspace administrator.`;
}

export async function apiRequest(path, { token, method = 'GET', body, headers = {}, signal } = {}) {
  if (API_BASE_MISSING_IN_PRODUCTION) {
    throw new ApiError(
      'The frontend is missing VITE_API_BASE_URL. Configure it to your HTTPS backend URL in the hosting provider and rebuild.',
    );
  }

  const requestHeaders = { Accept: 'application/json', ...headers };
  if (token) requestHeaders.Authorization = `Bearer ${token}`;

  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;
  if (body !== undefined && !isFormData && !requestHeaders['Content-Type']) {
    requestHeaders['Content-Type'] = 'application/json';
  }

  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      headers: requestHeaders,
      body: body === undefined ? undefined : isFormData ? body : JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new ApiError('Cannot reach the API. Check the backend URL, backend availability, and CORS configuration.');
  }

  const contentType = response.headers.get('content-type') || '';
  const payload = contentType.includes('application/json')
    ? await response.json().catch(() => null)
    : await response.text().catch(() => '');

  if (!response.ok) {
    if (response.status === 401 && token) {
      window.dispatchEvent(new CustomEvent('atlas:auth-expired'));
    }
    throw new ApiError(
      typeof payload === 'string' ? payload || `Request failed (${response.status}).` : getErrorMessage(payload, response.status),
      response.status,
      payload,
    );
  }
  return payload;
}

/**
 * POST to the chat streaming endpoint and parse Server-Sent Events from the
 * response body. This uses fetch rather than EventSource because the API uses
 * bearer-token authentication and a JSON POST body.
 */
export async function streamChat({ token, body, onEvent, signal } = {}) {
  if (API_BASE_MISSING_IN_PRODUCTION) {
    throw new ApiError(
      'The frontend is missing VITE_API_BASE_URL. Configure it to your HTTPS backend URL in the hosting provider and rebuild.',
    );
  }

  const requestHeaders = {
    Accept: 'text/event-stream',
    'Content-Type': 'application/json',
  };
  if (token) requestHeaders.Authorization = `Bearer ${token}`;

  let response;
  try {
    response = await fetch(`${API_BASE}/api/v1/chat/stream`, {
      method: 'POST',
      headers: requestHeaders,
      body: JSON.stringify(body ?? {}),
      signal,
    });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new ApiError('Cannot reach the API. Check the backend URL, backend availability, and CORS configuration.');
  }

  if (!response.ok) {
    const contentType = response.headers.get('content-type') || '';
    const payload = contentType.includes('application/json')
      ? await response.json().catch(() => null)
      : await response.text().catch(() => '');
    if (response.status === 401 && token) {
      window.dispatchEvent(new CustomEvent('atlas:auth-expired'));
    }
    throw new ApiError(
      typeof payload === 'string'
        ? payload || `Request failed (${response.status}).`
        : getErrorMessage(payload, response.status),
      response.status,
      payload,
    );
  }

  const responseContentType = response.headers.get('content-type') || '';
  if (!responseContentType.includes('text/event-stream')) {
    const payload = await response.text().catch(() => '');
    throw new ApiError(
      payload || `Expected a streaming response but received ${responseContentType || 'an unknown content type'}.`,
      response.status,
    );
  }

  if (!response.body || typeof response.body.getReader !== 'function') {
    throw new ApiError('This browser cannot read streaming responses. Please use a recent version of Chrome, Edge, Firefox, or Safari.');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  let completedPayload = null;
  let streamError = null;

  const dispatchFrame = (frame) => {
    if (!frame || frame.startsWith(':')) return;
    let eventName = 'message';
    const dataLines = [];

    for (const line of frame.split('\n')) {
      if (!line || line.startsWith(':')) continue;
      const separator = line.indexOf(':');
      const field = separator === -1 ? line : line.slice(0, separator);
      let value = separator === -1 ? '' : line.slice(separator + 1);
      if (value.startsWith(' ')) value = value.slice(1);
      if (field === 'event') eventName = value || 'message';
      if (field === 'data') dataLines.push(value);
    }

    if (!dataLines.length) return;
    const rawData = dataLines.join('\n');
    let data;
    try {
      data = JSON.parse(rawData);
    } catch {
      data = { message: rawData };
    }

    if (eventName === 'complete') completedPayload = data;
    if (eventName === 'error') streamError = new ApiError(
      data?.message || 'The answer stream failed. Please try again.',
    );
    onEvent?.({ event: eventName, data });
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (value) buffer += decoder.decode(value, { stream: !done });
      if (done) buffer += decoder.decode();
      buffer = buffer.replace(/\r\n/g, '\n');

      let boundary = buffer.indexOf('\n\n');
      while (boundary !== -1) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        dispatchFrame(frame);
        boundary = buffer.indexOf('\n\n');
      }

      if (done) {
        if (buffer.trim()) dispatchFrame(buffer);
        break;
      }
    }
  } finally {
    reader.releaseLock();
  }

  if (streamError) throw streamError;
  if (!completedPayload) {
    throw new ApiError('The connection ended before Atlas finished the answer. Your question may have been saved; please check the conversation and retry if needed.');
  }
  return completedPayload;
}

export const formatBytes = (bytes = 0) => {
  if (!Number.isFinite(Number(bytes))) return '—';
  const value = Number(bytes);
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
};

export const formatDate = (value) => {
  if (!value) return '—';
  const date = new Date(value.includes?.('Z') || value.includes?.('+') ? value : `${value}Z`);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
};
