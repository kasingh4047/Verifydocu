import { useState } from 'react';
import { Alert, Box, Button, Chip, InputAdornment, Stack, TextField, Typography } from '@mui/material';
import { api } from '../../api';
import useApiResource from '../../hooks/useApiResource';
import { ConfirmDialog, ErrorAlert, formatDate, SectionCard } from '../Shared';
import { tokens } from '../../theme';

const issuable = ['INITIATED', 'AWAITING_DOCUMENTS', 'CORRECTION_REQUIRED'];
const stateStyles = {
  ACTIVE: ['Active', tokens.successSoft, tokens.success], EXPIRED: ['Expired', tokens.neutralSoft, tokens.neutral],
  REVOKED: ['Revoked', tokens.dangerSoft, tokens.danger], NONE: ['Not issued', tokens.neutralSoft, tokens.neutral],
};

export default function OnboardingLinkCard({ record, onChanged }) {
  const path = `/kyc-requests/${encodeURIComponent(record.id)}/onboarding-link`;
  const status = useApiResource((signal) => api(path, { signal }), [path, record.version]);
  const [issued, setIssued] = useState(null);
  const [confirm, setConfirm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState(false);
  const state = status.data?.state || 'NONE';
  const [label, background, color] = stateStyles[state];
  const canIssue = issuable.includes(record.status);

  async function perform() {
    setBusy(true); setError('');
    try {
      if (confirm === 'issue') {
        const result = await api(path, { method: 'POST', body: JSON.stringify({ version: record.version }) });
        setIssued({ url: `${window.location.origin}/onboard#token=${result.token}`, expires_at: result.expires_at });
        setCopied(false);
      } else {
        await api(`${path}/revoke`, { method: 'POST' });
        setIssued(null);
      }
      setConfirm(null);
      status.retry();
      await onChanged();
    } catch (err) { setError(err.message); setConfirm(null); }
    finally { setBusy(false); }
  }

  async function copy() {
    try { await navigator.clipboard.writeText(issued.url); setCopied(true); }
    catch { setError('Copy failed. Select the link and copy it manually.'); }
  }

  return <SectionCard title="Customer onboarding link" titleId="link-title" description="Time-limited secure link for the customer portal."
    action={status.data && <Chip size="small" label={label} sx={{ bgcolor: background, color, fontWeight: 650, height: 22, fontSize: 11 }} />}>
    <ErrorAlert error={error || status.error} onRetry={status.error ? status.retry : undefined} />
    {status.data?.expires_at && state !== 'NONE' && <Stack spacing={0.5} sx={{ mb: 2 }}>
      <Typography variant="caption" color="text.secondary">Issued {formatDate(status.data.created_at)}</Typography>
      <Typography variant="caption" color="text.secondary">{state === 'REVOKED' ? `Revoked ${formatDate(status.data.revoked_at)}` : `${state === 'EXPIRED' ? 'Expired' : 'Expires'} ${formatDate(status.data.expires_at)}`}</Typography>
      <Typography variant="caption" color="text.secondary">{status.data.last_used_at ? `Last opened ${formatDate(status.data.last_used_at)}` : 'Not opened yet'}</Typography>
    </Stack>}
    {issued && <Alert severity="success" icon={false} sx={{ mb: 2, display: 'block' }}>
      <Typography variant="body2" sx={{ fontWeight: 650, mb: 1 }}>Copy this link now. It will not be shown again.</Typography>
      <TextField value={issued.url} size="small" fullWidth label="Onboarding link" slotProps={{ htmlInput: { readOnly: true, 'aria-label': 'Onboarding link' },
        input: { endAdornment: <InputAdornment position="end"><Button size="small" onClick={copy}>{copied ? 'Copied' : 'Copy'}</Button></InputAdornment> } }} />
      <Typography variant="caption" color="text.secondary" component="p" sx={{ mt: 1 }}>Share it only through an approved secure channel. DocuVerify does not send messages to customers.</Typography>
    </Alert>}
    {!canIssue && state !== 'ACTIVE' && <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>Links can be issued while a request is initiated, awaiting documents or needs correction.</Typography>}
    <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
      {canIssue && <Button variant={state === 'ACTIVE' ? 'outlined' : 'contained'} onClick={() => setConfirm('issue')}>{state === 'NONE' ? 'Generate onboarding link' : 'Generate new link'}</Button>}
      {state === 'ACTIVE' && <Button color="error" onClick={() => setConfirm('revoke')}>Revoke link</Button>}
    </Stack>
    <ConfirmDialog open={Boolean(confirm)} busy={busy} onCancel={() => setConfirm(null)} onConfirm={perform}
      title={confirm === 'revoke' ? 'Revoke onboarding link?' : 'Generate onboarding link?'} confirmLabel={confirm === 'revoke' ? 'Revoke link' : 'Generate link'}>
      {confirm === 'revoke' ? 'The customer will immediately lose access to the portal until a new link is issued.' :
        <Box component="span">{state === 'ACTIVE' ? 'The current link stops working immediately. ' : ''}
          {record.status === 'INITIATED' ? 'The request moves to Awaiting documents. ' : ''}The link is shown once and expires automatically.</Box>}
    </ConfirmDialog>
  </SectionCard>;
}
