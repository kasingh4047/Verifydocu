import { Box, Button, Divider, Skeleton, Stack, TableBody, TableCell, TableHead, TableRow, Typography } from '@mui/material';
import { Link } from 'react-router-dom';
import Icon from '../Icon';
import { DataTable, EmptyState, ErrorAlert, IconBadge, MeterList, SectionCard, StatusChip, UnavailableNotice, formatShortDate } from '../Shared';
import { tokens } from '../../theme';

function SkeletonRows({ rows = 3, height = 44 }) {
  return <Stack spacing={1}>{Array.from({ length: rows }, (_, index) => <Skeleton key={index} variant="rounded" height={height} />)}</Stack>;
}

function formatHours(hours) {
  if (hours == null) return null;
  if (hours < 1) return `${Math.max(1, Math.round(hours * 60))} min`;
  if (hours < 48) return `${hours.toFixed(1)} h`;
  return `${(hours / 24).toFixed(1)} days`;
}

// Decision outcome metrics. Shows an explicit "no decisions" state rather than 0%.
export function PerformanceCard({ resource }) {
  const { data, error, retry } = resource;
  const metric = (icon, tone, label, value, caption) => <Stack direction="row" spacing={1.75} alignItems="flex-start" sx={{ py: 1.75 }}>
    <IconBadge icon={icon} tone={tone} size={36} />
    <Box sx={{ minWidth: 0 }}>
      <Typography variant="body2" color="text.secondary" sx={{ fontWeight: 600 }}>{label}</Typography>
      <Typography variant="h5" component="p" sx={{ fontVariantNumeric: 'tabular-nums', color: value == null ? tokens.textSubtle : 'text.primary' }}>{value ?? '—'}</Typography>
      <Typography variant="caption" color="text.secondary">{caption}</Typography>
    </Box>
  </Stack>;
  return <SectionCard title="Verification performance" titleId="performance-title" description="Outcomes of decided requests." sx={{ height: '100%' }}>
    <ErrorAlert error={error} onRetry={retry} />
    {!data && !error && <SkeletonRows rows={2} height={64} />}
    {data && <>
      <Stack divider={<Divider flexItem />} sx={{ mt: -1.5 }}>
        {metric('percent', 'teal', 'Approval rate', data.approval_rate == null ? null : `${data.approval_rate}%`,
          data.decided ? `${data.approved} approved of ${data.decided} decided` : 'No requests decided yet')}
        {metric('timer', 'blue', 'Average turnaround', formatHours(data.average_turnaround_hours),
          data.turnaround_sample_size ? `Creation to decision, ${data.turnaround_sample_size} ${data.turnaround_sample_size === 1 ? 'request' : 'requests'}` : 'Measured once requests are decided')}
      </Stack>
      {!data.decided && <Typography variant="caption" component="p" color="text.secondary" sx={{ mt: 1, p: 1.25, borderRadius: 2, bgcolor: tokens.surfaceMuted }}>
        No applications have been decided yet. These metrics populate from reviewer decisions.
      </Typography>}
    </>}
  </SectionCard>;
}

export function RecentRequestsCard({ resource, canCreate }) {
  const { data, error, retry } = resource;
  return <SectionCard title="Recent KYC requests" titleId="recent-title" description="Latest requests in your scope." padded={false}
    action={<Button component={Link} to="/bank/requests" size="small" endIcon={<Icon name="arrow" sx={{ fontSize: 16 }} />} aria-label="View all requests">View all</Button>}>
    {error && <Box sx={{ px: 2.5 }}><ErrorAlert error={error} onRetry={retry} /></Box>}
    {!data && !error && <Box sx={{ p: 2.5 }}><SkeletonRows rows={4} /></Box>}
    {data && (data.items.length === 0 ?
      <EmptyState title="No requests yet" description="Requests will appear here when they are created."
        action={canCreate && <Button component={Link} to="/bank/requests/new" variant="contained" startIcon={<Icon name="plus" />}>Create request</Button>} /> :
      <DataTable size="small" minWidth={620}>
        <TableHead><TableRow><TableCell>Customer</TableCell><TableCell>Request</TableCell><TableCell>Status</TableCell><TableCell>Reviewer</TableCell><TableCell>Created</TableCell></TableRow></TableHead>
        <TableBody>{data.items.map((row) => <TableRow key={row.id} hover>
          <TableCell sx={{ fontWeight: 600, whiteSpace: 'nowrap' }}>{row.customer_name}</TableCell>
          <TableCell><Typography component={Link} to={`/bank/requests/${row.id}`} variant="body2" aria-label={`Open request ${row.reference}`}
            sx={{ color: 'primary.main', fontWeight: 600, textDecoration: 'none', fontFamily: 'ui-monospace, SFMono-Regular, Consolas, monospace', fontSize: 12, whiteSpace: 'nowrap', '&:hover': { textDecoration: 'underline' } }}>{row.reference}</Typography></TableCell>
          <TableCell><StatusChip status={row.status} /></TableCell>
          <TableCell sx={{ color: row.reviewer_name ? 'text.primary' : 'text.secondary' }}>{row.reviewer_name || 'Unassigned'}</TableCell>
          <TableCell sx={{ whiteSpace: 'nowrap', color: 'text.secondary' }}>{formatShortDate(row.created_at)}</TableCell>
        </TableRow>)}</TableBody>
      </DataTable>)}
  </SectionCard>;
}

