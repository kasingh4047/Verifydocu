import { useCallback, useEffect, useState } from 'react';
import {
  Box, Button, MenuItem, Paper, Stack, Tab, TableBody, TableCell, TableHead, TablePagination, TableRow, Tabs, TextField, Tooltip, Typography,
} from '@mui/material';
import { Link, useOutletContext } from 'react-router-dom';
import { api } from '../api';
import Icon from '../components/Icon';
import {
  DataTable, EmptyState, ErrorAlert, FilterToolbar, isStaff, LoadingSkeleton, PageHeading, priorities, priorityLabels, PriorityChip,
  SearchInput, SlaChip, StatusChip,
} from '../components/Shared';
import useApiResource from '../hooks/useApiResource';
import { getReviewQueue } from '../services/admin';
import { tokens } from '../theme';

const VIEWS = [
  ['pending_review', 'Pending review'], ['overdue', 'Overdue'], ['due_soon', 'Due soon'], ['failed_checks', 'Failed checks'], ['flagged', 'Flagged'], ['correction', 'Resubmitted'],
  ['high_priority', 'High priority'], ['unassigned', 'Unassigned'], ['mine', 'Assigned to me'], ['all', 'All open'],
];
const SORTS = [['priority', 'Priority, then oldest'], ['deadline', 'Review deadline'], ['waiting', 'Longest waiting'], ['checks', 'Most check issues'], ['due_date', 'Due date']];

function waiting(since) {
  if (!since) return '—';
  const hours = (Date.now() - new Date(`${since}Z`).getTime()) / 3_600_000;
  if (hours < 1) return 'under 1 h';
  if (hours < 48) return `${Math.floor(hours)} h`;
  return `${Math.floor(hours / 24)} days`;
}

function CheckSummary({ failed, flagged }) {
  if (!failed && !flagged) return <Typography variant="caption" color="text.secondary">No issues</Typography>;
  return <Stack direction="row" spacing={0.75}>
    {failed > 0 && <Tooltip title="Failed automated checks"><Typography variant="caption" sx={{ px: 0.75, py: 0.25, borderRadius: 1, bgcolor: tokens.dangerSoft, color: tokens.danger, fontWeight: 650 }}>{failed} failed</Typography></Tooltip>}
    {flagged > 0 && <Tooltip title="Warnings or manual-review results"><Typography variant="caption" sx={{ px: 0.75, py: 0.25, borderRadius: 1, bgcolor: tokens.warningSoft, color: tokens.warning, fontWeight: 650 }}>{flagged} flagged</Typography></Tooltip>}
  </Stack>;
}

function InlineAssign({ row, reviewers, onSaved }) {
  const [value, setValue] = useState(row.assigned_reviewer_id || '');
  const [error, setError] = useState('');
  useEffect(() => setValue(row.assigned_reviewer_id || ''), [row.assigned_reviewer_id]);
  async function save(next) {
    setValue(next); setError('');
    try { await api(`/kyc-requests/${encodeURIComponent(row.id)}/assign`, { method: 'POST', body: JSON.stringify({ reviewer_id: next || null, version: row.version }) }); onSaved(); }
    catch (err) { setError(err.message); setValue(row.assigned_reviewer_id || ''); }
  }
  return <TextField select size="small" value={value} onChange={(event) => save(event.target.value)} error={Boolean(error)} title={error || undefined}
    slotProps={{ htmlInput: { 'aria-label': `Reviewer for ${row.reference}` } }} sx={{ width: 140 }}>
    <MenuItem value="">Unassigned</MenuItem>{reviewers.map((item) => <MenuItem key={item.id} value={item.id}>{item.username}</MenuItem>)}
  </TextField>;
}

function InlinePriority({ row, onSaved }) {
  const [error, setError] = useState('');
  async function save(priority) {
    setError('');
    try { await api(`/kyc-requests/${encodeURIComponent(row.id)}/priority`, { method: 'POST', body: JSON.stringify({ priority, version: row.version }) }); onSaved(); }
    catch (err) { setError(err.message); }
  }
  return <TextField select size="small" value={row.priority} onChange={(event) => save(event.target.value)} error={Boolean(error)}
    slotProps={{ htmlInput: { 'aria-label': `Priority for ${row.reference}` } }} sx={{ minWidth: 110 }}>
    {priorities.map((value) => <MenuItem key={value} value={value}>{priorityLabels[value]}</MenuItem>)}
  </TextField>;
}

