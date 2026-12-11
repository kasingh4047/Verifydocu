import { useState } from 'react';
import { Alert, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, TextField, Typography } from '@mui/material';
import { Link } from 'react-router-dom';
import { api } from '../../api';
import { ConfirmDialog, formatDate } from '../Shared';
import { tokens } from '../../theme';

export const riskLabels = { HIGH: 'High', MEDIUM: 'Medium', LOW: 'Low' };

const styles = {
  CURRENT: ['Up to date', tokens.successSoft, tokens.success], DUE_SOON: ['Due soon', tokens.warningSoft, tokens.warning], OVERDUE: ['Overdue', tokens.dangerSoft, tokens.danger],
};

// Whole days between today and the due date, both as UTC calendar days like the server's.
function daysUntil(date) {
  const now = new Date();
  return Math.round((new Date(`${date}T00:00:00Z`).getTime() - Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate())) / 86_400_000);
}

const count = (days) => `${days} ${days === 1 ? 'day' : 'days'}`;

export function RekycStatusChip({ customer }) {
  const style = styles[customer.rekyc_status];
  if (!style) return null;
  const days = daysUntil(customer.next_kyc_due);
  const detail = customer.rekyc_status === 'CURRENT' ? '' : days < 0 ? ` · ${count(-days)} late` : days === 0 ? ' · today' : ` · ${count(days)} left`;
  return <Chip size="small" label={`${style[0]}${detail}`} sx={{ height: 22, borderRadius: '6px', bgcolor: style[1], color: style[2], fontSize: '0.6875rem', fontWeight: 650 }} />;
}

// One action for staff: create the request, then generate the customer's link. The link is shown once.
export function StartRekyc({ customer, onStarted, size }) {
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState(false);

  async function start() {
    setBusy(true); setError('');
    let record = null;
    try {
      record = await api(`/customers/${encodeURIComponent(customer.id)}/re-kyc`, { method: 'POST' });
      const link = await api(`/kyc-requests/${encodeURIComponent(record.id)}/onboarding-link`, { method: 'POST', body: JSON.stringify({ version: record.version }) });
      setResult({ record: link.request, url: `${window.location.origin}/onboard#token=${link.token}`, expires_at: link.expires_at });
    } catch (err) {
      // The request may exist without a link: say so, and let staff generate the link on its page.
      if (record) setResult({ record, linkError: err.message }); else setError(err.message);
    } finally { setBusy(false); setConfirm(false); }
  }
  async function copy() {
    try { await navigator.clipboard.writeText(result.url); setCopied(true); } catch { setCopied(false); }
  }
  function close() { setResult(null); setCopied(false); onStarted(); }

  return <>
    <Button variant="contained" size={size} aria-label={`Start re-KYC for ${customer.full_name}`} onClick={() => setConfirm(true)}>Start re-KYC</Button>
    <ConfirmDialog open={confirm} busy={busy} onCancel={() => setConfirm(false)} onConfirm={start} title={`Start re-KYC for ${customer.full_name}?`} confirmLabel="Start re-KYC">
      This creates a new KYC request for the same documents as the last approved one, and a secure link for the customer.
    </ConfirmDialog>
    <Dialog open={Boolean(error)} onClose={() => { setError(''); onStarted(); }} aria-labelledby="rekyc-error-title">
      <DialogTitle id="rekyc-error-title">Re-KYC was not started</DialogTitle>
      <DialogContent><Alert severity="error">{error}</Alert></DialogContent>
      <DialogActions><Button onClick={() => { setError(''); onStarted(); }}>Close</Button></DialogActions>
    </Dialog>
    <Dialog open={Boolean(result)} maxWidth="sm" fullWidth aria-labelledby="rekyc-started-title">
      <DialogTitle id="rekyc-started-title">Re-KYC started</DialogTitle>
      <DialogContent>
        {result?.url ? <>
          <Typography variant="body2" sx={{ mb: 2 }}>Request {result.record.reference} is created. Copy the customer link now. It will not be shown again.</Typography>
          <TextField value={result.url} size="small" fullWidth label="Customer link" slotProps={{ htmlInput: { readOnly: true } }} />
          <Typography variant="caption" color="text.secondary" component="p" sx={{ mt: 1 }}>Expires {formatDate(result.expires_at)}. Share it only through an approved secure channel. DocuVerify does not send messages to customers.</Typography>
        </> : <Alert severity="warning">Request {result?.record.reference} is created, but the customer link was not: {result?.linkError} Open the request to generate the link.</Alert>}
      </DialogContent>
      <DialogActions>
        {result?.url && <Button onClick={copy}>{copied ? 'Copied' : 'Copy link'}</Button>}
        <Button component={Link} to={`/bank/requests/${result?.record.id}`}>Open request</Button>
        <Button variant="contained" onClick={close}>Done</Button>
      </DialogActions>
    </Dialog>
  </>;
}
