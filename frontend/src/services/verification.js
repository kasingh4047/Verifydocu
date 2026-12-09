import { api } from '../api';

const id = encodeURIComponent;
export const getVerification = (requestId, signal) => api(`/kyc-requests/${id(requestId)}/verification`, { signal });
export const rerunVerification = (requestId) => api(`/kyc-requests/${id(requestId)}/verification/rerun`, { method: 'POST' });
export const getExtractedText = (documentId) => api(`/documents/${id(documentId)}/text`);
