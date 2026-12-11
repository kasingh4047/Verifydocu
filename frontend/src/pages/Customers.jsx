import { useEffect, useState } from 'react';
import { Alert, Box, Button, Divider, IconButton, Menu, MenuItem, Paper, Stack, TableBody, TableCell, TableHead, TablePagination, TableRow, TableSortLabel, TextField, Typography } from '@mui/material';
import { Link, useLocation, useNavigate, useOutletContext, useParams } from 'react-router-dom';
import { api, queryString } from '../api';
import Icon from '../components/Icon';
import RequestTable from '../components/RequestTable';
import {
  ConfirmDialog, DataTable, DetailGrid, DetailItem, EmptyState, ErrorAlert, FilterToolbar, formatDate, formatShortDate, isStaff,
  Loading, PageHeading, SearchInput, SectionCard, StatusChip, statusLabel, statuses,
} from '../components/Shared';
import { isValidEmail, MOBILE_MESSAGE, MOBILE_PATTERN, normalizedPhone, today } from '../validation';
import { requestErasure } from '../services/admin';
import { RekycStatusChip, riskLabels, StartRekyc } from '../components/requests/Rekyc';

const staffOnly = <Alert severity="warning">Only bank administrators and KYC executives can manage customers.</Alert>;
const emptyFilters = { search: '', status: '', kyc_status: '' };

function SortHeader({ id, label, sort, onSort }) {
  return <TableCell sortDirection={sort.key === id ? sort.order : false}>
    <TableSortLabel active={sort.key === id} direction={sort.key === id ? sort.order : 'asc'} onClick={() => onSort(id)}>{label}</TableSortLabel>
  </TableCell>;
}

