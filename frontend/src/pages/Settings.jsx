import { useEffect, useState } from 'react';
import {
  Alert, Box, Button, Checkbox, Chip, FormControlLabel, FormGroup, MenuItem, Paper, Stack, Switch, Tab, TableBody, TableCell, TableHead,
  TableRow, Tabs, TextField, Typography,
} from '@mui/material';
import { useOutletContext } from 'react-router-dom';
import { OneTimeSecret } from '../components/admin/Secrets';
import {
  ConfirmDialog, DataTable, ErrorAlert, formatDate, LoadingSkeleton, PageHeading, roleLabels, SectionCard, StatusChip,
} from '../components/Shared';
import useApiResource from '../hooks/useApiResource';
import {
  createUser, decideErasure, getSettings, listErasures, listUsers, resetPassword, runRetention, saveSettings, updateUser,
} from '../services/admin';
import { tokens } from '../theme';

const BANK_ROLE_OPTIONS = ['BANK_ADMIN', 'KYC_EXECUTIVE', 'BANK_REVIEWER', 'AUDITOR'];

function RoleChecklist({ label, options, value, onChange, disabled }) {
  return <Box><Typography variant="subtitle2" sx={{ mb: 0.5 }}>{label}</Typography>
    <FormGroup row>{options.map((role) => <FormControlLabel key={role} disabled={disabled} label={roleLabels[role]}
      control={<Checkbox checked={value.includes(role)} onChange={(event) => onChange(event.target.checked ? [...value, role] : value.filter((item) => item !== role))} />} />)}</FormGroup>
  </Box>;
}

function NumberField({ label, value, onChange, disabled, helper, min, max, step = 1 }) {
  return <TextField type="number" label={label} value={value} disabled={disabled} helperText={helper} onChange={(event) => onChange(Number(event.target.value))}
    slotProps={{ htmlInput: { min, max, step } }} />;
}

const SLA_FIELDS = [['sla_urgent_hours', 'Urgent'], ['sla_high_hours', 'High'], ['sla_normal_hours', 'Normal'], ['sla_low_hours', 'Low']];

const REKYC_FIELDS = [['rekyc_high_years', 'High risk'], ['rekyc_medium_years', 'Medium risk'], ['rekyc_low_years', 'Low risk']];

function rekycError(form) {
  const years = REKYC_FIELDS.map(([key]) => form[key]);
  if (years.some((value) => !Number.isInteger(value) || value < 1 || value > 10)) return 'Enter whole years from 1 to 10 for each risk level.';
  if (years.some((value, index) => index > 0 && value < years[index - 1])) return 'A higher-risk customer cannot have a longer re-KYC period than a lower-risk one.';
  if (!Number.isInteger(form.rekyc_due_soon_days) || form.rekyc_due_soon_days < 1 || form.rekyc_due_soon_days > 365) return 'Enter 1 to 365 days for showing customers before their due date.';
  return '';
}

function slaError(form) {
  const hours = SLA_FIELDS.map(([key]) => form[key]);
  if (hours.some((value) => !Number.isInteger(value) || value < 1 || value > 720)) return 'Enter whole hours from 1 to 720 for each review time limit.';
  if (hours.some((value, index) => index > 0 && value < hours[index - 1])) return 'A higher priority cannot have a longer review time limit than a lower one.';
  return '';
}

