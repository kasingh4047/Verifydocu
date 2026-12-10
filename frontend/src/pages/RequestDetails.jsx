import { useCallback, useEffect, useState } from 'react';
import { Alert, Box, Button, MenuItem, Stack, TextField, Typography } from '@mui/material';
import { Link, useOutletContext, useParams } from 'react-router-dom';
import { api } from '../api';
import ActivityTimeline from '../components/requests/ActivityTimeline';
import RequestDocumentsCard from '../components/documents/RequestDocumentsCard';
import VerificationSummaryCard from '../components/verification/VerificationSummaryCard';
import OnboardingLinkCard from '../components/requests/OnboardingLinkCard';
import WorkflowActions from '../components/requests/WorkflowActions';
import {
  ConfirmDialog, DetailGrid, DetailItem, documentLabels, ErrorAlert, formatDate, formatShortDate, isStaff, Loading,
  PageHeading, PriorityChip, SectionCard, SlaChip, StatusChip,
} from '../components/Shared';
import { EditRequestForm } from './Requests';
import usePolling from '../hooks/usePolling';

const reasonTitles = { CORRECTION_REQUIRED: 'Correction requested', REJECTED: 'Rejection reason', CANCELLED: 'Cancellation reason' };

function AssignmentCard({ record, staff, reviewers, executives, onAssign }) {
  const [reviewer, setReviewer] = useState(record.assigned_reviewer_id || '');
  const [executive, setExecutive] = useState(record.assigned_executive_id || '');
  const [confirm, setConfirm] = useState(null);
  const [busy, setBusy] = useState(false);
  // Reset the pickers only when the saved assignment changes, not on every reload of the request
  // (the page refreshes every few seconds while checks run, which would discard the user's choice).
  useEffect(() => { setReviewer(record.assigned_reviewer_id || ''); }, [record.assigned_reviewer_id]);
  useEffect(() => { setExecutive(record.assigned_executive_id || ''); }, [record.assigned_executive_id]);
  const open = !['APPROVED', 'REJECTED', 'CANCELLED'].includes(record.status);

  async function perform() {
    setBusy(true);
    try {
      await onAssign(confirm === 'reviewer' ? 'assign' : 'assign-executive',
        confirm === 'reviewer' ? { reviewer_id: reviewer || null } : { executive_id: executive || null });
      setConfirm(null);
    } finally { setBusy(false); }
  }

  return <SectionCard title="Assignment" titleId="assignment-title" description="Who is responsible for this request.">
    <Stack spacing={2.25}>
      <DetailGrid columns={1}>
        <DetailItem label="Assigned reviewer">{record.reviewer_name || 'Unassigned'}</DetailItem>
        <DetailItem label="KYC executive">{record.executive_name || 'Unassigned'}</DetailItem>
      </DetailGrid>
      {staff && open && <>
        <Stack direction="row" spacing={1} alignItems="flex-start">
          <TextField select label="Assign reviewer" value={reviewer} onChange={(event) => setReviewer(event.target.value)} size="small" sx={{ flex: 1, minWidth: 0 }}>
            <MenuItem value="">Unassigned</MenuItem>{reviewers.map((item) => <MenuItem key={item.id} value={item.id}>{item.username}{item.is_available === false ? ' (away)' : ''}</MenuItem>)}
          </TextField>
          <Button variant="outlined" onClick={() => setConfirm('reviewer')} disabled={reviewer === (record.assigned_reviewer_id || '')}>Save assignment</Button>
        </Stack>
        <Stack direction="row" spacing={1} alignItems="flex-start">
          <TextField select label="Assign executive" value={executive} onChange={(event) => setExecutive(event.target.value)} size="small" sx={{ flex: 1, minWidth: 0 }}>
            <MenuItem value="">Unassigned</MenuItem>{executives.map((item) => <MenuItem key={item.id} value={item.id}>{item.username}</MenuItem>)}
          </TextField>
          <Button variant="outlined" onClick={() => setConfirm('executive')} disabled={executive === (record.assigned_executive_id || '')}>Save executive</Button>
        </Stack>
      </>}
    </Stack>
    <ConfirmDialog open={Boolean(confirm)} busy={busy} onCancel={() => setConfirm(null)} onConfirm={perform}
      title={confirm === 'reviewer' ? 'Change reviewer assignment?' : 'Change executive assignment?'}>
      {confirm === 'reviewer' ? 'Reviewers only see requests assigned to them.' : 'The executive is responsible for following up with the customer.'}
    </ConfirmDialog>
  </SectionCard>;
}

