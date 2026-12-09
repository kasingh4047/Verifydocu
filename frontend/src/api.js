export async function api(path, options = {}) {
  const response = await fetch(`/api${path}`, {
    ...options,
    headers: {
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...options.headers,
    },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = typeof body?.detail === 'string' ? body.detail : 'Please check the entered information.';
    const error = new Error(response.status === 401 ? 'Session expired or not signed in.' : detail);
    error.status = response.status;
    throw error;
  }
  return response.status === 204 ? null : response.json();
}

export function queryString(values) {
  const params = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value !== '' && value != null) params.set(key, value);
  });
  return params.toString();
}

// Upload a file as the raw request body with progress callbacks (fetch has no upload progress).
// Resolves with the parsed JSON response; rejects with an Error carrying `status`.
export function uploadFile(path, file, { onProgress, method = 'POST' } = {}) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open(method, `/api${path}`);
    request.setRequestHeader('Content-Type', file.type || 'application/octet-stream');
    request.setRequestHeader('X-File-Name', encodeURIComponent(file.name));
    request.upload.onprogress = (event) => { if (event.lengthComputable && onProgress) onProgress(Math.round((event.loaded / event.total) * 100)); };
    request.onload = () => {
      let body = null;
      try { body = JSON.parse(request.responseText); } catch { /* non-JSON error */ }
      if (request.status >= 200 && request.status < 300) { resolve(body); return; }
      const error = new Error(typeof body?.detail === 'string' ? body.detail : request.status === 413 ? 'The file is too large.' : 'Upload failed. Please try again.');
      error.status = request.status;
      reject(error);
    };
    request.onerror = () => { const error = new Error('Network error. Check your connection and retry.'); error.status = 0; reject(error); };
    request.send(file);
  });
}
