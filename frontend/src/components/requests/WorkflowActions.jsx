import { useState } from 'react';
import { Button, Dialog, DialogActions, DialogContent, DialogContentText, DialogTitle, Stack, TextField } from '@mui/material';

// Button text and dialog copy for each target status. The server decides which are allowed.
const actions = {
  INITIATED: { label: 'Initiate request', variant: 'contained', body: 'The request leaves draft and can no longer be deleted silently. You can then issue an onboarding link.' },
  AWAITING_DOCUMENTS: { label: 'Mark awaiting documents', variant: 'outlined', body: 'Use this if the customer was contacted outside DocuVerify. Generating an onboarding link does this automatically.' },
  VERIFICATION_IN_PROGRESS: { label: 'Mark verification in progress', variant: 'outlined', body: 'Records that verification work has started on the submitted information.' },
  PENDING_REVIEW: { label: 'Send to review', variant: 'contained', body: 'The assigned reviewer will be able to approve, reject or request a correction.' },
  CORRECTION_REQUIRED: { label: 'Request correction', variant: 'outlined', reason: 'required', reasonLabel: 'What must the customer change?',
    body: 'The customer sees this message in the portal and can resubmit. Do not include internal notes.' },
  APPROVED: { label: 'Approve', variant: 'contained', color: 'success', body: 'Approve this KYC request. This decision is final and recorded in the audit trail.' },
  REJECTED: { label: 'Reject', variant: 'outlined', color: 'error', reason: 'required', reasonLabel: 'Rejection reason (internal)',
    body: 'Rejection is final. The reason is recorded for audit and is not shown to the customer.' },
  CANCELLED: { label: 'Cancel request', variant: 'outlined', color: 'error', reason: 'optional', reasonLabel: 'Cancellation reason (optional)',
    body: 'The request is closed and any active onboarding link is revoked. This cannot be undone.' },
};

export default function WorkflowActions({ record, onTransition, exclude = [] }) {
  const [target, setTarget] = useState(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [touched, setTouched] = useState(false);
  const action = target ? actions[target] : null;
  const missingReason = action?.reason === 'required' && !reason.trim();

  async function confirm() {
    setTouched(true);
    if (missingReason) return;
    setBusy(true);
    try { await onTransition(target, reason.trim() || null); close(); }
    finally { setBusy(false); }
  }
  function close() { setTarget(null); setReason(''); setTouched(false); }

  const available = record.allowed_transitions.filter((status) => actions[status] && !exclude.includes(status));
  if (!available.length) return null;
  return <>
    <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap aria-label="Workflow actions">
      {available.map((status) => <Button key={status} variant={actions[status].variant} color={actions[status].color || 'primary'} onClick={() => setTarget(status)}>{actions[status].label}</Button>)}
    </Stack>
    <Dialog open={Boolean(target)} onClose={busy ? undefined : close} aria-labelledby="transition-title" fullWidth maxWidth="sm" slotProps={{ paper: { sx: { borderRadius: 3 } } }}>
      <DialogTitle id="transition-title">{action?.label}?</DialogTitle>
      <DialogContent>
        <DialogContentText>{action?.body}</DialogContentText>
        {action?.reason && <TextField autoFocus fullWidth multiline minRows={3} sx={{ mt: 2 }} label={action.reasonLabel} value={reason} required={action.reason === 'required'}
          onChange={(event) => setReason(event.target.value)} inputProps={{ maxLength: 1000 }}
          error={touched && missingReason} helperText={touched && missingReason ? 'A reason is required.' : `${reason.length}/1000`} />}
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2 }}><Button onClick={close} disabled={busy}>Back</Button>
        <Button variant="contained" color={action?.color === 'error' ? 'error' : 'primary'} onClick={confirm} disabled={busy}>Confirm</Button></DialogActions>
    </Dialog>
  </>;
}
