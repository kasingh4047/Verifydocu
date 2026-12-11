import { useState } from 'react';
import { Alert, Button, MenuItem, Paper, Stack, Tab, TableBody, TableCell, TableHead, TablePagination, TableRow, Tabs, TextField, Typography } from '@mui/material';
import { Link, useOutletContext } from 'react-router-dom';
import { api, queryString } from '../api';
import { RekycStatusChip, riskLabels, StartRekyc } from '../components/requests/Rekyc';
import { DataTable, EmptyState, ErrorAlert, FilterToolbar, formatShortDate, isStaff, LoadingSkeleton, PageHeading, SearchInput, StatusChip } from '../components/Shared';
import useApiResource from '../hooks/useApiResource';

const VIEWS = [['all', 'All due'], ['overdue', 'Overdue'], ['due_soon', 'Due soon'], ['in_progress', 'In progress']];
const noFilters = { search: '', risk_level: '' };

function DueList() {
  const [view, setView] = useState('all');
  const [draft, setDraft] = useState(noFilters);
  const [filters, setFilters] = useState(noFilters);
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(20);
  const list = useApiResource((signal) => api(`/re-kyc?${queryString({ view, ...filters, page: page + 1, page_size: pageSize })}`, { signal }), [view, filters, page, pageSize]);
  const { data } = list;
  return <>
    <PageHeading title="Re-KYC due" description={`Customers who must be verified again: overdue, or due in the next ${data?.due_soon_days ?? 60} days.`} />
    <Paper variant="outlined" sx={{ overflow: 'hidden' }}>
      <Tabs value={view} onChange={(_, value) => { setView(value); setPage(0); }} variant="scrollable" aria-label="Re-KYC views" sx={{ px: 1.5, borderBottom: 1, borderColor: 'divider', '& .MuiTab-root': { textTransform: 'none', fontWeight: 600 } }}>
        {VIEWS.map(([key, label]) => <Tab key={key} value={key} label={`${label} (${data?.counts[key] ?? '…'})`} />)}
      </Tabs>
      <FilterToolbar component="form" onSubmit={(event) => { event.preventDefault(); setPage(0); setFilters({ ...draft, search: draft.search.trim() }); }}>
        <SearchInput label="Search customers" placeholder="Name or reference" value={draft.search} onChange={(event) => setDraft({ ...draft, search: event.target.value })} sx={{ flex: { md: '2 1 240px' } }} />
        <TextField select size="small" label="Risk level" value={draft.risk_level} onChange={(event) => setDraft({ ...draft, risk_level: event.target.value })} sx={{ flex: { md: '1 1 140px' } }}>
          <MenuItem value="">Any risk level</MenuItem>{Object.entries(riskLabels).map(([value, label]) => <MenuItem key={value} value={value}>{label}</MenuItem>)}
        </TextField>
        <Button type="submit" variant="contained">Search</Button>
        <Button type="button" color="inherit" sx={{ color: 'text.secondary' }} onClick={() => { setDraft(noFilters); setFilters(noFilters); setPage(0); }}>Clear</Button>
      </FilterToolbar>
      {list.error && <ErrorAlert error={list.error} onRetry={list.retry} />}
      {!data ? !list.error && <LoadingSkeleton rows={4} /> : data.items.length === 0 ? <EmptyState icon="history" title="No customers here" description="Customers appear when their next KYC date is close or has passed." /> :
        <DataTable size="small" minWidth={860} aria-label="Customers due for re-KYC">
          <TableHead><TableRow><TableCell>Customer</TableCell><TableCell>Risk</TableCell><TableCell>Last approval</TableCell><TableCell>Next KYC due</TableCell><TableCell>Status</TableCell><TableCell align="right">Action</TableCell></TableRow></TableHead>
          <TableBody>{data.items.map((row) => <TableRow key={row.id} hover>
            <TableCell><Typography component={Link} to={`/bank/customers/${row.id}`} variant="body2" sx={{ color: 'text.primary', textDecoration: 'none', fontWeight: 650 }}>{row.full_name}</Typography>
              <Typography variant="caption" color="text.secondary" display="block">{row.reference}</Typography></TableCell>
            <TableCell>{riskLabels[row.risk_level]}</TableCell>
            <TableCell>{formatShortDate(row.last_kyc_at)}</TableCell>
            <TableCell>{formatShortDate(row.next_kyc_due)}</TableCell>
            <TableCell><RekycStatusChip customer={row} /></TableCell>
            <TableCell align="right">{row.open_request ? <Stack direction="row" spacing={1} justifyContent="flex-end" alignItems="center">
              <StatusChip status={row.open_request.status} /><Button size="small" component={Link} to={`/bank/requests/${row.open_request.id}`} aria-label={`Open ${row.open_request.reference}`}>Open</Button></Stack> :
              <StartRekyc customer={row} size="small" onStarted={list.retry} />}</TableCell>
          </TableRow>)}</TableBody>
        </DataTable>}
      {data && <TablePagination component="div" count={data.total} page={page} rowsPerPage={pageSize} rowsPerPageOptions={[10, 20, 50]} onPageChange={(_, next) => setPage(next)}
        onRowsPerPageChange={(event) => { setPageSize(Number(event.target.value)); setPage(0); }} />}
    </Paper>
  </>;
}

export default function ReKyc() {
  const { user } = useOutletContext();
  return isStaff(user) ? <DueList /> : <Alert severity="warning">Only bank administrators and KYC executives can manage re-KYC.</Alert>;
}