function PolicySettings({ editable }) {
  const resource = useApiResource((signal) => getSettings(signal), []);
  const [form, setForm] = useState(null);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (resource.data) setForm(resource.data); }, [resource.data]);
  if (!form) return resource.error ? <ErrorAlert error={resource.error} onRetry={resource.retry} /> : <LoadingSkeleton rows={6} />;
  const set = (key) => (value) => { setForm({ ...form, [key]: value }); setSaved(false); };
  async function save() {
    setBusy(true); setError(''); setSaved(false);
    const { mandatory_check_options: _a, download_role_options: _b, export_role_options: _c, updated_at: _d, ...payload } = form;
    try { setForm(await saveSettings(payload)); setSaved(true); } catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  return <Stack spacing={2.5}>
    {!editable && <Alert severity="info">Read-only. Only bank administrators can change settings; every change is recorded in the audit log.</Alert>}
    <ErrorAlert error={error} />
    {saved && <Alert severity="success">Settings saved and recorded in the audit log.</Alert>}
    <SectionCard title="Review policy" titleId="policy-title" description="Approval requires finished checks and accepted documents. Mandatory checks that fail block approval unless overridden.">
      <Stack spacing={2}>
        <FormControlLabel control={<Switch checked={form.allow_override} disabled={!editable} onChange={(event) => set('allow_override')(event.target.checked)} />}
          label="Allow reviewers to approve despite failed mandatory checks, with a documented justification" />
        <Box><Typography variant="subtitle2" sx={{ mb: 0.5 }}>Mandatory checks</Typography>
          <FormGroup sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' } }}>{Object.entries(form.mandatory_check_options).map(([key, label]) =>
            <FormControlLabel key={key} disabled={!editable} label={label} control={<Checkbox checked={form.mandatory_checks.includes(key)}
              onChange={(event) => set('mandatory_checks')(event.target.checked ? [...form.mandatory_checks, key] : form.mandatory_checks.filter((item) => item !== key))} />} />)}
          </FormGroup></Box>
      </Stack>
    </SectionCard>
    <SectionCard title="Reviewer assignment" titleId="assignment-title" description="Who gets a request when the customer submits their documents. Staff can still change the reviewer.">
      <FormControlLabel control={<Switch checked={form.auto_assign_reviewers} disabled={!editable} onChange={(event) => set('auto_assign_reviewers')(event.target.checked)} />}
        label="Assign new requests automatically to the available reviewer with the fewest open requests" />
      <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>If every reviewer is away, requests wait as unassigned and are assigned when a reviewer is available again. When this is off, staff assign each request.</Typography>
    </SectionCard>
    <SectionCard title="Review time limits" titleId="sla-title" description="Hours from the customer's submission to a decision, counted around the clock (nights and weekends included). Changes apply to new submissions; deadlines already given do not move.">
      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: 'repeat(4, minmax(0, 1fr))' } }}>
        {SLA_FIELDS.map(([key, label]) => <NumberField key={key} label={`${label} priority (hours)`} value={form[key]} onChange={set(key)} disabled={!editable} min={1} max={720} />)}
      </Box>
      {slaError(form) && <Alert severity="error" sx={{ mt: 2 }}>{slaError(form)}</Alert>}
    </SectionCard>
    <SectionCard title="Periodic re-KYC" titleId="rekyc-title" description="Years from a customer's last approval until they must be verified again. Saving recalculates every customer's due date. Set these from your bank's compliance policy (for example, applicable RBI requirements).">
      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: 'repeat(4, minmax(0, 1fr))' } }}>
        {REKYC_FIELDS.map(([key, label]) => <NumberField key={key} label={`${label} (years)`} value={form[key]} onChange={set(key)} disabled={!editable} min={1} max={10} />)}
        <NumberField label="Show before due (days)" value={form.rekyc_due_soon_days} onChange={set('rekyc_due_soon_days')} disabled={!editable} min={1} max={365} />
      </Box>
      {rekycError(form) && <Alert severity="error" sx={{ mt: 2 }}>{rekycError(form)}</Alert>}
    </SectionCard>
    <SectionCard title="Verification thresholds" titleId="thresholds-title" description="Applied to new verification runs.">
      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: 'repeat(4, minmax(0, 1fr))' } }}>
        <NumberField label="Name match: pass" value={form.name_match_pass} onChange={set('name_match_pass')} disabled={!editable} min={0.5} max={1} step={0.01} helper="0.5–1.0 similarity" />
        <NumberField label="Name match: warning" value={form.name_match_warn} onChange={set('name_match_warn')} disabled={!editable} min={0.3} max={1} step={0.01} helper="Below this fails" />
        <NumberField label="Expiry warning (days)" value={form.expiry_warning_days} onChange={set('expiry_warning_days')} disabled={!editable} min={0} max={365} />
        <NumberField label="Address proof max age (days)" value={form.address_proof_max_age_days} onChange={set('address_proof_max_age_days')} disabled={!editable} min={30} max={730} />
      </Box>
    </SectionCard>
    <SectionCard title="Access and privacy" titleId="access-title" description="Who may download original documents and export data.">
      <Stack spacing={2}>
        <RoleChecklist label="Download original documents (reviewers must also be assigned)" options={form.download_role_options} value={form.document_download_roles} onChange={set('document_download_roles')} disabled={!editable} />
        <RoleChecklist label="Export reports and data" options={form.export_role_options} value={form.export_roles} onChange={set('export_roles')} disabled={!editable} />
        <FormControlLabel control={<Switch checked={form.mask_pii_in_exports} disabled={!editable} onChange={(event) => set('mask_pii_in_exports')(event.target.checked)} />}
          label="Mask personal data in exports" />
      </Stack>
    </SectionCard>
    <SectionCard title="Retention" titleId="retention-title" description="Set these from your bank's approved retention schedule (for example, applicable RBI KYC record-keeping requirements). DocuVerify applies them; it does not determine them.">
      <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: 'repeat(4, minmax(0, 1fr))' } }}>
        <NumberField label="Document files (days after closure)" value={form.document_retention_days} onChange={set('document_retention_days')} disabled={!editable} min={30} max={3650} />
        <NumberField label="KYC records before erasure (days)" value={form.kyc_data_retention_days} onChange={set('kyc_data_retention_days')} disabled={!editable} min={30} max={3650} />
        <NumberField label="Audit events (days)" value={form.audit_retention_days} onChange={set('audit_retention_days')} disabled={!editable} min={365} max={3650} />
        <NumberField label="Expire idle applications (days)" value={form.incomplete_request_expiry_days} onChange={set('incomplete_request_expiry_days')} disabled={!editable} min={7} max={365} />
      </Box>
    </SectionCard>
    {editable && <Stack direction="row" spacing={1} justifyContent="flex-end">
      <Button onClick={() => setForm(resource.data)} disabled={busy}>Discard changes</Button>
      <Button variant="contained" onClick={save} disabled={busy || Boolean(slaError(form) || rekycError(form))}>{busy ? 'Saving…' : 'Save settings'}</Button>
    </Stack>}
    <Typography variant="caption" color="text.secondary">Last updated {formatDate(form.updated_at)}. These are configurable controls designed with DPDP and RBI KYC practices in mind; they do not certify compliance.</Typography>
  </Stack>;
}

