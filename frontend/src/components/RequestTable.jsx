import { useEffect, useState } from 'react';
import { Box, Button, MenuItem, Paper, Stack, TableBody, TableCell, TableHead, TablePagination, TableRow, TableSortLabel, TextField, Typography } from '@mui/material';
import { Link, useSearchParams } from 'react-router-dom';
import { api, queryString } from '../api';
import Icon from './Icon';
import {
  DataTable, documentLabels, EmptyState, ErrorAlert, FilterToolbar, formatShortDate, LoadingSkeleton, priorities, priorityLabels,
  PriorityChip, SearchInput, StatusChip, statusLabel, statuses,
} from './Shared';

const emptyFilters = { search: '', status: '', priority: '', assignment: '', date_from: '', date_to: '' };

// Assignment filter options depend on the role so "mine" means the right column.
function assignmentOptions(role) {
  if (role === 'BANK_REVIEWER') return [];
  const options = [['reviewer:unassigned', 'No reviewer assigned'], ['executive:unassigned', 'No executive assigned']];
  if (role === 'KYC_EXECUTIVE') options.unshift(['executive:me', 'Assigned to me']);
  return options;
}

function SortHeader({ id, label, sort, onSort }) {
  return <TableCell sortDirection={sort.key === id ? sort.order : false}>
    <TableSortLabel active={sort.key === id} direction={sort.key === id ? sort.order : 'asc'} onClick={() => onSort(id)}>{label}</TableSortLabel>
  </TableCell>;
}