export function CustomerList() {
  const { user } = useOutletContext();
  const [draft, setDraft] = useState(emptyFilters);
  const [filters, setFilters] = useState(emptyFilters);
  const [sort, setSort] = useState({ key: 'created_at', order: 'desc' });
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(10);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [menu, setMenu] = useState(null);
  const staff = isStaff(user);
  useEffect(() => {
    if (!staff) return undefined;
    const controller = new AbortController();
    setLoading(true); setData(null); setError('');
    api(`/customers?${queryString({ ...filters, sort: sort.key, order: sort.order, page: page + 1, page_size: pageSize })}`, { signal: controller.signal })
      .then(setData).catch((err) => { if (err.name !== 'AbortError') setError(err.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [filters, sort, page, pageSize, staff, attempt]);
  if (!staff) return staffOnly;
  const isFiltered = Object.values(filters).some(Boolean);
  const onSort = (key) => { setSort((current) => ({ key, order: current.key === key && current.order === 'desc' ? 'asc' : 'desc' })); setPage(0); };
  const change = (key) => (event) => setDraft({ ...draft, [key]: event.target.value });

  return <>
    <PageHeading title="Customers" description="Customer records for your bank. Mobile numbers are unique within the bank." action={<Button component={Link} to="/bank/customers/new" variant="contained" startIcon={<Icon name="plus" />}>Create customer</Button>} />
    <Paper variant="outlined" sx={{ overflow: 'hidden' }}>
      <FilterToolbar component="form" onSubmit={(event) => { event.preventDefault(); setPage(0); setFilters({ ...draft, search: draft.search.trim() }); }} sx={{ flexWrap: 'wrap', rowGap: 1.5 }}>
        <SearchInput label="Search customers" placeholder="Name, reference, email or mobile" value={draft.search} onChange={change('search')} sx={{ flex: { xs: 'none', md: '2 1 240px' } }} />
        <TextField select size="small" label="KYC status" value={draft.kyc_status} onChange={change('kyc_status')} sx={{ flex: { xs: 'none', md: '1 1 180px' } }}>
          <MenuItem value="">Any KYC status</MenuItem><MenuItem value="NONE">No KYC requests</MenuItem>
          {statuses.map((value) => <MenuItem key={value} value={value}>{statusLabel(value)}</MenuItem>)}
        </TextField>
        <TextField select size="small" label="Record status" value={draft.status} onChange={change('status')} sx={{ flex: { xs: 'none', md: '1 1 140px' } }}>
          <MenuItem value="">All records</MenuItem><MenuItem value="ACTIVE">Active</MenuItem><MenuItem value="INACTIVE">Inactive</MenuItem>
        </TextField>
        <Button type="submit" variant="contained">Search</Button>
        <Button type="button" onClick={() => { setDraft(emptyFilters); setFilters(emptyFilters); setPage(0); }} color="inherit" sx={{ color: 'text.secondary' }}>Clear</Button>
      </FilterToolbar>
      <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ px: 2.5, py: 1.5, borderTop: 1, borderColor: 'divider' }}>
        <Typography variant="h6" component="h2">Customer directory</Typography>
        {data && <Typography variant="body2" color="text.secondary">{data.total} {data.total === 1 ? 'customer' : 'customers'} found</Typography>}
      </Stack>
      {error && <Box sx={{ px: 2.5 }}><ErrorAlert error={error} onRetry={() => setAttempt((value) => value + 1)} /></Box>}
      {loading ? <Loading /> : data && <>
        {data.items.length === 0 ? <EmptyState title={isFiltered ? 'No matching customers' : 'No customers yet'} description={isFiltered ? 'Try another name, reference, email, mobile number or filter.' : 'Create a customer record to start a verification request.'}
          action={!isFiltered && <Button component={Link} to="/bank/customers/new" variant="contained" startIcon={<Icon name="plus" />}>Create customer</Button>} /> :
          <DataTable size="small" minWidth={880}><TableHead><TableRow>
            <SortHeader id="full_name" label="Customer" sort={sort} onSort={onSort} />
            <SortHeader id="reference" label="Reference" sort={sort} onSort={onSort} />
            <TableCell>Mobile</TableCell><TableCell>Email</TableCell><TableCell>KYC status</TableCell><TableCell>Record</TableCell>
            <SortHeader id="created_at" label="Created" sort={sort} onSort={onSort} />
            <TableCell align="right">Actions</TableCell></TableRow></TableHead>
            <TableBody>{data.items.map((row) => <TableRow key={row.id} hover>
              <TableCell><Typography component={Link} to={`/bank/customers/${row.id}`} variant="body2" sx={{ color: 'text.primary', textDecoration: 'none', fontWeight: 650 }}>{row.full_name}</Typography></TableCell>
              <TableCell sx={{ fontFamily: 'ui-monospace, SFMono-Regular, Consolas, monospace', fontSize: 12.5, whiteSpace: 'nowrap' }}>{row.reference}</TableCell>
              <TableCell sx={{ whiteSpace: 'nowrap' }}>{row.mobile}</TableCell><TableCell>{row.email || '—'}</TableCell>
              <TableCell>{row.kyc_status ? <StatusChip status={row.kyc_status} /> : <Typography variant="caption" color="text.secondary">No requests</Typography>}</TableCell>
              <TableCell><StatusChip status={row.status} /></TableCell>
              <TableCell sx={{ whiteSpace: 'nowrap', color: 'text.secondary' }}>{formatShortDate(row.created_at)}</TableCell>
              <TableCell align="right"><IconButton aria-label={`Actions for ${row.full_name}`} onClick={(event) => setMenu({ anchor: event.currentTarget, id: row.id })}><Icon name="more" fontSize="small" /></IconButton></TableCell>
            </TableRow>)}</TableBody>
          </DataTable>}
        <TablePagination component="div" count={data.total} page={page} rowsPerPage={pageSize} rowsPerPageOptions={[10, 25, 50]} onPageChange={(_, next) => setPage(next)}
          onRowsPerPageChange={(event) => { setPageSize(Number(event.target.value)); setPage(0); }} />
      </>}
      <Menu anchorEl={menu?.anchor} open={Boolean(menu)} onClose={() => setMenu(null)}>
        <MenuItem component={Link} to={`/bank/customers/${menu?.id}`} onClick={() => setMenu(null)}>View customer</MenuItem>
        <MenuItem component={Link} to={`/bank/customers/${menu?.id}`} state={{ edit: true }} onClick={() => setMenu(null)}>Edit customer</MenuItem>
        <MenuItem component={Link} to={`/bank/requests/new?customer=${menu?.id}`} onClick={() => setMenu(null)}>New KYC request</MenuItem>
      </Menu>
    </Paper>
  </>;
}

const emptyCustomer = { full_name: '', email: '', mobile: '', date_of_birth: '', address: '', status: 'ACTIVE' };

function CustomerForm({ initial = emptyCustomer, onSave, onCancel }) {
  const [form, setForm] = useState({ ...emptyCustomer, ...initial });
  const [duplicates, setDuplicates] = useState(null);
  const [error, setError] = useState('');
  const [fieldErrors, setFieldErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const change = (key) => (event) => { setForm({ ...form, [key]: event.target.value }); setFieldErrors((previous) => ({ ...previous, [key]: '' })); };

  async function save() {
    setBusy(true); setError('');
    try {
      await onSave({
        full_name: form.full_name.trim(), email: form.email || null, mobile: form.mobile,
        date_of_birth: form.date_of_birth || null, address: form.address || null,
        status: form.status, ...(form.version ? { version: form.version } : {}),
      });
    } catch (err) {
      setError(err.message);
      setDuplicates(null);
    } finally { setBusy(false); }
  }

  async function submit(event) {
    event.preventDefault();
    setError('');
    const errors = {};
    if (!form.full_name.trim()) errors.full_name = 'Full name is required.';
    if (!MOBILE_PATTERN.test(normalizedPhone(form.mobile))) errors.mobile = MOBILE_MESSAGE;
    if (!isValidEmail(form.email || '')) errors.email = 'Enter a valid email address.';
    if (form.date_of_birth && form.date_of_birth > today()) errors.date_of_birth = 'Date of birth cannot be in the future.';
    setFieldErrors(errors);
    if (Object.keys(errors).length) return;
    setBusy(true);
    try {
      const results = await api(`/customers/duplicates?${queryString({ full_name: form.full_name.trim(), email: form.email, exclude_id: form.id })}`);
      if (results.length) setDuplicates(results);
      else await save();
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }

  return <Paper variant="outlined" sx={{ p: { xs: 2.5, md: 3 } }}><Stack component="form" noValidate spacing={3} onSubmit={submit}>
    <ErrorAlert error={error} />
    <Box><Typography variant="h6">Personal information</Typography><Typography variant="body2" color="text.secondary" sx={{ mt: 0.5, mb: 2 }}>Basic details for the customer record.</Typography>
      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, gap: 2 }}>
        <TextField label="Full name" required inputProps={{ maxLength: 150 }} value={form.full_name} onChange={change('full_name')} error={Boolean(fieldErrors.full_name)} helperText={fieldErrors.full_name} />
        <TextField label="Date of birth (optional)" type="date" value={form.date_of_birth || ''} onChange={change('date_of_birth')} slotProps={{ inputLabel: { shrink: true }, htmlInput: { max: today() } }} error={Boolean(fieldErrors.date_of_birth)} helperText={fieldErrors.date_of_birth} />
      </Box>
    </Box><Divider />
    <Box><Typography variant="h6">Contact information</Typography><Typography variant="body2" color="text.secondary" sx={{ mt: 0.5, mb: 2 }}>Contact details are unverified and must not be used for secure KYC communication.</Typography>
      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, gap: 2 }}>
        <TextField label="Mobile number" required inputProps={{ maxLength: 30 }} value={form.mobile} onChange={change('mobile')} error={Boolean(fieldErrors.mobile)} helperText={fieldErrors.mobile || 'Indian mobile number; unique within your bank.'} />
        <TextField label="Email (optional)" type="email" inputProps={{ maxLength: 254 }} value={form.email || ''} onChange={change('email')} error={Boolean(fieldErrors.email)} helperText={fieldErrors.email || 'May be shared with other customers.'} />
        <TextField label="Address (optional)" multiline minRows={2} inputProps={{ maxLength: 500 }} value={form.address || ''} onChange={change('address')} sx={{ gridColumn: { md: 'span 2' } }} />
      </Box>
    </Box><Divider />
    <Box><Typography variant="h6" sx={{ mb: 2 }}>Record status</Typography><TextField select label="Status" value={form.status} onChange={change('status')} sx={{ minWidth: 200 }}><MenuItem value="ACTIVE">Active</MenuItem><MenuItem value="INACTIVE">Inactive</MenuItem></TextField></Box>
    <Divider /><Stack direction="row" justifyContent="flex-end" spacing={1}><Button onClick={onCancel} disabled={busy} color="inherit">Cancel</Button><Button type="submit" variant="contained" disabled={busy}>{busy ? 'Saving…' : 'Save customer'}</Button></Stack>
  </Stack>
    <ConfirmDialog open={Boolean(duplicates)} title="Review possible duplicates" onCancel={() => setDuplicates(null)} onConfirm={save} confirmLabel="Save anyway" busy={busy}>
      <Typography>Customers with the same name or email already exist. Review them before continuing:</Typography>
      {duplicates?.map((row) => <Typography key={row.id} sx={{ mt: 1 }}>{row.full_name} · {row.mobile} · {row.reference}</Typography>)}
      <Typography sx={{ mt: 1 }}>An exact mobile-number duplicate cannot be saved.</Typography>
    </ConfirmDialog>
  </Paper>;
}

