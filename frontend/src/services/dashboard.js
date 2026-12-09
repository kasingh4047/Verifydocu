import { api, queryString } from '../api';

// Dashboard API client. Every figure shown on the dashboard comes from these calls;
// the backend scopes all of them to the signed-in user's bank (and reviewer assignment).
export const getSummary = (signal) => api('/dashboard/summary', { signal });
export const getPerformance = (signal) => api('/dashboard/performance', { signal });
export const getTrends = (period, signal) => api(`/dashboard/trends?${queryString({ period })}`, { signal });
export const getRecentRequests = ({ status, pageSize = 6 } = {}, signal) =>
  api(`/dashboard/recent-requests?${queryString({ status, page_size: pageSize })}`, { signal });
export const getCheckFailures = (signal) => api('/dashboard/check-failures', { signal });