export default function RequestTable({ title = 'KYC requests', canCreate = false, role, fixed = {}, compact = false }) {
  const [params] = useSearchParams();
  const statusParam = params.get('status') || '';
  const initial = { ...emptyFilters, status: statuses.includes(statusParam) ? statusParam : '' };
  const [draft, setDraft] = useState(initial);
  const [filters, setFilters] = useState(initial);
  const [sort, setSort] = useState({ key: 'created_at', order: 'desc' });
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(10);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const fixedKey = JSON.stringify(fixed);

  useEffect(() => {
    const controller = new AbortController();
    const { assignment, ...rest } = filters;
    const [column, value] = assignment ? assignment.split(':') : [];
    setLoading(true); setData(null); setError('');
    api(`/kyc-requests?${queryString({ ...rest, ...(column ? { [column]: value } : {}), ...JSON.parse(fixedKey), sort: sort.key, order: sort.order, page: page + 1, page_size: pageSize })}`, { signal: controller.signal })
      .then(setData).catch((err) => { if (err.name !== 'AbortError') setError(err.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [filters, sort, page, pageSize, attempt, fixedKey]);

  const change = (key) => (event) => setDraft({ ...draft, [key]: event.target.value });
  const clear = () => { setDraft(emptyFilters); setFilters(emptyFilters); setPage(0); };
  const onSort = (key) => { setSort((current) => ({ key, order: current.key === key && current.order === 'desc' ? 'asc' : 'desc' })); setPage(0); };
  const isFiltered = Object.values(filters).some(Boolean);
  const assignments = assignmentOptions(role);

  return <Paper variant="outlined" sx={{ overflow: 'hidden' }}>
    {!compact && <FilterToolbar component="form" onSubmit={(event) => { event.preventDefault(); setPage(0); setFilters({ ...draft }); }} sx={{ flexWrap: 'wrap', rowGap: 1.5 }}>
      <SearchInput label="Customer name or request ID" value={draft.search} onChange={change('search')} sx={{ flex: { xs: 'none', md: '2 1 220px' }, minWidth: 0 }}
        helperText={null} placeholder="Name, KYC or customer reference" />
      <TextField select label="Status" value={draft.status} onChange={change('status')} size="small" sx={{ flex: { xs: 'none', md: '1 1 170px' } }}>
        <MenuItem value="">All statuses</MenuItem>{statuses.map((status) => <MenuItem key={status} value={status}>{statusLabel(status)}</MenuItem>)}
      </TextField>
      <TextField select label="Priority" value={draft.priority} onChange={change('priority')} size="small" sx={{ flex: { xs: 'none', md: '1 1 120px' } }}>
        <MenuItem value="">All priorities</MenuItem>{priorities.map((value) => <MenuItem key={value} value={value}>{priorityLabels[value]}</MenuItem>)}
      </TextField>
      {assignments.length > 0 && <TextField select label="Assignment" value={draft.assignment} onChange={change('assignment')} size="small" sx={{ flex: { xs: 'none', md: '1 1 170px' } }}>
        <MenuItem value="">Any assignment</MenuItem>{assignments.map(([value, label]) => <MenuItem key={value} value={value}>{label}</MenuItem>)}
      </TextField>}
      <TextField label="From date" type="date" value={draft.date_from} onChange={change('date_from')} size="small" slotProps={{ inputLabel: { shrink: true } }} sx={{ flex: { xs: 'none', md: '1 1 140px' } }} />
      <TextField label="To date" type="date" value={draft.date_to} onChange={change('date_to')} size="small" slotProps={{ inputLabel: { shrink: true } }} sx={{ flex: { xs: 'none', md: '1 1 140px' } }} />
      <Button type="submit" variant="contained">Filter</Button>
      <Button type="button" onClick={clear} color="inherit" sx={{ color: 'text.secondary', whiteSpace: 'nowrap' }}>Clear filters</Button>
    </FilterToolbar>}
    <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ px: 2.5, py: 1.5, borderTop: compact ? 0 : 1, borderColor: 'divider' }}>
      <Typography variant="h6" component="h2">{title}</Typography>
      {data && <Typography variant="body2" color="text.secondary">{data.total} {data.total === 1 ? 'request' : 'requests'}</Typography>}
    </Stack>
    {error && <Box sx={{ px: 2.5 }}><ErrorAlert error={error} onRetry={() => setAttempt((value) => value + 1)} /></Box>}
    {loading ? <LoadingSkeleton /> : data && <>
      {data.items.length === 0 ? <EmptyState title={isFiltered ? 'No matching requests' : 'No requests yet'}
        description={isFiltered ? 'Try adjusting your search or filters to find what you need.' : 'Requests will appear here when they are created.'}
        action={canCreate && !isFiltered && <Button component={Link} to="/bank/requests/new" variant="contained" startIcon={<Icon name="plus" />}>Create request</Button>} /> :
        <DataTable size="small" minWidth={compact ? 640 : 900}>
          <TableHead><TableRow>
            <SortHeader id="reference" label="Reference" sort={sort} onSort={onSort} />
            {!compact && <TableCell>Customer</TableCell>}
            <TableCell>Documents</TableCell>
            <SortHeader id="priority" label="Priority" sort={sort} onSort={onSort} />
            <SortHeader id="status" label="Status" sort={sort} onSort={onSort} />
            <TableCell>Assigned reviewer</TableCell>
            <SortHeader id="created_at" label="Created" sort={sort} onSort={onSort} />
            <TableCell align="right">Actions</TableCell>
          </TableRow></TableHead>
          <TableBody>{data.items.map((row) => <TableRow key={row.id} hover>
            <TableCell><Typography component={Link} to={`/bank/requests/${row.id}`} variant="body2" sx={{ color: 'primary.main', fontWeight: 650, textDecoration: 'none', whiteSpace: 'nowrap', fontFamily: 'ui-monospace, SFMono-Regular, Consolas, monospace', fontSize: 12.5 }}>{row.reference}</Typography></TableCell>
            {!compact && <TableCell sx={{ whiteSpace: 'nowrap' }}><Typography variant="body2" sx={{ fontWeight: 600 }}>{row.customer_name}</Typography><Typography variant="caption" color="text.secondary">{row.customer_reference}</Typography></TableCell>}
            <TableCell sx={{ minWidth: 140 }}>{row.required_documents.map((item) => documentLabels[item] || item).join(', ')}</TableCell>
            <TableCell><PriorityChip priority={row.priority} /></TableCell>
            <TableCell><StatusChip status={row.status} /></TableCell>
            <TableCell sx={{ color: row.reviewer_name ? 'text.primary' : 'text.secondary' }}>{row.reviewer_name || 'Unassigned'}</TableCell>
            <TableCell sx={{ whiteSpace: 'nowrap', color: 'text.secondary' }}>{formatShortDate(row.created_at)}</TableCell>
            <TableCell align="right"><Button component={Link} to={`/bank/requests/${row.id}`} size="small" aria-label={`View request ${row.reference}`}>View</Button></TableCell>
          </TableRow>)}</TableBody>
        </DataTable>}
      <TablePagination component="div" count={data.total} page={page} rowsPerPage={pageSize} rowsPerPageOptions={[10, 25, 50]}
        onPageChange={(_, next) => setPage(next)} onRowsPerPageChange={(event) => { setPageSize(Number(event.target.value)); setPage(0); }} />
    </>}
  </Paper>;
}
