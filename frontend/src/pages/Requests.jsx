import { useEffect, useState } from 'react';
import { Alert, Autocomplete, Box, Button, Checkbox, Divider, FormControl, FormControlLabel, FormGroup, FormHelperText, FormLabel, MenuItem, Paper, Stack, TextField, ToggleButton, ToggleButtonGroup, Typography } from '@mui/material';
import { Link, useNavigate, useOutletContext, useSearchParams } from 'react-router-dom';
import { api, queryString } from '../api';
import RequestTable from '../components/RequestTable';
import { SummaryGrid, useRequestSummary } from '../components/RequestSummary';
import Icon from '../components/Icon';
import { documentLabels, ErrorAlert, isStaff, PageHeading, priorities, priorityLabels } from '../components/Shared';
import { tokens } from '../theme';
import { MOBILE_MESSAGE, MOBILE_PATTERN, today } from '../validation';

export { RequestDetails } from './RequestDetails';

export function Requests() {
  const { user } = useOutletContext();
  const summary = useRequestSummary();
  const staff = isStaff(user);
  const cards = [
    { label: 'Total requests', key: 'total', icon: 'requests', tone: 'blue' },
    { label: 'Awaiting customer', key: 'awaiting_customer', icon: 'clock', tone: 'amber' },
    { label: 'Submitted / verifying', key: 'in_progress', icon: 'verify', tone: 'teal' },
    { label: 'Pending review', key: 'requiring_review', icon: 'review', tone: 'purple' },
    { label: 'Approved', key: 'completed', icon: 'check', tone: 'green' },
  ];
  return <><PageHeading title="KYC Requests" description={user.role === 'BANK_REVIEWER' ? 'Customer identity verification requests assigned to you.' : 'Track and manage customer identity verification requests.'}
    action={staff && <Button component={Link} to="/bank/requests/new" variant="contained" startIcon={<Icon name="plus" />}>Create request</Button>} />
    <SummaryGrid {...summary} cards={cards} />
    <RequestTable canCreate={staff} role={user.role} />
  </>;
}

function DocumentSelector({ value, onChange, error }) {
  return <FormControl component="fieldset" error={Boolean(error)} fullWidth><FormLabel component="legend" sx={{ fontWeight: 600, fontSize: 14 }}>Required documents (select at least one)</FormLabel>
    <FormGroup sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 1.25, mt: 1 }}>
      {Object.entries(documentLabels).map(([key, label]) => <FormControlLabel key={key} label={label} sx={{ m: 0, border: 1, borderColor: value.includes(key) ? 'primary.main' : 'divider', borderRadius: 2, px: 1, bgcolor: value.includes(key) ? tokens.blueSoft : 'background.paper', '& .MuiFormControlLabel-label': { fontSize: 14, fontWeight: 500 } }}
        control={<Checkbox checked={value.includes(key)} onChange={(event) => onChange(event.target.checked ? [...value, key] : value.filter((item) => item !== key))} />} />)}
    </FormGroup>{error && <FormHelperText>{error}</FormHelperText>}
  </FormControl>;
}

function FormSection({ number, title, description, children }) {
  return <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '230px minmax(0, 1fr)' }, gap: 2, py: 3 }}>
    <Stack direction="row" spacing={1.5} alignItems="flex-start">
      <Box sx={{ width: 27, height: 27, borderRadius: 1.5, bgcolor: tokens.blueSoft, color: 'primary.main', display: 'grid', placeItems: 'center', fontWeight: 700, fontSize: 12, flexShrink: 0 }}>{number}</Box>
      <Box><Typography variant="h6">{title}</Typography><Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>{description}</Typography></Box>
    </Stack>
    <Box sx={{ maxWidth: 680, width: '100%' }}>{children}</Box>
  </Box>;
}

const emptyNewCustomer = { full_name: '', mobile: '', email: '', date_of_birth: '', address: '' };

