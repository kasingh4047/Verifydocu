import { Box, Button, Skeleton } from '@mui/material';
import { Link, useOutletContext } from 'react-router-dom';
import Icon from '../components/Icon';
import { useRequestSummary } from '../components/RequestSummary';
import { ErrorAlert, isStaff, KpiCard, PageHeader } from '../components/Shared';
import TrendChart from '../components/dashboard/TrendChart';
import {
  FailureBreakdownCard, PendingActionsCard, PerformanceCard, RecentRequestsCard, ReviewQueueCard, StatusDistributionCard,
} from '../components/dashboard/DashboardCards';
import useApiResource from '../hooks/useApiResource';
import { getCheckFailures, getPerformance, getRecentRequests } from '../services/dashboard';

const kpis = [
  { key: 'total', label: 'Total KYC Requests', icon: 'requests', tone: 'blue', hint: 'All requests, including cancelled' },
  { key: 'pending', label: 'Pending verification', icon: 'clock', tone: 'amber', hint: 'Draft, initiated, awaiting documents or correction' },
  { key: 'requiring_review', label: 'Manual review', icon: 'review', tone: 'purple', hint: 'Pending reviewer decision' },
  { key: 'completed', label: 'Approved', icon: 'check', tone: 'green', hint: 'Approved by a reviewer' },
  { key: 'rejected', label: 'Rejected', icon: 'reject', tone: 'red', hint: 'Rejected requests' },
];

const grid = (columns) => ({ display: 'grid', gap: 2.5, gridTemplateColumns: columns, alignItems: 'stretch' });

export default function Dashboard() {
  const { user } = useOutletContext();
  const isAdmin = isStaff(user);
  const scoped = user.role === 'BANK_REVIEWER';
  const summary = useRequestSummary();
  const performance = useApiResource(getPerformance);
  const recent = useApiResource((signal) => getRecentRequests({ pageSize: 6 }, signal));
  const queue = useApiResource((signal) => getRecentRequests({ status: 'PENDING_REVIEW', pageSize: 5 }, signal));
  const failures = useApiResource((signal) => getCheckFailures(signal));

  return <>
    <PageHeader eyebrow="OVERVIEW" title="Bank dashboard"
      description={!scoped ? `Welcome back, ${user.username}. Here is the current state of KYC verification at ${user.bank_name || 'your bank'}.`
        : `Welcome back, ${user.username}. Figures cover the requests assigned to you.`}
      action={isAdmin && <Button component={Link} to="/bank/requests/new" variant="contained" startIcon={<Icon name="plus" />}>Create request</Button>} />

    {summary.error ? <ErrorAlert error={summary.error} onRetry={summary.retry} /> :
      <Box component="section" aria-label="Key metrics" sx={{ ...grid({ xs: 'repeat(2, minmax(0, 1fr))', md: 'repeat(3, minmax(0, 1fr))', lg: 'repeat(5, minmax(0, 1fr))' }), gap: 2, mb: 2.5 }}>
        {kpis.map(({ key, ...card }) => summary.data ? <KpiCard key={key} {...card} value={summary.data[key]} /> :
          <Skeleton key={key} variant="rounded" height={124} aria-label={`Loading ${card.label}`} sx={{ borderRadius: 3 }} />)}
      </Box>}

    <Box sx={{ ...grid({ xs: 'minmax(0, 1fr)', lg: 'minmax(0, 2fr) minmax(0, 1fr)' }), mb: 2.5 }}>
      <TrendChart />
      <PerformanceCard resource={performance} />
    </Box>

    <Box sx={{ ...grid({ xs: 'minmax(0, 1fr)', lg: 'minmax(0, 2fr) minmax(0, 1fr)' }), alignItems: 'start', mb: 2.5 }}>
      <RecentRequestsCard resource={recent} canCreate={isAdmin} />
      <Box sx={{ display: 'grid', gap: 2.5 }}>
        <PendingActionsCard summary={summary} />
        <StatusDistributionCard summary={summary} />
      </Box>
    </Box>

    <Box sx={grid({ xs: 'minmax(0, 1fr)', md: 'repeat(2, minmax(0, 1fr))' })}>
      <ReviewQueueCard resource={queue} />
      <FailureBreakdownCard resource={failures} />
    </Box>
  </>;
}