function Users({ currentUser }) {
  const resource = useApiResource((signal) => listUsers(signal), []);
  const [form, setForm] = useState({ username: '', role: 'KYC_EXECUTIVE' });
  const [secret, setSecret] = useState(null);
  const [confirm, setConfirm] = useState(null);
  const [error, setError] = useState('');
  async function run(promise) {
    setError('');
    try { const result = await promise(); resource.retry(); return result; } catch (err) { setError(err.message); return null; }
  }
  async function create(event) {
    event.preventDefault();
    const result = await run(() => createUser(form));
    if (result) { setSecret({ username: result.user.username, value: result.temporary_password }); setForm({ username: '', role: 'KYC_EXECUTIVE' }); }
  }
  async function perform() {
    const { kind, user } = confirm;
    setConfirm(null);
    if (kind === 'reset') {
      const result = await run(() => resetPassword(user.id));
      if (result) setSecret({ username: user.username, value: result.temporary_password });
    } else await run(() => updateUser(user.id, { is_active: kind === 'reactivate' }));
  }
  return <Stack spacing={2.5}>
    <ErrorAlert error={error} />
    {secret && <OneTimeSecret label="Temporary password" value={secret.value} username={secret.username} />}
    <SectionCard title="Add a user" titleId="add-user-title" description="The user receives a temporary password and must change it at first sign-in.">
      <Stack component="form" direction={{ xs: 'column', sm: 'row' }} spacing={1.5} onSubmit={create}>
        <TextField size="small" label="Username" value={form.username} onChange={(event) => setForm({ ...form, username: event.target.value })} required helperText="3–150 letters, digits, dots, hyphens or underscores" sx={{ flex: 2 }} />
        <TextField select size="small" label="Role" value={form.role} onChange={(event) => setForm({ ...form, role: event.target.value })} sx={{ flex: 1 }}>
          {BANK_ROLE_OPTIONS.map((role) => <MenuItem key={role} value={role}>{roleLabels[role]}</MenuItem>)}
        </TextField>
        <Button type="submit" variant="contained" sx={{ alignSelf: 'flex-start' }}>Create user</Button>
      </Stack>
    </SectionCard>
    <Paper variant="outlined" sx={{ overflow: 'hidden' }}>
      {!resource.data ? <LoadingSkeleton rows={4} /> : <DataTable size="small" minWidth={880} aria-label="Bank users">
        <TableHead><TableRow><TableCell>User</TableCell><TableCell>Role</TableCell><TableCell>Status</TableCell><TableCell>New requests</TableCell><TableCell>Open assignments</TableCell><TableCell align="right">Actions</TableCell></TableRow></TableHead>
        <TableBody>{resource.data.map((user) => {
          const self = user.id === currentUser.id;
          return <TableRow key={user.id} hover>
            <TableCell><Typography variant="body2" sx={{ fontWeight: 600 }}>{user.username}{self ? ' (you)' : ''}</Typography>
              {user.must_change_password && <Typography variant="caption" color="text.secondary">Temporary password pending</Typography>}</TableCell>
            <TableCell><TextField select size="small" value={user.role} disabled={self} onChange={(event) => run(() => updateUser(user.id, { role: event.target.value }))}
              slotProps={{ htmlInput: { 'aria-label': `Role for ${user.username}` } }} sx={{ minWidth: 150 }}>
              {BANK_ROLE_OPTIONS.map((role) => <MenuItem key={role} value={role}>{roleLabels[role]}</MenuItem>)}
            </TextField></TableCell>
            <TableCell><StatusChip status={user.is_active ? 'ACTIVE' : 'INACTIVE'} /></TableCell>
            <TableCell>{user.role === 'BANK_REVIEWER' && user.is_active ? <FormControlLabel label={<Typography variant="body2">{user.is_available ? 'Available' : 'Away'}</Typography>}
              control={<Switch size="small" checked={user.is_available} onChange={(event) => run(() => updateUser(user.id, { is_available: event.target.checked }))}
                slotProps={{ input: { 'aria-label': `${user.username} is available for new requests` } }} />} /> : '—'}</TableCell>
            <TableCell>{user.open_assignments || '—'}</TableCell>
            <TableCell align="right">{!self && <Stack direction="row" spacing={0.5} justifyContent="flex-end">
              <Button size="small" onClick={() => setConfirm({ kind: 'reset', user })}>Reset password</Button>
              <Button size="small" color={user.is_active ? 'error' : 'primary'} onClick={() => setConfirm({ kind: user.is_active ? 'deactivate' : 'reactivate', user })}>{user.is_active ? 'Deactivate' : 'Reactivate'}</Button>
            </Stack>}</TableCell>
          </TableRow>;
        })}</TableBody>
      </DataTable>}
    </Paper>
    <ConfirmDialog open={Boolean(confirm)} onCancel={() => setConfirm(null)} onConfirm={perform}
      title={confirm?.kind === 'reset' ? `Reset password for ${confirm?.user.username}?` : `${confirm?.kind === 'deactivate' ? 'Deactivate' : 'Reactivate'} ${confirm?.user.username}?`}>
      {confirm?.kind === 'reset' ? 'Their current sessions end and they must sign in with a new temporary password.' :
        confirm?.kind === 'deactivate' ? `They are signed out immediately and cannot sign in.${confirm?.user.open_assignments ? ` Reassign their ${confirm.user.open_assignments} open application(s) from the verification queue.` : ''}` :
          'They will be able to sign in again.'}
    </ConfirmDialog>
  </Stack>;
}