export function RequestDetails() {
  const { user } = useOutletContext();
  const { id } = useParams();
  const staff = isStaff(user);
  const path = `/kyc-requests/${encodeURIComponent(id)}`;
  const [record, setRecord] = useState(null);
  const [history, setHistory] = useState([]);
  const [applicant, setApplicant] = useState(null);
  const [members, setMembers] = useState({ reviewers: [], executives: [] });
  const [error, setError] = useState('');
  const [loadError, setLoadError] = useState('');
  const [editing, setEditing] = useState(false);

  const load = useCallback(async () => {
    const [item, events, submission] = await Promise.all([api(path), api(`${path}/history`), api(`${path}/applicant`)]);
    setRecord(item); setHistory(events); setApplicant(submission);
  }, [path]);

  useEffect(() => {
    let active = true;
    setRecord(null); setLoadError('');
    load().catch((err) => { if (active) setLoadError(err.message); });
    if (staff) {
      Promise.all([api('/kyc-requests/reviewers'), api('/kyc-requests/executives')])
        .then(([reviewers, executives]) => { if (active) setMembers({ reviewers, executives }); }).catch(() => {});
    }
    return () => { active = false; };
  }, [load, staff]);

  // While automated checks run, refresh so the page moves on to "Pending review" without a reload.
  const processing = ['DOCUMENTS_SUBMITTED', 'VERIFICATION_IN_PROGRESS'].includes(record?.status);
  const refresh = useCallback(() => { load().catch(() => {}); }, [load]);
  usePolling(processing, refresh, 4000);

  async function run(promise) {
    setError('');
    try { await promise(); await load(); }
    catch (err) { setError(err.message); }
  }

  if (!record) return loadError ? <ErrorAlert error={loadError} /> : <Loading />;
  const names = Object.fromEntries([...members.reviewers, ...members.executives].map((item) => [item.id, item.username]));
  if (record.assigned_reviewer_id && record.reviewer_name) names[record.assigned_reviewer_id] = record.reviewer_name;
  if (record.assigned_executive_id && record.executive_name) names[record.assigned_executive_id] = record.executive_name;

  return <>
    <PageHeading eyebrow={record.reference} title="KYC request" description={`${record.customer_name} · created ${formatDate(record.created_at)} by ${record.created_by_name || 'a team member'}`}
      action={<Stack direction="row" spacing={1} alignItems="center"><PriorityChip priority={record.priority} /><StatusChip status={record.status} /></Stack>} />
    <ErrorAlert error={error} />
    {record.status_reason && reasonTitles[record.status] && <Alert severity={record.status === 'CORRECTION_REQUIRED' ? 'warning' : 'info'} sx={{ mb: 2.5 }}>
      <strong>{reasonTitles[record.status]}:</strong> {record.status_reason}
    </Alert>}
    {record.allowed_transitions.length > 0 && <Box sx={{ mb: 2.5 }}>
      <WorkflowActions record={record} onTransition={(status, reason) => run(() => api(`${path}/status`, { method: 'POST', body: JSON.stringify({ status, reason, version: record.version }) }))} />
    </Box>}

    <Box sx={{ display: 'grid', gap: 2.5, gridTemplateColumns: { xs: 'minmax(0, 1fr)', lg: 'minmax(0, 2fr) minmax(0, 1fr)' }, alignItems: 'start' }}>
      <Stack spacing={2.5} sx={{ minWidth: 0 }}>
        {editing ? <EditRequestForm record={record} onCancel={() => setEditing(false)} onSave={async (payload) => {
          await api(path, { method: 'PUT', body: JSON.stringify(payload) }); await load(); setEditing(false);
        }} /> : <SectionCard title="Request information" titleId="request-info-title"
          action={staff && ['DRAFT', 'INITIATED'].includes(record.status) && <Button size="small" variant="outlined" onClick={() => setEditing(true)}>Edit request</Button>}>
          <DetailGrid>
            <DetailItem label="KYC reference">{record.reference}</DetailItem>
            <DetailItem label="Customer">{record.customer_name} <Typography component="span" variant="caption" color="text.secondary">({record.customer_reference})</Typography></DetailItem>
            <DetailItem label="Required documents">{record.required_documents.map((key) => documentLabels[key] || key).join(', ')}</DetailItem>
            <DetailItem label="Due date">{record.due_date ? formatShortDate(record.due_date) : 'No due date'}</DetailItem>
            {record.sla_status && <DetailItem label="Review deadline">{formatDate(record.sla_due_at)} <SlaChip status={record.sla_status} dueAt={record.sla_due_at} /></DetailItem>}
            <DetailItem label="Last updated">{formatDate(record.updated_at)}</DetailItem>
            <DetailItem label="Internal remarks">{record.remarks || 'None'}</DetailItem>
          </DetailGrid>
        </SectionCard>}
        <VerificationSummaryCard record={record} onChanged={load} />
        <RequestDocumentsCard record={record} staff={staff} maxMb={user.max_upload_mb || 10} onChanged={load} />
        <SectionCard title="Customer-submitted details" titleId="applicant-title" description="What the customer declared in the onboarding portal.">
          {applicant ? <DetailGrid>
            <DetailItem label="Full name">{applicant.full_name}</DetailItem>
            <DetailItem label="Date of birth">{formatShortDate(applicant.date_of_birth)}</DetailItem>
            <DetailItem label="Email">{applicant.email || 'Not provided'}</DetailItem>
            <DetailItem label="Address">{applicant.address}</DetailItem>
            <DetailItem label="Consent">{applicant.consented_at ? `Recorded ${formatDate(applicant.consented_at)}` : 'Not yet given'}</DetailItem>
            <DetailItem label="Submitted">{applicant.submitted_at ? formatDate(applicant.submitted_at) : 'Not submitted'}</DetailItem>
          </DetailGrid> : <Typography variant="body2" color="text.secondary">The customer has not entered any details yet.</Typography>}
        </SectionCard>
        <ActivityTimeline events={history} names={names} />
      </Stack>
      <Stack spacing={2.5} sx={{ minWidth: 0 }}>
        <AssignmentCard record={record} staff={staff} reviewers={members.reviewers} executives={members.executives}
          onAssign={(suffix, payload) => run(() => api(`${path}/${suffix}`, { method: 'POST', body: JSON.stringify({ ...payload, version: record.version }) }))} />
        {staff && <OnboardingLinkCard record={record} onChanged={load} />}
        {staff && <SectionCard title="Customer record" titleId="customer-card-title">
          <Typography variant="body2" sx={{ fontWeight: 600 }}>{record.customer_name}</Typography>
          <Typography variant="caption" color="text.secondary" component="p" sx={{ mb: 1.5 }}>{record.customer_reference}</Typography>
          <Button component={Link} size="small" variant="outlined" to={`/bank/customers/${record.customer_id}`}>View customer</Button>
        </SectionCard>}
      </Stack>
    </Box>
  </>;
}
