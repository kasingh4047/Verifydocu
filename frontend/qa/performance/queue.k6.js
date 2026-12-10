import http from 'k6/http';
import { check } from 'k6';

// Load test for the verification queue. From frontend/, start a server with more data first:
//   python qa/support/seeded_server.py --bulk 500 --port 18767
//   k6 run qa/performance/queue.k6.js
// The limits are proposals: DocuVerify has no agreed performance targets yet.
const base = __ENV.BASE_URL || 'http://127.0.0.1:18767';
const headers = { Origin: 'http://127.0.0.1:4174', 'Content-Type': 'application/json' };

export const options = {
  scenarios: { reviewers: { executor: 'constant-vus', vus: Number(__ENV.VUS || 10), duration: __ENV.DURATION || '30s' } },
  thresholds: {
    checks: ['rate==1'],
    'http_req_duration{page:queue}': ['p(95)<1000'],
    'http_req_duration{page:request}': ['p(95)<500'],
  },
  summaryTrendStats: ['avg', 'med', 'p(95)', 'max'],
};

export function setup() {
  const login = http.post(`${base}/api/auth/login`, JSON.stringify({ username: 'qa-admin', password: 'synthetic-browser-password' }), { headers });
  check(login, { 'signed in': (r) => r.status === 204 });
  return { session: login.cookies.docuverify_session[0].value };
}

export default function ({ session }) {
  const params = (page) => ({ headers: { Cookie: `docuverify_session=${session}` }, tags: { page } });
  const queue = http.get(`${base}/api/review-queue?view=overdue&sort=deadline&page_size=20`, params('queue'));
  check(queue, { 'queue loads': (r) => r.status === 200 && r.json('items').length === 20 });
  const details = http.get(`${base}/api/kyc-requests/late`, params('request'));
  check(details, { 'request loads': (r) => r.status === 200 });
}
