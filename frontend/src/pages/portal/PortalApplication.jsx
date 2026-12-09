import { useEffect, useState } from 'react';
import {
  Alert, Box, Button, Checkbox, Chip, Divider, FormControlLabel, Paper, Stack, Step, StepLabel, Stepper, TextField, Typography,
} from '@mui/material';
import { useNavigate } from 'react-router-dom';
import Icon from '../../components/Icon';
import { DetailGrid, DetailItem, DocumentStatusChip, documentLabels, ErrorAlert, formatDate, formatShortDate, IconBadge, LoadingSkeleton } from '../../components/Shared';
import useApiResource from '../../hooks/useApiResource';
import { deleteDocumentVersion, endSession, getApplication, portalDocumentUploadPath, portalPreviewUrl, saveDetails, submitApplication } from '../../services/portal';
import BatchUpload from '../../components/documents/BatchUpload';
import DocumentUploadCard, { qualityOf } from '../../components/documents/DocumentUploadCard';
import { tokens } from '../../theme';
import { isValidEmail, today } from '../../validation';
import PortalLayout from './PortalLayout';

// Customer-facing wording for each status; internal stages are summarised.
const customerStatus = {
  AWAITING_DOCUMENTS: ['Action needed', tokens.warningSoft, tokens.warning],
  CORRECTION_REQUIRED: ['Correction needed', tokens.warningSoft, tokens.warning],
  DOCUMENTS_SUBMITTED: ['Submitted', tokens.infoSoft, tokens.info],
  VERIFICATION_IN_PROGRESS: ['Being verified', tokens.infoSoft, tokens.info],
  PENDING_REVIEW: ['Under review', tokens.violetSoft, tokens.violet],
  APPROVED: ['Approved', tokens.successSoft, tokens.success],
  REJECTED: ['Not approved', tokens.dangerSoft, tokens.danger],
  CANCELLED: ['Closed', tokens.neutralSoft, tokens.neutral],
};
const progressStages = [
  ['Submitted', ['DOCUMENTS_SUBMITTED', 'VERIFICATION_IN_PROGRESS', 'PENDING_REVIEW', 'APPROVED', 'REJECTED']],
  ['Verification', ['VERIFICATION_IN_PROGRESS', 'PENDING_REVIEW', 'APPROVED', 'REJECTED']],
  ['Bank review', ['PENDING_REVIEW', 'APPROVED', 'REJECTED']],
  ['Decision', ['APPROVED', 'REJECTED']],
];
const steps = ['Before you start', 'Your details', 'Documents', 'Review and submit'];

export function InvalidLink() {
  return <Paper variant="outlined" sx={{ p: { xs: 3, md: 4 }, textAlign: 'center' }}>
    <Stack alignItems="center" spacing={1.5}>
      <IconBadge icon="shield" tone="red" size={48} />
      <Typography variant="h5" component="h1">This link is invalid or has expired</Typography>
      <Typography color="text.secondary" sx={{ maxWidth: 440 }}>For your security, onboarding links expire and can be withdrawn by your bank. Please contact your bank for a new link.</Typography>
    </Stack>
  </Paper>;
}

function StatusBadge({ status }) {
  const [label, background, color] = customerStatus[status] || customerStatus.AWAITING_DOCUMENTS;
  return <Chip label={label} size="small" sx={{ bgcolor: background, color, fontWeight: 650 }} />;
}

