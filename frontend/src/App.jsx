import { lazy, Suspense } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import Login from './pages/Login';
import BankLayout from './components/BankLayout';
import { Loading } from './components/Shared';

// Bank pages are split from the public bundle; the dashboard carries the charting library.
const Dashboard = lazy(() => import('./pages/Dashboard'));
const customers = () => import('./pages/Customers');
const requests = () => import('./pages/Requests');
const CustomerList = lazy(() => customers().then((module) => ({ default: module.CustomerList })));
const NewCustomer = lazy(() => customers().then((module) => ({ default: module.NewCustomer })));
const CustomerDetails = lazy(() => customers().then((module) => ({ default: module.CustomerDetails })));
const Requests = lazy(() => requests().then((module) => ({ default: module.Requests })));
const NewRequest = lazy(() => requests().then((module) => ({ default: module.NewRequest })));
const RequestDetails = lazy(() => requests().then((module) => ({ default: module.RequestDetails })));
const VerificationWorkspace = lazy(() => import('./pages/VerificationWorkspace'));
const ReviewQueue = lazy(() => import('./pages/ReviewQueue'));
const AuditLog = lazy(() => import('./pages/AuditLog'));
const Settings = lazy(() => import('./pages/Settings'));
const PlatformAdmin = lazy(() => import('./pages/PlatformAdmin'));
const ReKyc = lazy(() => import('./pages/ReKyc'));
const Reports = lazy(() => import('./pages/Reports'));
// Customer portal: separate bundle and layout, no bank shell.
const portal = () => import('./pages/portal/PortalApplication');
const PortalEntry = lazy(() => import('./pages/portal/PortalEntry'));
const PortalApplication = lazy(() => portal());
const PortalClosed = lazy(() => portal().then((module) => ({ default: module.PortalClosed })));
export default function App() {
  return <Suspense fallback={<Loading />}><Routes>
    {/* Staff start at sign-in; customers arrive through their onboarding link. */}
    <Route path="/" element={<Navigate to="/login" replace />} />
    <Route path="/login" element={<Login />} />
    <Route path="/platform" element={<PlatformAdmin />} />
    <Route path="/onboard" element={<PortalEntry />} />
    <Route path="/onboard/application" element={<PortalApplication />} />
    <Route path="/onboard/closed" element={<PortalClosed />} />
    <Route path="/bank" element={<BankLayout />}>
      <Route index element={<Dashboard />} />
      <Route path="customers" element={<CustomerList />} />
      <Route path="customers/new" element={<NewCustomer />} />
      <Route path="customers/:id" element={<CustomerDetails />} />
      <Route path="requests" element={<Requests />} />
      <Route path="requests/new" element={<NewRequest />} />
      <Route path="requests/:id" element={<RequestDetails />} />
      <Route path="requests/:id/workspace" element={<VerificationWorkspace />} />
      <Route path="queue" element={<ReviewQueue />} />
      <Route path="re-kyc" element={<ReKyc />} />
      <Route path="audit" element={<AuditLog />} />
      <Route path="reports" element={<Reports />} />
      <Route path="settings" element={<Settings />} />
    </Route>
    <Route path="*" element={<Navigate to="/login" replace />} />
  </Routes></Suspense>;
}
