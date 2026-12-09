import { Fragment, useState } from 'react';
import {
  Alert, Box, Button, Chip, Collapse, IconButton, MenuItem, Paper, Stack, TableBody, TableCell, TableHead, TablePagination, TableRow, TextField, Typography,
} from '@mui/material';
import { useOutletContext } from 'react-router-dom';
import Icon from '../components/Icon';
import { DataTable, EmptyState, ErrorAlert, FilterToolbar, formatDate, humanize, LoadingSkeleton, PageHeading } from '../components/Shared';
import useApiResource from '../hooks/useApiResource';
import { getAuditEvents, verifyAudit } from '../services/admin';
import { tokens } from '../theme';

const empty = { action: '', actor: '', entity_id: '', outcome: '', date_from: '', date_to: '' };
const outcomeStyles = { SUCCESS: [tokens.successSoft, tokens.success], FAILURE: [tokens.dangerSoft, tokens.danger], DENIED: [tokens.warningSoft, tokens.warning] };

function OutcomeChip({ outcome }) {
  const [background, color] = outcomeStyles[outcome] || outcomeStyles.SUCCESS;
  return <Chip size="small" label={humanize(outcome).toLowerCase()} sx={{ height: 22, bgcolor: background, color, fontWeight: 650, fontSize: 11, textTransform: 'capitalize' }} />;
}

function EventRow({ item }) {
  const [open, setOpen] = useState(false);
  const change = item.from_status || item.to_status ? `${item.from_status ? humanize(item.from_status) : '—'} → ${humanize(item.to_status)}` : null;
  return <Fragment>
    <TableRow hover>
      <TableCell sx={{ width: 40, p: 0.5 }}><IconButton size="small" onClick={() => setOpen(!open)} aria-label={`${open ? 'Hide' : 'Show'} details for event ${item.id}`} aria-expanded={open}>
        <Icon name={open ? 'down' : 'right'} sx={{ fontSize: 16 }} /></IconButton></TableCell>
      <TableCell sx={{ whiteSpace: 'nowrap' }}>{formatDate(item.created_at)}</TableCell>
      <TableCell><Typography variant="body2" sx={{ fontWeight: 600 }}>{humanize(item.action)}</Typography>{change && <Typography variant="caption" color="text.secondary">{change}</Typography>}</TableCell>
      <TableCell>{item.actor_name || '—'}<Typography variant="caption" color="text.secondary" display="block">{item.actor_type.toLowerCase()}</Typography></TableCell>
      <TableCell><Typography variant="caption" sx={{ fontFamily: 'ui-monospace, Consolas, monospace' }}>{item.entity_type} · {item.entity_id.slice(0, 18)}</Typography></TableCell>
      <TableCell><OutcomeChip outcome={item.outcome} /></TableCell>
      <TableCell>{item.signed ? <Icon name="shield" sx={{ fontSize: 17, color: tokens.success }} titleAccess="Signed" /> : <Typography variant="caption" color="text.secondary">legacy</Typography>}</TableCell>
    </TableRow>
    <TableRow><TableCell colSpan={7} sx={{ py: 0, borderBottom: open ? undefined : 0 }}>
      <Collapse in={open} unmountOnExit><Box sx={{ py: 1.5 }}>
        <Typography variant="caption" color="text.secondary">Event ID {item.id} · IP {item.ip_address || 'n/a'} · Entity {item.entity_id}</Typography>
        <Box component="pre" sx={{ m: 0, mt: 1, p: 1.25, borderRadius: 1.5, bgcolor: tokens.surfaceMuted, fontSize: 12, whiteSpace: 'pre-wrap', fontFamily: 'ui-monospace, Consolas, monospace' }}>
          {item.details ? JSON.stringify(item.details, null, 2) : 'No additional details'}
        </Box>
      </Box></Collapse>
    </TableCell></TableRow>
  </Fragment>;
}