function Erasures({ currentUser }) {
  const resource = useApiResource((signal) => listErasures(signal), []);
  const [error, setError] = useState('');
  const [deciding, setDeciding] = useState(null);
  const [note, setNote] = useState('');
  const admin = currentUser.role === 'BANK_ADMIN';
  async function decide(approve) {
    setError('');
    try { await decideErasure(deciding.id, { approve, note: note || null, version: deciding.version }); setDeciding(null); setNote(''); resource.retry(); }
    catch (err) { setError(err.message); setDeciding(null); }
  }
  return <Stack spacing={2}>
    <Alert severity="info">Staff record a customer's erasure request from the customer page. A different administrator approves it. Erasure waits for open applications to close and for the KYC record retention period to end; audit history (which holds no personal data) is kept.</Alert>
    <ErrorAlert error={error || resource.error} />
    <Paper variant="outlined" sx={{ overflow: 'hidden' }}>
      {!resource.data ? <LoadingSkeleton rows={3} /> : resource.data.length === 0 ? <Typography sx={{ p: 3 }} color="text.secondary">No erasure requests.</Typography> :
        <DataTable size="small" minWidth={820} aria-label="Erasure requests">
          <TableHead><TableRow><TableCell>Customer</TableCell><TableCell>Reason</TableCell><TableCell>Status</TableCell><TableCell>Requested</TableCell><TableCell>Decision</TableCell><TableCell align="right">Action</TableCell></TableRow></TableHead>
          <TableBody>{resource.data.map((item) => <TableRow key={item.id}>
            <TableCell sx={{ fontFamily: 'ui-monospace, Consolas, monospace', fontSize: 12.5 }}>{item.customer_reference}</TableCell>
            <TableCell sx={{ maxWidth: 260 }}>{item.reason}</TableCell>
            <TableCell><Chip size="small" label={item.status.toLowerCase()} sx={{ textTransform: 'capitalize', fontWeight: 650 }} />
              {item.status === 'APPROVED' && item.eligible_after && <Typography variant="caption" display="block" color="text.secondary">Retained until {formatDate(item.eligible_after)}</Typography>}</TableCell>
            <TableCell>{item.requested_by}<Typography variant="caption" display="block" color="text.secondary">{formatDate(item.created_at)}</Typography></TableCell>
            <TableCell>{item.decided_by || '—'}{item.outcome && <Typography variant="caption" display="block" color="text.secondary">{item.outcome.document_files_erased} files erased</Typography>}</TableCell>
            <TableCell align="right">{admin && item.status === 'PENDING' && <Button size="small" onClick={() => setDeciding(item)}>Decide</Button>}</TableCell>
          </TableRow>)}</TableBody>
        </DataTable>}
    </Paper>
    <ConfirmDialog open={Boolean(deciding)} title="Decide erasure request" onCancel={() => setDeciding(null)} onConfirm={() => decide(true)} confirmLabel="Approve erasure">
      <Typography>Approving erases this customer's personal data and documents once retention allows. This cannot be undone.</Typography>
      <TextField fullWidth size="small" sx={{ mt: 2 }} label="Note (optional)" value={note} onChange={(event) => setNote(event.target.value)} />
      <Button color="error" sx={{ mt: 1 }} onClick={() => decide(false)}>Reject request instead</Button>
    </ConfirmDialog>
  </Stack>;
}