export function ReviewQueueCard({ resource }) {
  const { data, error, retry } = resource;
  return <SectionCard title="Pending review queue" titleId="queue-title" description="Requests waiting for a reviewer decision." sx={{ height: '100%' }}>
    <ErrorAlert error={error} onRetry={retry} />
    {!data && !error && <SkeletonRows rows={3} />}
    {data && (data.items.length === 0 ?
      <Stack alignItems="center" spacing={0.75} sx={{ py: 3, textAlign: 'center' }}>
        <IconBadge icon="check" tone="green" size={40} />
        <Typography variant="subtitle2" sx={{ pt: 0.5 }}>Review queue is clear</Typography>
        <Typography variant="body2" color="text.secondary">No requests are waiting for review.</Typography>
      </Stack> :
      <Stack divider={<Divider flexItem />} sx={{ mt: -1 }}>
        {data.items.map((row) => <Stack key={row.id} direction="row" alignItems="center" spacing={1.5} sx={{ py: 1.25 }}>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography variant="body2" sx={{ fontWeight: 600 }} noWrap>{row.customer_name}</Typography>
            <Typography variant="caption" color="text.secondary" noWrap component="p">{row.reviewer_name || 'Unassigned'} · {formatShortDate(row.created_at)}</Typography>
          </Box>
          <Button component={Link} to={`/bank/requests/${row.id}`} size="small" variant="outlined" aria-label={`Review request ${row.reference}`}>Open</Button>
        </Stack>)}
        {data.total > data.items.length && <Button component={Link} to="/bank/requests?status=PENDING_REVIEW" size="small" sx={{ mt: 1, alignSelf: 'flex-start' }}>
          {data.total - data.items.length} more pending review
        </Button>}
      </Stack>)}
  </SectionCard>;
}

const distribution = [
  { key: 'pending', label: 'Pending customer', color: tokens.warning },
  { key: 'in_progress', label: 'Submitted / verifying', color: tokens.blue },
  { key: 'requiring_review', label: 'Pending review', color: tokens.violet },
  { key: 'completed', label: 'Approved', color: tokens.success },
  { key: 'rejected', label: 'Rejected', color: tokens.danger },
];

export function StatusDistributionCard({ summary }) {
  const { data, error, retry } = summary;
  return <SectionCard title="Status distribution" titleId="distribution-title" description="Share of all requests. Pending customer covers draft, initiated, awaiting documents and correction required; cancelled requests count only in the total.">
    {error ? <ErrorAlert error={error} onRetry={retry} /> : !data ? <SkeletonRows rows={5} height={28} /> :
      <MeterList label="Requests by status" total={data.total} rows={distribution.map((row) => ({ ...row, value: data[row.key] }))} />}
  </SectionCard>;
}

export function PendingActionsCard({ summary }) {
  const { data, error } = summary;
  const rows = data ? [
    ['Awaiting customer', data.awaiting_customer, 'AWAITING_DOCUMENTS', 'clock', 'amber'],
    ['Correction required', data.correction_required, 'CORRECTION_REQUIRED', 'history', 'red'],
    ['Pending review', data.requiring_review, 'PENDING_REVIEW', 'review', 'purple'],
  ] : [];
  return <SectionCard title="Pending actions" titleId="actions-title" description="Requests that may need attention.">
    {!data ? <Typography variant="body2" color="text.secondary">{error ? 'Action counts are unavailable.' : 'Loading actions…'}</Typography> :
      <Stack divider={<Divider flexItem />} sx={{ mt: -1.25 }}>
        {rows.map(([label, count, status, icon, tone]) => <Stack key={status} direction="row" alignItems="center" spacing={1.5} sx={{ py: 1.25 }}>
          <IconBadge icon={icon} tone={tone} size={32} />
          <Box sx={{ flex: 1 }}><Typography variant="body2" fontWeight={600}>{label}</Typography><Typography variant="caption" color="text.secondary">{count} {count === 1 ? 'request' : 'requests'}</Typography></Box>
          <Button component={Link} to={`/bank/requests?status=${status}`} aria-label={`View ${label} requests`} sx={{ minWidth: 32, px: 0.75, color: 'text.secondary' }}><Icon name="arrow" fontSize="small" /></Button>
        </Stack>)}
      </Stack>}
  </SectionCard>;
}

export function FailureBreakdownCard({ resource }) {
  const { data, error, retry } = resource;
  return <SectionCard title="Verification failure breakdown" titleId="failures-title" description="Most frequent failed checks in the last 30 days, by applications affected." sx={{ height: '100%' }}>
    <ErrorAlert error={error} onRetry={retry} />
    {!data && !error && <SkeletonRows rows={3} height={28} />}
    {data && (data.checks.length === 0 ?
      <UnavailableNotice icon="check" title={data.checked_requests ? 'No failed checks' : 'No verification data yet'}
        description={data.checked_requests ? `${data.checked_requests} application(s) were checked in the last 30 days without failures.` : 'Results appear here once customers submit documents and automated checks run.'} /> :
      <MeterList label="Failed checks" total={data.checked_requests} rows={data.checks.map((row) => ({ key: row.check_name, label: row.check_name, value: row.requests, color: tokens.danger }))} />)}
  </SectionCard>;
}
