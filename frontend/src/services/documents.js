import { api } from '../api';

const id = encodeURIComponent;
export const listDocuments = (requestId, signal) => api(`/kyc-requests/${id(requestId)}/documents`, { signal });
export const getDocument = (documentId, signal) => api(`/documents/${id(documentId)}`, { signal });
export const staffUploadPath = (requestId, category) => `/kyc-requests/${id(requestId)}/documents/${id(category)}`;
export const previewUrl = (documentId, versionId, page = 1) => `/api/documents/${id(documentId)}/versions/${id(versionId)}/preview?page=${page}`;
export const downloadUrl = (documentId, versionId) => `/api/documents/${id(documentId)}/versions/${id(versionId)}/download`;
export const decideDocument = (documentId, payload) => api(`/documents/${id(documentId)}/status`, { method: 'POST', body: JSON.stringify(payload) });
export const commentOnDocument = (documentId, body) => api(`/documents/${id(documentId)}/comments`, { method: 'POST', body: JSON.stringify({ body }) });
export const deleteVersion = (documentId, versionId) => api(`/documents/${id(documentId)}/versions/${id(versionId)}`, { method: 'DELETE' });