export default function ReviewQueue() {
  const { user } = useOutletContext();
  const staff = isStaff(user);
  const [view, setView] = useState(user.role === 'BANK_REVIEWER' ? 'mine' : 'pending_review');
  const [draft, setDraft] = useState({ search: '', priority: '' });
  const [filters, setFilters] = useState({ search: '', priority: '' });
  const [sort, setSort] = useState('priority');
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(20);
  const [reviewers, setReviewers] = useState([]);
  const queue = useApiResource((signal) => getReviewQueue({ view, sort, page: page + 1, page_size: pageSize, ...filters }, signal), [view, sort, page, pageSize, filters]);
  useEffect(() => { if (staff) api('/kyc-requests/reviewers').then(setReviewers).catch(() => {}); }, [staff]);
  const refresh = useCallback(() => queue.retry(), [queue]);
  const data = queue.data;

  return <>
    <PageHeading title="Verification queue" description={user.role === 'BANK_REVIEWER' ? 'Applications assigned to you, ordered by priority and waiting time.' : 'Work through applications that need attention, and balance the reviewers’ workload.'} />
    <Paper variant="outlined" sx={{ overflow: 'hidden' }}>
      <Tabs value={view} onChange={(_, value) => { setView(value); setPage(0); }} variant="scrollable" aria-label="Queue views"
        sx={{ px: 1.5, borderBottom: `1px solid ${tokens.border}`, '& .MuiTab-root': { textTransform: 'none', fontWeight: 600, minHeight: 52 } }}>
        {VIEWS.filter(([key]) => user.role !== 'BANK_REVIEWER' || !['unassigned'].includes(key)).map(([key, label]) =>
          <Tab key={key} value={key} label={<Stack direction="row" spacing={1} alignItems="center"><span>{label}</span>
            {data?.counts && <Box component="span" sx={{ px: 0.75, borderRadius: 1, fontSize: 11, fontWeight: 700, bgcolor: view === key ? tokens.blueSoft : tokens.neutralSoft, color: view === key ? tokens.blue : tokens.textMuted }}>{data.counts[key]}</Box>}
          </Stack>} />)}
      </Tabs>
      <FilterToolbar component="form" onSubmit={(event) => { event.preventDefault(); setPage(0); setFilters({ ...draft }); }} sx={{ flexWrap: 'wrap', rowGap: 1.5 }}>
        <SearchInput label="Search queue" placeholder="Customer name or reference" value={draft.search} onChange={(event) => setDraft({ ...draft, search: event.target.value })} sx={{ flex: { md: '2 1 240px' } }} />
        <TextField select size="small" label="Priority" value={draft.priority} onChange={(event) => setDraft({ ...draft, priority: event.target.value })} sx={{ flex: { md: '1 1 130px' } }}>
          <MenuItem value="">All priorities</MenuItem>{priorities.map((value) => <MenuItem key={value} value={value}>{priorityLabels[value]}</MenuItem>)}
        </TextField>
        <TextField select size="small" label="Sort by" value={sort} onChange={(event) => { setSort(event.target.value); setPage(0); }} sx={{ flex: { md: '1 1 190px' } }}>
          {SORTS.map(([value, label]) => <MenuItem key={value} value={value}>{label}</MenuItem>)}
        </TextField>
        <Button type="submit" variant="contained">Apply</Button>
        <Button type="button" color="inherit" sx={{ color: 'text.secondary' }} onClick={() => { setDraft({ search: '', priority: '' }); setFilters({ search: '', priority: '' }); setPage(0); }}>Clear</Button>
      </FilterToolbar>
      {queue.error && <Box sx={{ px: 2.5 }}><ErrorAlert error={queue.error} onRetry={queue.retry} /></Box>}
      {!data && !queue.error ? <LoadingSkeleton rows={5} /> : data && (data.items.length === 0 ?
        <EmptyState icon="check" title="Nothing here" description="No applications match this view. New submissions appear automatically after their checks finish." /> :
        <DataTable size="small" minWidth={940} sx={{ '& .MuiTableCell-root': { px: 1.25 }, '& .MuiTableCell-root:first-of-type': { pl: 2 }, '& .MuiTableCell-root:last-of-type': { pr: 2 } }}>
          <TableHead><TableRow>
            <TableCell>Application</TableCell><TableCell>Status</TableCell><TableCell>Priority</TableCell><TableCell>Checks</TableCell>
            <TableCell>Review deadline</TableCell><TableCell>Reviewer</TableCell><TableCell align="right">Action</TableCell>
          </TableRow></TableHead>
          <TableBody>{data.items.map((row) => <TableRow key={row.id} hover>
            <TableCell><Typography variant="body2" sx={{ fontWeight: 650 }}>{row.customer_name}</Typography>
              <Typography variant="caption" color="text.secondary" sx={{ fontFamily: 'ui-monospace, Consolas, monospace', whiteSpace: 'nowrap' }}>{row.reference}</Typography></TableCell>
            <TableCell><StatusChip status={row.status} /></TableCell>
            <TableCell>{staff ? <InlinePriority row={row} onSaved={refresh} /> : <PriorityChip priority={row.priority} />}</TableCell>
            <TableCell><CheckSummary failed={row.checks_failed} flagged={row.checks_flagged} /></TableCell>
            <TableCell sx={{ whiteSpace: 'nowrap' }}><SlaChip status={row.sla_status} dueAt={row.sla_due_at} />
              <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 0.25 }}>Waiting {waiting(row.status_changed_at)}</Typography></TableCell>
            <TableCell>{staff ? <InlineAssign row={row} reviewers={reviewers} onSaved={refresh} /> : (row.reviewer_name || 'Unassigned')}</TableCell>
            <TableCell align="right"><Button component={Link} to={`/bank/requests/${row.id}/workspace`} size="small" variant="outlined" endIcon={<Icon name="arrow" sx={{ fontSize: 15 }} />}
              aria-label={`Review ${row.reference}`}>Review</Button></TableCell>
          </TableRow>)}</TableBody>
        </DataTable>)}
      {data && <TablePagination component="div" count={data.total} page={page} rowsPerPage={pageSize} rowsPerPageOptions={[20, 50, 100]}
        onPageChange={(_, next) => setPage(next)} onRowsPerPageChange={(event) => { setPageSize(Number(event.target.value)); setPage(0); }} />}
    </Paper>
  </>;
}