function useMembers(kind) {
  const [members, setMembers] = useState([]);
  useEffect(() => {
    const controller = new AbortController();
    api(`/kyc-requests/${kind}`, { signal: controller.signal }).then(setMembers).catch(() => setMembers([]));
    return () => controller.abort();
  }, [kind]);
  return members;
}

// Create form: existing or new customer, documents, priority, assignment and due date.
function NewRequestForm({ onCancel, onSave, initialCustomerId }) {
  const [mode, setMode] = useState('existing');
  const [customer, setCustomer] = useState(null);
  const [newCustomer, setNewCustomer] = useState(emptyNewCustomer);
  const [form, setForm] = useState({ required_documents: [], priority: 'NORMAL', assigned_executive_id: '', assigned_reviewer_id: '', due_date: '', remarks: '' });
  const [search, setSearch] = useState('');
  const [options, setOptions] = useState([]);
  const [error, setError] = useState('');
  const [fieldErrors, setFieldErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const executives = useMembers('executives');
  const reviewers = useMembers('reviewers');

  useEffect(() => {
    if (mode !== 'existing') return undefined;
    const controller = new AbortController();
    api(`/customers?${queryString({ search, status: 'ACTIVE', page_size: 50 })}`, { signal: controller.signal })
      .then((data) => setOptions(data.items))
      .catch((err) => { if (err.name !== 'AbortError') setError(err.message); });
    return () => controller.abort();
  }, [search, mode]);
  useEffect(() => {
    if (!initialCustomerId) return;
    api(`/customers/${encodeURIComponent(initialCustomerId)}`).then((item) => { if (item.status === 'ACTIVE') setCustomer(item); }).catch(() => {});
  }, [initialCustomerId]);

  const set = (key) => (event) => { setForm({ ...form, [key]: event.target.value }); setFieldErrors((previous) => ({ ...previous, [key]: '' })); };
  const setNew = (key) => (event) => { setNewCustomer({ ...newCustomer, [key]: event.target.value }); setFieldErrors((previous) => ({ ...previous, [key]: '' })); };

  async function submit(asDraft) {
    setError('');
    const errors = {};
    if (mode === 'existing' && !customer) errors.customer = 'Select a customer.';
    if (mode === 'new') {
      if (!newCustomer.full_name.trim()) errors.full_name = 'Full name is required.';
      if (!MOBILE_PATTERN.test(newCustomer.mobile.replace(/[\s()-]/g, ''))) errors.mobile = MOBILE_MESSAGE;
      if (newCustomer.date_of_birth && newCustomer.date_of_birth > today()) errors.date_of_birth = 'Date of birth cannot be in the future.';
    }
    if (!form.required_documents.length) errors.documents = 'Select at least one required document.';
    if (form.due_date && form.due_date < today()) errors.due_date = 'Due date cannot be in the past.';
    setFieldErrors(errors);
    if (Object.keys(errors).length) return;
    setBusy(true);
    try {
      await onSave({
        ...(mode === 'existing' ? { customer_id: customer.id } : { new_customer: {
          full_name: newCustomer.full_name.trim(), mobile: newCustomer.mobile, email: newCustomer.email || null,
          date_of_birth: newCustomer.date_of_birth || null, address: newCustomer.address || null,
        } }),
        required_documents: form.required_documents, priority: form.priority,
        assigned_executive_id: form.assigned_executive_id || null, assigned_reviewer_id: form.assigned_reviewer_id || null,
        due_date: form.due_date || null, remarks: form.remarks || null, save_as_draft: asDraft,
      });
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }

  return <Paper variant="outlined" sx={{ px: { xs: 2, md: 3 } }}><Box component="form" noValidate onSubmit={(event) => { event.preventDefault(); submit(false); }}>
    {error && <Box sx={{ pt: 2 }}><ErrorAlert error={error} /></Box>}
    <FormSection number="01" title="Customer" description="Choose an existing customer or register a new one with this request.">
      <ToggleButtonGroup exclusive size="small" value={mode} onChange={(_, value) => value && setMode(value)} aria-label="Customer source" sx={{ mb: 2, bgcolor: tokens.surfaceMuted, p: 0.25, borderRadius: 2, '& .MuiToggleButton-root': { border: 0, borderRadius: '6px !important' } }}>
        <ToggleButton value="existing">Existing customer</ToggleButton><ToggleButton value="new">New customer</ToggleButton>
      </ToggleButtonGroup>
      {mode === 'existing' ? <Autocomplete options={options} value={customer} filterOptions={(values) => values} isOptionEqualToValue={(a, b) => a.id === b.id}
        getOptionLabel={(item) => `${item.full_name} · ${item.mobile} · ${item.reference}`}
        onInputChange={(_, value, reason) => { if (reason === 'input' || reason === 'clear') setSearch(value); }}
        onChange={(_, value) => { setCustomer(value); setFieldErrors((previous) => ({ ...previous, customer: '' })); }}
        renderInput={(params) => <TextField {...params} label="Customer" required error={Boolean(fieldErrors.customer)} helperText={fieldErrors.customer || 'Search active customers by name, reference, email, or mobile.'} />} /> :
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, gap: 2 }}>
          <TextField label="Full name" required value={newCustomer.full_name} onChange={setNew('full_name')} inputProps={{ maxLength: 150 }} error={Boolean(fieldErrors.full_name)} helperText={fieldErrors.full_name} />
          <TextField label="Mobile number" required value={newCustomer.mobile} onChange={setNew('mobile')} inputProps={{ maxLength: 30 }} error={Boolean(fieldErrors.mobile)} helperText={fieldErrors.mobile || 'Must be unique within your bank.'} />
          <TextField label="Email (optional)" type="email" value={newCustomer.email} onChange={setNew('email')} inputProps={{ maxLength: 254 }} />
          <TextField label="Date of birth (optional)" type="date" value={newCustomer.date_of_birth} onChange={setNew('date_of_birth')} slotProps={{ inputLabel: { shrink: true } }} error={Boolean(fieldErrors.date_of_birth)} helperText={fieldErrors.date_of_birth} />
          <TextField label="Address (optional)" multiline minRows={2} value={newCustomer.address} onChange={setNew('address')} inputProps={{ maxLength: 500 }} sx={{ gridColumn: { sm: 'span 2' } }} />
        </Box>}
    </FormSection><Divider />
    <FormSection number="02" title="Required documents" description="Select only the documents needed for this verification.">
      <DocumentSelector value={form.required_documents} error={fieldErrors.documents} onChange={(value) => { setForm({ ...form, required_documents: value }); setFieldErrors((previous) => ({ ...previous, documents: '' })); }} />
    </FormSection><Divider />
    <FormSection number="03" title="Priority and assignment" description="Set urgency and who handles the request.">
      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: 'repeat(3, minmax(0, 1fr))' }, gap: 2 }}>
        <TextField select label="Priority" value={form.priority} onChange={set('priority')}>{priorities.map((value) => <MenuItem key={value} value={value}>{priorityLabels[value]}</MenuItem>)}</TextField>
        <TextField select label="KYC executive" value={form.assigned_executive_id} onChange={set('assigned_executive_id')} helperText={executives.length ? ' ' : 'No active executives'}>
          <MenuItem value="">Unassigned</MenuItem>{executives.map((item) => <MenuItem key={item.id} value={item.id}>{item.username}</MenuItem>)}
        </TextField>
        <TextField select label="Reviewer" value={form.assigned_reviewer_id} onChange={set('assigned_reviewer_id')} helperText={reviewers.length ? ' ' : 'No active reviewers'}>
          <MenuItem value="">Unassigned</MenuItem>{reviewers.map((item) => <MenuItem key={item.id} value={item.id}>{item.username}{item.is_available === false ? ' (away)' : ''}</MenuItem>)}
        </TextField>
      </Box>
    </FormSection><Divider />
    <FormSection number="04" title="Request details" description="Optional due date and internal remarks.">
      <Stack spacing={2}>
        <TextField label="Due date (optional)" type="date" value={form.due_date} onChange={set('due_date')} slotProps={{ inputLabel: { shrink: true }, htmlInput: { min: today() } }} error={Boolean(fieldErrors.due_date)} helperText={fieldErrors.due_date} />
        <TextField label="Remarks (optional)" multiline minRows={3} inputProps={{ maxLength: 1000 }} value={form.remarks} onChange={set('remarks')} helperText="Internal only. Do not enter document numbers or sensitive contents." />
      </Stack>
    </FormSection><Divider />
    <Stack direction={{ xs: 'column-reverse', sm: 'row' }} spacing={1} justifyContent="flex-end" sx={{ py: 2.5 }}>
      <Button onClick={onCancel} disabled={busy} color="inherit">Cancel</Button>
      <Button variant="outlined" disabled={busy} onClick={() => submit(true)}>Save as draft</Button>
      <Button type="submit" variant="contained" disabled={busy}>{busy ? 'Saving…' : 'Create request'}</Button>
    </Stack>
  </Box></Paper>;
}