function Retention() {
  const [report, setReport] = useState(null);
  const [error, setError] = useState('');
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  async function run(execute) {
    setBusy(true); setError(''); setConfirm(false);
    try { setReport(await runRetention(execute)); } catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  const rows = report ? [['Document files to erase', report.document_files], ['Idle applications to expire', report.requests_expired],
    ['Audit events past retention', report.audit_events_purged], ['Approved erasures now eligible', report.erasures_completed]] : [];
  return <Stack spacing={2}>
    <Typography variant="body2" color="text.secondary">Preview what the bank's retention settings would change, then apply them. Schedule <code>python -m app.retention --execute</code> to run this automatically.</Typography>
    <ErrorAlert error={error} />
    <Stack direction="row" spacing={1}><Button variant="outlined" onClick={() => run(false)} disabled={busy}>Preview</Button>
      <Button variant="contained" color="error" onClick={() => setConfirm(true)} disabled={busy || !report || report.execute}>Apply retention</Button></Stack>
    {report && <Paper variant="outlined" sx={{ p: 2.5 }}>
      <Typography variant="subtitle2" sx={{ mb: 1 }}>{report.execute ? 'Applied' : 'Preview'}</Typography>
      <Stack spacing={0.75}>{rows.map(([label, value]) => <Stack key={label} direction="row" justifyContent="space-between"><Typography variant="body2">{label}</Typography><Typography variant="body2" sx={{ fontWeight: 650 }}>{value}</Typography></Stack>)}</Stack>
    </Paper>}
    <ConfirmDialog open={confirm} title="Apply retention now?" onCancel={() => setConfirm(false)} onConfirm={() => run(true)} confirmLabel="Apply" busy={busy}>
      Files are erased and expired applications are cancelled permanently. The run is recorded in the audit log.
    </ConfirmDialog>
  </Stack>;
}

export default function Settings() {
  const { user } = useOutletContext();
  const admin = user.role === 'BANK_ADMIN';
  const [tab, setTab] = useState('policy');
  if (!['BANK_ADMIN', 'AUDITOR'].includes(user.role)) return <Alert severity="warning">Only bank administrators and auditors can view settings.</Alert>;
  const tabs = [['policy', 'Verification and policy'], ...(admin ? [['users', 'Users and roles']] : []), ['erasure', 'Erasure requests'], ...(admin ? [['retention', 'Retention run']] : [])];
  return <>
    <PageHeading title="Settings" description={`Configuration for ${user.bank_name || 'your bank'}.`} />
    <Tabs value={tab} onChange={(_, value) => setTab(value)} variant="scrollable" aria-label="Settings sections" sx={{ mb: 2.5, borderBottom: `1px solid ${tokens.border}`, '& .MuiTab-root': { textTransform: 'none', fontWeight: 600 } }}>
      {tabs.map(([value, label]) => <Tab key={value} value={value} label={label} />)}
    </Tabs>
    {tab === 'policy' && <PolicySettings editable={admin} />}
    {tab === 'users' && <Users currentUser={user} />}
    {tab === 'erasure' && <Erasures currentUser={user} />}
    {tab === 'retention' && <Retention />}
  </>;
}