export default function AuditLog() {
  const { user } = useOutletContext();
  const [draft, setDraft] = useState(empty);
  const [filters, setFilters] = useState(empty);
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(25);
  const [integrity, setIntegrity] = useState(null);
  const [verifying, setVerifying] = useState(false);
  const [error, setError] = useState('');
  const events = useApiResource((signal) => getAuditEvents({ ...filters, page: page + 1, page_size: pageSize }, signal), [filters, page, pageSize]);
  if (!['BANK_ADMIN', 'AUDITOR'].includes(user.role)) return <Alert severity="warning">Only bank administrators and auditors can view audit logs.</Alert>;
  const change = (key) => (event) => setDraft({ ...draft, [key]: event.target.value });

  async function verify() {
    setVerifying(true); setError('');
    try { setIntegrity(await verifyAudit()); events.retry(); } catch (err) { setError(err.message); } finally { setVerifying(false); }
  }

  return <>
    <PageHeading title="Audit logs" description="Every sign-in, data change, document access, decision and administrative action in your bank. Events cannot be edited or deleted."
      action={<Button variant="outlined" onClick={verify} disabled={verifying} startIcon={<Icon name="shield" />}>{verifying ? 'Verifying…' : 'Verify integrity'}</Button>} />
    <ErrorAlert error={error} />
    {integrity && <Alert severity={integrity.invalid ? 'error' : 'success'} sx={{ mb: 2 }} onClose={() => setIntegrity(null)}>
      {integrity.invalid ? `${integrity.invalid} event(s) failed signature verification and may have been altered outside the application. ` : 'All signed events verified. '}
      {integrity.verified} verified{integrity.unsigned_legacy ? `, ${integrity.unsigned_legacy} legacy unsigned` : ''}.
    </Alert>}
    <Paper variant="outlined" sx={{ overflow: 'hidden' }}>
      <FilterToolbar component="form" onSubmit={(event) => { event.preventDefault(); setPage(0); setFilters({ ...draft }); }} sx={{ flexWrap: 'wrap', rowGap: 1.5 }}>
        <TextField select size="small" label="Action" value={draft.action} onChange={change('action')} sx={{ flex: { md: '1 1 200px' } }}>
          <MenuItem value="">All actions</MenuItem>{(events.data?.actions || []).map((value) => <MenuItem key={value} value={value}>{humanize(value)}</MenuItem>)}
        </TextField>
        <TextField size="small" label="Actor" placeholder="Username, system or customer" value={draft.actor} onChange={change('actor')} sx={{ flex: { md: '1 1 170px' } }} />
        <TextField size="small" label="Entity ID" value={draft.entity_id} onChange={change('entity_id')} sx={{ flex: { md: '1 1 170px' } }} />
        <TextField select size="small" label="Outcome" value={draft.outcome} onChange={change('outcome')} sx={{ flex: { md: '1 1 120px' } }}>
          <MenuItem value="">Any outcome</MenuItem><MenuItem value="SUCCESS">Success</MenuItem><MenuItem value="FAILURE">Failure</MenuItem><MenuItem value="DENIED">Denied</MenuItem>
        </TextField>
        <TextField size="small" type="date" label="From" value={draft.date_from} onChange={change('date_from')} slotProps={{ inputLabel: { shrink: true } }} />
        <TextField size="small" type="date" label="To" value={draft.date_to} onChange={change('date_to')} slotProps={{ inputLabel: { shrink: true } }} />
        <Button type="submit" variant="contained">Filter</Button>
        <Button color="inherit" sx={{ color: 'text.secondary' }} onClick={() => { setDraft(empty); setFilters(empty); setPage(0); }}>Clear</Button>
      </FilterToolbar>
      {events.error && <Box sx={{ px: 2.5 }}><ErrorAlert error={events.error} onRetry={events.retry} /></Box>}
      {!events.data && !events.error ? <LoadingSkeleton rows={6} /> : events.data && (events.data.items.length === 0 ?
        <EmptyState icon="audit" title="No events found" description="Try a different filter or date range." /> :
        <DataTable size="small" minWidth={900} aria-label="Audit events">
          <TableHead><TableRow><TableCell /><TableCell>Time (UTC)</TableCell><TableCell>Action</TableCell><TableCell>Actor</TableCell><TableCell>Entity</TableCell><TableCell>Outcome</TableCell><TableCell>Signature</TableCell></TableRow></TableHead>
          <TableBody>{events.data.items.map((item) => <EventRow key={item.id} item={item} />)}</TableBody>
        </DataTable>)}
      {events.data && <TablePagination component="div" count={events.data.total} page={page} rowsPerPage={pageSize} rowsPerPageOptions={[25, 50, 100]}
        onPageChange={(_, next) => setPage(next)} onRowsPerPageChange={(event) => { setPageSize(Number(event.target.value)); setPage(0); }} />}
    </Paper>
    <Stack direction="row" spacing={1} alignItems="center" sx={{ mt: 1.5, color: 'text.secondary' }}>
      <Icon name="shield" sx={{ fontSize: 15 }} />
      <Typography variant="caption">Events are signed when written; verification detects changes made outside the application. Audit details never include passwords, tokens or document contents.</Typography>
    </Stack>
  </>;
}