// Edit form for draft and initiated requests.
export function EditRequestForm({ record, onCancel, onSave }) {
  const [form, setForm] = useState({ required_documents: record.required_documents, priority: record.priority, due_date: record.due_date || '', remarks: record.remarks || '' });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function submit(event) {
    event.preventDefault(); setError('');
    if (!form.required_documents.length) { setError('Select at least one required document.'); return; }
    setBusy(true);
    try { await onSave({ ...form, due_date: form.due_date || null, remarks: form.remarks || null, version: record.version }); }
    catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  return <Paper variant="outlined" sx={{ px: { xs: 2, md: 3 }, mb: 2.5 }}><Box component="form" onSubmit={submit}>
    {error && <Box sx={{ pt: 2 }}><ErrorAlert error={error} /></Box>}
    <FormSection number="01" title="Required documents" description="Documents the customer must provide.">
      <DocumentSelector value={form.required_documents} onChange={(value) => setForm({ ...form, required_documents: value })} />
    </FormSection><Divider />
    <FormSection number="02" title="Request details" description="Priority, due date and internal remarks.">
      <Stack spacing={2}>
        <TextField select label="Priority" value={form.priority} onChange={(event) => setForm({ ...form, priority: event.target.value })}>{priorities.map((value) => <MenuItem key={value} value={value}>{priorityLabels[value]}</MenuItem>)}</TextField>
        <TextField label="Due date (optional)" type="date" value={form.due_date} onChange={(event) => setForm({ ...form, due_date: event.target.value })} slotProps={{ inputLabel: { shrink: true } }} />
        <TextField label="Remarks (optional)" multiline minRows={3} inputProps={{ maxLength: 1000 }} value={form.remarks} onChange={(event) => setForm({ ...form, remarks: event.target.value })} helperText="Internal only. Do not enter document numbers or sensitive contents." />
      </Stack>
    </FormSection><Divider />
    <Stack direction="row" spacing={1} justifyContent="flex-end" sx={{ py: 2.5 }}><Button onClick={onCancel} disabled={busy} color="inherit">Cancel</Button><Button type="submit" variant="contained" disabled={busy}>{busy ? 'Saving…' : 'Save changes'}</Button></Stack>
  </Box></Paper>;
}

export function NewRequest() {
  const { user } = useOutletContext();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  if (!isStaff(user)) return <Alert severity="warning">Only bank administrators and KYC executives can create requests.</Alert>;
  return <><PageHeading title="Create KYC request" description="A unique KYC reference is generated when the request is saved." />
    <NewRequestForm initialCustomerId={params.get('customer')} onCancel={() => navigate('/bank/requests')} onSave={async (payload) => {
      const record = await api('/kyc-requests', { method: 'POST', body: JSON.stringify(payload) });
      navigate(`/bank/requests/${record.id}`, { replace: true });
    }} />
  </>;
}