export function NewCustomer() {
  const { user } = useOutletContext();
  const navigate = useNavigate();
  if (!isStaff(user)) return staffOnly;
  return <><PageHeading title="Create customer" description="Use synthetic data only. Contact details must be verified before communication." />
    <CustomerForm onSave={async (payload) => {
      const customer = await api('/customers', { method: 'POST', body: JSON.stringify(payload) });
      navigate(`/bank/customers/${customer.id}`, { replace: true });
    }} onCancel={() => navigate('/bank/customers')} />
  </>;
}

function RekycCard({ customer, onChanged }) {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const path = `/customers/${encodeURIComponent(customer.id)}`;
  async function changeRisk(event) {
    setBusy(true); setError('');
    try { onChanged(await api(`${path}/risk`, { method: 'PUT', body: JSON.stringify({ risk_level: event.target.value, version: customer.version }) })); }
    catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  const open = customer.kyc_status && !['APPROVED', 'REJECTED', 'CANCELLED'].includes(customer.kyc_status);
  return <SectionCard title="Periodic re-KYC" titleId="rekyc-title" description="When this customer must be verified again. A higher risk means sooner."
    action={customer.last_kyc_at && customer.status === 'ACTIVE' && !open && <StartRekyc customer={customer} onStarted={() => api(path).then(onChanged).catch(() => {})} />}>
    <ErrorAlert error={error} />
    <TextField select size="small" label="Risk level" value={customer.risk_level} onChange={changeRisk} disabled={busy} sx={{ width: 220, mb: 2.5 }}>
      {Object.entries(riskLabels).map(([value, label]) => <MenuItem key={value} value={value}>{label}</MenuItem>)}
    </TextField>
    <DetailGrid columns={3}>
      <DetailItem label="Last KYC approval">{customer.last_kyc_at ? formatShortDate(customer.last_kyc_at) : 'Not approved yet'}</DetailItem>
      <DetailItem label="Next KYC due">{customer.next_kyc_due ? <>{formatShortDate(customer.next_kyc_due)} <RekycStatusChip customer={customer} /></> : 'Set after the first approval'}</DetailItem>
    </DetailGrid>
  </SectionCard>;
}

export function CustomerDetails() {
  const { user } = useOutletContext();
  const { id } = useParams();
  const location = useLocation();
  const [customer, setCustomer] = useState(null);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState(Boolean(location.state?.edit));
  const [erasure, setErasure] = useState(null);
  const [erasureDone, setErasureDone] = useState(false);
  const staff = isStaff(user);
  useEffect(() => {
    if (!staff) return undefined;
    const controller = new AbortController();
    api(`/customers/${encodeURIComponent(id)}`, { signal: controller.signal }).then(setCustomer).catch((err) => { if (err.name !== 'AbortError') setError(err.message); });
    return () => controller.abort();
  }, [id, staff]);
  if (!staff) return staffOnly;
  if (error) return <ErrorAlert error={error} />;
  if (!customer) return <Loading />;
  return <><PageHeading eyebrow={customer.reference} title={customer.full_name} description={`Customer since ${formatShortDate(customer.created_at)}`}
    action={!editing && <Stack direction="row" spacing={1}>
      <Button variant="outlined" onClick={() => setEditing(true)}>Edit customer</Button>
      <Button color="error" onClick={() => setErasure({ reason: '', error: '' })}>Request data erasure</Button>
      {customer.status === 'ACTIVE' && <Button variant="contained" component={Link} to={`/bank/requests/new?customer=${customer.id}`} startIcon={<Icon name="plus" />}>New KYC request</Button>}
    </Stack>} />
    {erasureDone && <Alert severity="success" sx={{ mb: 2 }}>Erasure request recorded. A different administrator must approve it under Settings → Erasure requests.</Alert>}
    <ConfirmDialog open={Boolean(erasure)} title="Request erasure of this customer's data?" confirmLabel="Record request" onCancel={() => setErasure(null)} onConfirm={async () => {
      if ((erasure?.reason || '').trim().length < 10) { setErasure({ ...erasure, error: 'Describe the request in at least 10 characters.' }); return; }
      try { await requestErasure({ customer_id: customer.id, reason: erasure.reason.trim() }); setErasure(null); setErasureDone(true); }
      catch (err) { setErasure({ ...erasure, error: err.message }); }
    }}>
      <Typography sx={{ mb: 1.5 }}>Record a data erasure request received from the customer. Erasure runs only after approval by another administrator, once open applications are closed and the retention period allows.</Typography>
      {erasure?.error && <Alert severity="error" sx={{ mb: 1.5 }}>{erasure.error}</Alert>}
      <TextField fullWidth multiline minRows={2} label="How and when the customer asked" value={erasure?.reason || ''} onChange={(event) => setErasure({ ...erasure, reason: event.target.value })} />
    </ConfirmDialog>
    {editing ? <CustomerForm initial={customer} onCancel={() => setEditing(false)} onSave={async (payload) => {
      const updated = await api(`/customers/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(payload) });
      setCustomer(updated); setEditing(false);
    }} /> : <Stack spacing={2.5}>
      <SectionCard title="Customer information" titleId="customer-info-title" action={<StatusChip status={customer.status} />}>
        <DetailGrid columns={3}>
          <DetailItem label="Customer reference">{customer.reference}</DetailItem>
          <DetailItem label="Mobile">{customer.mobile} <Typography component="span" variant="caption" color="text.secondary">(unverified)</Typography></DetailItem>
          <DetailItem label="Email">{customer.email || 'Not provided'}</DetailItem>
          <DetailItem label="Date of birth">{customer.date_of_birth ? formatShortDate(customer.date_of_birth) : 'Not provided'}</DetailItem>
          <DetailItem label="Address">{customer.address || 'Not provided'}</DetailItem>
          <DetailItem label="Latest KYC status">{customer.kyc_status ? statusLabel(customer.kyc_status) : 'No requests'}</DetailItem>
          <DetailItem label="Created (UTC)">{formatDate(customer.created_at)}</DetailItem>
          <DetailItem label="Last updated (UTC)">{formatDate(customer.updated_at)}</DetailItem>
          <DetailItem label="KYC requests">{customer.request_count}</DetailItem>
        </DetailGrid>
      </SectionCard>
      <RekycCard customer={customer} onChanged={setCustomer} />
      <RequestTable compact title="KYC history" role={user.role} fixed={{ customer_id: customer.id }} />
    </Stack>}
  </>;
}