function DetailsForm({ application, onSaved }) {
  const existing = application.details;
  const [form, setForm] = useState({
    full_name: existing?.full_name || '', date_of_birth: existing?.date_of_birth || '', email: existing?.email || '', address: existing?.address || '',
  });
  const [errors, setErrors] = useState({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const change = (key) => (event) => { setForm({ ...form, [key]: event.target.value }); setErrors({ ...errors, [key]: '' }); };

  async function submit(event) {
    event.preventDefault(); setError('');
    const found = {};
    if (!form.full_name.trim()) found.full_name = 'Enter your full name.';
    if (!form.date_of_birth) found.date_of_birth = 'Enter your date of birth.';
    else if (form.date_of_birth > today()) found.date_of_birth = 'Date of birth cannot be in the future.';
    if (!isValidEmail(form.email)) found.email = 'Enter a valid email address.';
    if (!form.address.trim()) found.address = 'Enter your address.';
    setErrors(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    try {
      onSaved(await saveDetails({ ...form, full_name: form.full_name.trim(), email: form.email.trim() || null, version: existing?.version ?? null }));
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  return <Stack component="form" noValidate spacing={2.25} onSubmit={submit}>
    <Typography color="text.secondary" variant="body2">Enter your details exactly as they appear on your identity documents.</Typography>
    <ErrorAlert error={error} />
    <TextField label="Full name" required value={form.full_name} onChange={change('full_name')} inputProps={{ maxLength: 150 }} error={Boolean(errors.full_name)} helperText={errors.full_name || 'As printed on your identity document.'} autoComplete="name" />
    <TextField label="Date of birth" type="date" required value={form.date_of_birth} onChange={change('date_of_birth')} slotProps={{ inputLabel: { shrink: true }, htmlInput: { max: today() } }} error={Boolean(errors.date_of_birth)} helperText={errors.date_of_birth} autoComplete="bday" />
    <TextField label="Email (optional)" type="email" value={form.email} onChange={change('email')} inputProps={{ maxLength: 254 }} error={Boolean(errors.email)} helperText={errors.email} autoComplete="email" />
    <TextField label="Residential address" required multiline minRows={3} value={form.address} onChange={change('address')} inputProps={{ maxLength: 500 }} error={Boolean(errors.address)} helperText={errors.address || 'Current address, as on your address proof.'} autoComplete="street-address" />
    <Stack direction="row" justifyContent="flex-end"><Button type="submit" variant="contained" disabled={busy}>{busy ? 'Saving…' : 'Save and continue'}</Button></Stack>
  </Stack>;
}

function Tracker({ application }) {
  const closed = ['REJECTED', 'CANCELLED'].includes(application.status);
  const done = (statuses) => statuses.includes(application.status);
  return <Stack spacing={2.5}>
    {application.status === 'APPROVED' && <Alert severity="success">Your KYC has been approved by {application.bank_name}. No further action is needed.</Alert>}
    {application.status === 'REJECTED' && <Alert severity="error">Your bank could not approve this application. Please contact {application.bank_name} for more information.</Alert>}
    {application.status === 'CANCELLED' && <Alert severity="info">This application has been closed by your bank.</Alert>}
    {['DOCUMENTS_SUBMITTED', 'VERIFICATION_IN_PROGRESS', 'PENDING_REVIEW'].includes(application.status) &&
      <Alert severity="success" icon={<Icon name="check" />}>Thank you. Your application has been submitted and is with {application.bank_name}. You can return to this link to check its status.</Alert>}
    {!closed || application.status === 'REJECTED' ? <Box component="ol" aria-label="Application progress" sx={{ listStyle: 'none', p: 0, m: 0, display: 'grid', gap: 1.25, gridTemplateColumns: { xs: '1fr', sm: 'repeat(4, 1fr)' } }}>
      {progressStages.map(([label, statuses]) => <Box component="li" key={label} sx={{ p: 1.5, borderRadius: 2, border: `1px solid ${done(statuses) ? tokens.teal : tokens.border}`, bgcolor: done(statuses) ? tokens.tealSoft : 'background.paper' }}>
        <Stack direction="row" spacing={1} alignItems="center">
          <Icon name={done(statuses) ? 'check' : 'clock'} sx={{ fontSize: 17, color: done(statuses) ? tokens.tealStrong : tokens.textSubtle }} />
          <Typography variant="body2" sx={{ fontWeight: 600 }}>{label}</Typography>
        </Stack>
        <Typography variant="caption" color="text.secondary">{done(statuses) ? 'Complete' : 'Pending'}</Typography>
      </Box>)}
    </Box> : null}
    {application.documents.length > 0 && <Stack spacing={1}>
      <Typography variant="subtitle2">Your documents</Typography>
      {application.documents.map((item) => <Stack key={item.id} direction="row" justifyContent="space-between" alignItems="center" sx={{ py: 0.75, borderBottom: `1px solid ${tokens.border}` }}>
        <Typography variant="body2">{documentLabels[item.category] || item.category}</Typography><DocumentStatusChip status={item.status} />
      </Stack>)}
    </Stack>}
    {application.details?.submitted_at && <Typography variant="body2" color="text.secondary">Submitted {formatDate(application.details.submitted_at)} (UTC).</Typography>}
  </Stack>;
}

const names = (keys) => keys.map((key) => documentLabels[key] || key).join(', ');

// Summary of documents the server did not accept: wrong type and quality problems are worded differently.
function failedSummary(application) {
  const failed = application.quality_failed_documents || [];
  const byCategory = Object.fromEntries(application.documents.map((item) => [item.category, item]));
  const wrong = failed.filter((key) => qualityOf(byCategory[key]).wrongType);
  const unclear = failed.filter((key) => !wrong.includes(key));
  const parts = [];
  if (wrong.length) parts.push(`The file uploaded for ${names(wrong)} is not the right document. Upload the correct ${wrong.length === 1 ? 'document' : 'documents'} before you can continue.`);
  if (unclear.length) parts.push(`${unclear.length === 1 ? 'One document needs' : `${unclear.length} documents need`} a clearer copy before you can continue: ${names(unclear)}.`);
  return `${parts.join(' ')} The reason is shown under the document.`;
}

function DocumentsStep({ application, onChange, onBack, onNext }) {
  const [error, setError] = useState('');
  const byCategory = Object.fromEntries(application.documents.map((item) => [item.category, item]));
  const refresh = async () => onChange(await getApplication());
  // Batch upload suggests still-missing documents first, then replaceable ones.
  const uploadable = application.required_documents.filter((key) => byCategory[key]?.can_replace !== false)
    .sort((a, b) => Number(!application.missing_documents.includes(a)) - Number(!application.missing_documents.includes(b)));
  async function remove(document) {
    setError('');
    try { onChange(await deleteDocumentVersion(document.id, document.current_version.id)); } catch (err) { setError(err.message); }
  }
  return <Stack spacing={2}>
    <Typography variant="h6" component="h2">Documents</Typography>
    <Typography variant="body2" color="text.secondary">Upload a clear, complete copy of each document: PDF, JPG or PNG, up to {application.max_upload_mb} MB each. Make sure every corner is visible and the text is readable.</Typography>
    <ErrorAlert error={error} />
    {application.quality_failed_documents?.length > 0 && <Alert severity="error">{failedSummary(application)}</Alert>}
    <Stack spacing={1.25}>{application.required_documents.map((key) => <DocumentUploadCard key={key} category={key} document={byCategory[key]}
      uploadPath={portalDocumentUploadPath(key)} previewUrl={byCategory[key]?.current_version ? portalPreviewUrl(byCategory[key]) : null}
      canUpload={byCategory[key]?.can_replace !== false} maxMb={application.max_upload_mb} onUploaded={(result) => onChange(result)}
      onDelete={byCategory[key]?.current_version ? () => remove(byCategory[key]) : undefined} />)}</Stack>
    {uploadable.length > 1 && <BatchUpload categories={uploadable} pathFor={portalDocumentUploadPath} maxMb={application.max_upload_mb} onUploaded={refresh} />}
    <Stack direction="row" justifyContent="space-between" alignItems="center">
      <Button onClick={onBack}>Back</Button>
      <Stack direction="row" spacing={1.5} alignItems="center">
        {application.missing_documents.length > 0 && <Typography variant="caption" color="text.secondary">{application.missing_documents.length} still needed</Typography>}
        <Button variant="contained" onClick={onNext} disabled={application.missing_documents.length > 0}>Continue</Button>
      </Stack>
    </Stack>
  </Stack>;
}

export default function PortalApplication() {
  const navigate = useNavigate();
  const resource = useApiResource(getApplication);
  const [application, setApplication] = useState(null);
  const [step, setStep] = useState(0);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => { if (resource.data) setApplication(resource.data); }, [resource.data]);
  useEffect(() => { if (resource.data?.status === 'CORRECTION_REQUIRED') setStep(1); }, [resource.data?.status]);

  async function exit() { await endSession().catch(() => {}); navigate('/onboard/closed', { replace: true }); }
  async function submit() {
    setBusy(true); setError('');
    try { setApplication(await submitApplication(application.details.version)); }
    catch (err) {
      setError(err.message);
      // The server may have found a problem this page did not know about yet (for example an
      // earlier upload that failed the quality check at submission): reload and show it.
      const latest = await getApplication().catch(() => null);
      if (latest) {
        setApplication(latest);
        if (latest.quality_failed_documents?.length) { setError(''); setStep(2); }
      }
    } finally { setBusy(false); }
  }

  if (resource.error) return <PortalLayout>{resource.error && (resource.error.includes('Session') || resource.error.includes('expired')) ? <InvalidLink /> : <ErrorAlert error={resource.error} onRetry={resource.retry} />}</PortalLayout>;
  if (!application) return <PortalLayout><Paper variant="outlined" sx={{ p: 3 }}><LoadingSkeleton rows={4} /></Paper></PortalLayout>;

  return <PortalLayout bankName={application.bank_name} onExit={exit}>
    <Stack spacing={2.5}>
      <Box>
        <Typography variant="overline" sx={{ color: 'primary.main' }}>KYC application · {application.reference}</Typography>
        <Stack direction="row" spacing={1.5} alignItems="center" flexWrap="wrap" useFlexGap>
          <Typography variant="h4" component="h1">Hello, {application.greeting_name}</Typography>
          <StatusBadge status={application.status} />
        </Stack>
        <Typography color="text.secondary" variant="body2" sx={{ mt: 0.5 }}>
          {application.bank_name} has asked you to complete identity verification. Registered mobile: {application.masked_mobile}.
        </Typography>
      </Box>

      {application.correction_reason && <Alert severity="warning"><strong>Your bank asked for a correction:</strong> {application.correction_reason}</Alert>}

      {application.can_edit ? <Paper variant="outlined" sx={{ p: { xs: 2.5, md: 3.5 } }}>
        <Stepper activeStep={step} alternativeLabel sx={{ mb: 3.5, '& .MuiStepLabel-label': { fontSize: 12.5 } }}>
          {steps.map((label) => <Step key={label}><StepLabel>{label}</StepLabel></Step>)}
        </Stepper>
        {step === 0 && <Stack spacing={2.25}>
          <Typography variant="h6" component="h2">Before you start</Typography>
          <Stack component="ul" spacing={1} sx={{ pl: 2.5, m: 0, color: 'text.secondary', '& li': { fontSize: 14 } }}>
            <li>It takes about 5 minutes. Use details exactly as on your identity documents.</li>
            <li>Your bank needs: {application.required_documents.map((key) => documentLabels[key] || key).join(', ')}.</li>
            <li>This link expires on {formatDate(application.link_expires_at)} (UTC){application.due_date ? ` and your bank asked you to finish by ${formatShortDate(application.due_date)}` : ''}.</li>
            <li>Your information is used only for KYC verification by {application.bank_name}.</li>
          </Stack>
          <Stack direction="row" justifyContent="flex-end"><Button variant="contained" onClick={() => setStep(1)} endIcon={<Icon name="arrow" />}>Start</Button></Stack>
        </Stack>}
        {step === 1 && <Stack spacing={2}>
          <Typography variant="h6" component="h2">Your details</Typography>
          <DetailsForm application={application} onSaved={(updated) => { setApplication(updated); setStep(2); }} />
        </Stack>}
        {step === 2 && <DocumentsStep application={application} onChange={setApplication} onBack={() => setStep(1)} onNext={() => setStep(3)} />}
        {step === 3 && application.details && <Stack spacing={2.25}>
          <Typography variant="h6" component="h2">Review and submit</Typography>
          <Box sx={{ p: 2, borderRadius: 2, bgcolor: tokens.surfaceMuted }}><DetailGrid>
            <DetailItem label="Full name">{application.details.full_name}</DetailItem>
            <DetailItem label="Date of birth">{formatShortDate(application.details.date_of_birth)}</DetailItem>
            <DetailItem label="Email">{application.details.email || 'Not provided'}</DetailItem>
            <DetailItem label="Address">{application.details.address}</DetailItem>
          </DetailGrid></Box>
          <Divider />
          <FormControlLabel control={<Checkbox checked={consent} onChange={(event) => setConsent(event.target.checked)} />}
            label={<Typography variant="body2">I confirm these details are accurate, and I consent to {application.bank_name} processing them to verify my identity for KYC purposes.</Typography>} />
          <Typography variant="caption" color="text.secondary">Consent version {application.consent_version}. You cannot change your details after submitting unless your bank requests a correction.</Typography>
          {application.missing_documents.length > 0 && <Alert severity="warning" action={<Button color="inherit" size="small" onClick={() => setStep(2)}>Go to documents</Button>}>
            {(() => {
              const failed = application.quality_failed_documents || [];
              const absent = application.missing_documents.filter((key) => !failed.includes(key));
              return [absent.length ? `Upload ${names(absent)}.` : '', failed.length ? `Replace ${names(failed)}: it did not pass the document checks.` : ''].filter(Boolean).join(' ') + ' You can submit once every document is ready.';
            })()}
          </Alert>}
          <ErrorAlert error={error} />
          <Stack direction="row" justifyContent="space-between"><Button onClick={() => setStep(1)}>Edit details</Button>
            <Button variant="contained" disabled={!consent || busy || application.missing_documents.length > 0} onClick={submit}>{busy ? 'Submitting…' : 'Submit application'}</Button></Stack>
        </Stack>}
      </Paper> : <Paper variant="outlined" sx={{ p: { xs: 2.5, md: 3.5 } }}><Typography variant="h6" component="h2" sx={{ mb: 2 }}>Application status</Typography><Tracker application={application} /></Paper>}
    </Stack>
  </PortalLayout>;
}

export function PortalClosed() {
  return <PortalLayout><Paper variant="outlined" sx={{ p: 4, textAlign: 'center' }}>
    <Typography variant="h5" component="h1">You have exited securely</Typography>
    <Typography color="text.secondary" sx={{ mt: 1 }}>Open your onboarding link again to continue.</Typography>
  </Paper></PortalLayout>;
}
