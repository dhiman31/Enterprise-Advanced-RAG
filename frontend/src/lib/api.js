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
