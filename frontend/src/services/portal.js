import { api } from '../api';

// Customer portal API. Authenticated only by the HttpOnly onboarding cookie set by startSession.
export const startSession = (token) => api('/portal/session', { method: 'POST', body: JSON.stringify({ token }) });
export const endSession = () => api('/portal/session/end', { method: 'POST' });
export const getApplication = (signal) => api('/portal/application', { signal });
export const saveDetails = (details) => api('/portal/application/details', { method: 'PUT', body: JSON.stringify(details) });
export const submitApplication = (version) => api('/portal/application/submit', { method: 'POST', body: JSON.stringify({ consent: true, version }) });
export const portalDocumentUploadPath = (category) => `/portal/documents/${encodeURIComponent(category)}`;
export const portalPreviewUrl = (document) => `/api/portal/documents/${encodeURIComponent(document.id)}/preview?v=${encodeURIComponent(document.current_version?.id || '')}`;
export const deleteDocumentVersion = (documentId, versionId) =>
  api(`/portal/documents/${encodeURIComponent(documentId)}/versions/${encodeURIComponent(versionId)}`, { method: 'DELETE' });
