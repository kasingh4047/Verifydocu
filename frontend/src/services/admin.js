import { api, queryString } from '../api';

const id = encodeURIComponent;
const send = (method, path, body) => api(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

// Review
export const getReviewQueue = (params, signal) => api(`/review-queue?${queryString(params)}`, { signal });
export const getReviewState = (requestId, signal) => api(`/kyc-requests/${id(requestId)}/review`, { signal });
export const recordDecision = (requestId, payload) => send('POST', `/kyc-requests/${id(requestId)}/decision`, payload);
export const addRequestComment = (requestId, body) => send('POST', `/kyc-requests/${id(requestId)}/comments`, { body });

// Settings, users, audit, compliance
export const getSettings = (signal) => api('/settings', { signal });
export const saveSettings = (payload) => send('PUT', '/settings', payload);
export const listUsers = (signal) => api('/users', { signal });
export const createUser = (payload) => send('POST', '/users', payload);
export const updateUser = (userId, payload) => send('PATCH', `/users/${id(userId)}`, payload);
export const resetPassword = (userId) => send('POST', `/users/${id(userId)}/reset-password`, {});
export const getAuditEvents = (params, signal) => api(`/audit-events?${queryString(params)}`, { signal });
export const verifyAudit = () => send('POST', '/audit-events/verify', {});
export const listErasures = (signal) => api('/compliance/erasure-requests', { signal });
export const requestErasure = (payload) => send('POST', '/compliance/erasure-requests', payload);
export const decideErasure = (deletionId, payload) => send('POST', `/compliance/erasure-requests/${id(deletionId)}/decision`, payload);
export const runRetention = (execute) => send('POST', '/compliance/retention-run', { execute });
export const setAvailability = (isAvailable) => send('PUT', '/auth/availability', { is_available: isAvailable });
export const changePassword = (payload) => send('POST', '/auth/password', payload);

// Platform (super admin)
export const listBanks = (signal) => api('/platform/banks', { signal });
export const createBank = (name) => send('POST', '/platform/banks', { name });
export const createBankAdmin = (bankId, username) => send('POST', `/platform/banks/${id(bankId)}/admins`, { username });
