import { useState } from 'react';
import {
  Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogContentText, DialogTitle, Divider, Stack, TextField, Typography,
} from '@mui/material';
import Icon from '../Icon';
import { documentLabels, ErrorAlert, formatDate, LoadingSkeleton, statusLabel } from '../Shared';
import useApiResource from '../../hooks/useApiResource';
import { addRequestComment, getReviewState, recordDecision } from '../../services/admin';
import { tokens } from '../../theme';

const MIN_REASON = 10;
const MIN_OVERRIDE = 20;
const copy = {
  APPROVED: { title: 'Approve this application?', confirm: 'Approve' },
  OVERRIDE: { title: 'Approve with a documented override?', confirm: 'Approve with override' },
  REJECTED: { title: 'Reject this application?', confirm: 'Reject', reasonLabel: 'Rejection reason (internal)' },
  CORRECTION_REQUIRED: { title: 'Request a correction?', confirm: 'Request correction', reasonLabel: 'What must the customer change? (shown to the customer)' },
};

function Requirement({ met, children }) {
  return <Stack direction="row" spacing={1} alignItems="flex-start" component="li" sx={{ listStyle: 'none' }}>
    <Icon name={met ? 'check' : 'reject'} sx={{ fontSize: 18, mt: '1px', color: met ? tokens.success : tokens.danger }} />
    <Typography variant="body2">{children}</Typography>
  </Stack>;
}

export default function ReviewDecisionPanel({ record, canDecide, canComment, onDecided }) {
  const state = useApiResource((signal) => getReviewState(record.id, signal), [record.id, record.version]);
  const [action, setAction] = useState(null);
  const [reason, setReason] = useState('');
  const [comment, setComment] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [touched, setTouched] = useState(false);
  if (!state.data) return state.error ? <ErrorAlert error={state.error} onRetry={state.retry} /> : <LoadingSkeleton rows={3} />;
  const { policy, decisions, comments } = state.data;
  const pending = record.status === 'PENDING_REVIEW';
  const minimum = action === 'OVERRIDE' ? MIN_OVERRIDE : action === 'APPROVED' ? 0 : MIN_REASON;
  const tooShort = reason.trim().length < minimum;

  function open(next) { setAction(next); setReason(''); setTouched(false); setError(''); }
  async function confirm() {
    setTouched(true);
    if (tooShort) return;
    setBusy(true); setError('');
    try {
      const override = action === 'OVERRIDE';
      await recordDecision(record.id, { decision: override ? 'APPROVED' : action, version: record.version,
        reason: !override && action !== 'APPROVED' ? reason.trim() : null, override_reason: override ? reason.trim() : null });
      setAction(null); state.retry(); await onDecided();
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  async function addComment() {
    if (!comment.trim()) return;
    setError('');
    try { await addRequestComment(record.id, comment.trim()); setComment(''); state.retry(); } catch (err) { setError(err.message); }
  }

  return <Stack spacing={2.25}>
    <ErrorAlert error={error && !action ? error : ''} />
    <Box>
      <Typography variant="subtitle2" sx={{ mb: 1 }}>Approval readiness</Typography>
      <Stack component="ul" spacing={0.75} sx={{ p: 0, m: 0 }} aria-label="Approval requirements">
        <Requirement met={policy.verification_complete}>Automated checks finished for every document</Requirement>
        <Requirement met={!policy.documents_not_accepted.length}>
          {policy.documents_not_accepted.length ? `Accept every document (pending: ${policy.documents_not_accepted.map((key) => documentLabels[key]).join(', ')})` : 'Every document accepted'}
        </Requirement>
        <Requirement met={!policy.mandatory_failures.length}>
          {policy.mandatory_failures.length ? `${policy.mandatory_failures.length} mandatory check${policy.mandatory_failures.length > 1 ? 's' : ''} failed` : 'No mandatory check failed'}
        </Requirement>
      </Stack>
      {policy.mandatory_failures.length > 0 && <Box component="ul" sx={{ m: 0, mt: 1, pl: 3.5 }}>
        {policy.mandatory_failures.map((item, index) => <Typography component="li" variant="caption" color="text.secondary" key={`${item.check_id}-${index}`}>
          {documentLabels[item.category] || 'Application'}: {item.check_name}{item.failure_reason ? ` (${item.failure_reason})` : ''}
        </Typography>)}
      </Box>}
    </Box>

    {canDecide && pending && <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap aria-label="Review decisions">
      <Button variant="contained" color="success" disabled={!policy.can_approve} onClick={() => open('APPROVED')}>Approve</Button>
      {policy.can_approve_with_override && <Button variant="outlined" color="warning" onClick={() => open('OVERRIDE')}>Approve with override</Button>}
      <Button variant="outlined" onClick={() => open('CORRECTION_REQUIRED')}>Request correction</Button>
      <Button variant="outlined" color="error" onClick={() => open('REJECTED')}>Reject</Button>
    </Stack>}
    {canDecide && pending && !policy.can_approve && !policy.can_approve_with_override && <Typography variant="caption" color="text.secondary">
      {policy.mandatory_failures.length && !policy.allow_override ? 'This bank does not allow overrides of mandatory checks.' : 'Complete the requirements above to approve.'}
    </Typography>}
    {!pending && <Alert severity="info" sx={{ py: 0 }}>Decisions are available while the application is pending review. Current status: {statusLabel(record.status)}.</Alert>}

    <Divider />
    <Box>
      <Typography variant="subtitle2" sx={{ mb: 1 }}>Previous decisions</Typography>
      {decisions.length === 0 ? <Typography variant="body2" color="text.secondary">No decisions yet.</Typography> :
        <Stack spacing={1} component="ol" sx={{ p: 0, m: 0, listStyle: 'none' }}>{decisions.map((item) => <Box component="li" key={item.id} sx={{ p: 1.25, borderRadius: 2, bgcolor: item.override ? tokens.warningSoft : tokens.surfaceMuted }}>
          <Typography variant="body2" sx={{ fontWeight: 650 }}>{statusLabel(item.decision)}{item.override ? ' with override' : ''}</Typography>
          {item.reason && <Typography variant="body2" color="text.secondary">{item.reason}</Typography>}
          {item.override && <Typography variant="body2" color="text.secondary">Override: {item.override_reason} (overrode {item.overridden_checks.join(', ')})</Typography>}
          <Typography variant="caption" color="text.secondary">{item.reviewer_name} · {formatDate(item.created_at)}</Typography>
        </Box>)}</Stack>}
    </Box>
    <Box>
      <Typography variant="subtitle2" sx={{ mb: 1 }}>Internal comments</Typography>
      {comments.length === 0 ? <Typography variant="body2" color="text.secondary">No comments yet.</Typography> :
        <Stack spacing={1} component="ol" sx={{ p: 0, m: 0, listStyle: 'none' }}>{comments.map((item) => <Box component="li" key={item.id} sx={{ p: 1.25, borderRadius: 2, bgcolor: tokens.surfaceMuted }}>
          <Typography variant="body2">{item.body}</Typography>
          <Typography variant="caption" color="text.secondary">{item.author_name} · {formatDate(item.created_at)}</Typography>
        </Box>)}</Stack>}
      {canComment && <Stack direction="row" spacing={1} sx={{ mt: 1.25 }}>
        <TextField size="small" fullWidth label="Add an internal comment" value={comment} onChange={(event) => setComment(event.target.value)} inputProps={{ maxLength: 1000 }} />
        <Button variant="outlined" onClick={addComment} disabled={!comment.trim()}>Add</Button>
      </Stack>}
    </Box>

    <Dialog open={Boolean(action)} onClose={busy ? undefined : () => setAction(null)} fullWidth maxWidth="sm" aria-labelledby="decision-title" slotProps={{ paper: { sx: { borderRadius: 3 } } }}>
      <DialogTitle id="decision-title">{action && copy[action].title}</DialogTitle>
      <DialogContent>
        <ErrorAlert error={error} />
        {action === 'APPROVED' && <DialogContentText>The application will be approved. This decision is final and recorded with your name.</DialogContentText>}
        {action === 'OVERRIDE' && <Stack spacing={1.5}>
          <Alert severity="warning">You are approving despite failed mandatory checks: {policy.mandatory_failures.map((item) => item.check_name).join('; ')}. Your justification is stored permanently and is subject to audit.</Alert>
          <TextField autoFocus multiline minRows={3} label="Justification for override" value={reason} onChange={(event) => setReason(event.target.value)} inputProps={{ maxLength: 1000 }}
            error={touched && tooShort} helperText={touched && tooShort ? `At least ${MIN_OVERRIDE} characters.` : 'What evidence supports approval despite these results?'} required />
        </Stack>}
        {(action === 'REJECTED' || action === 'CORRECTION_REQUIRED') && <TextField autoFocus fullWidth multiline minRows={3} sx={{ mt: 1 }} label={copy[action].reasonLabel}
          value={reason} onChange={(event) => setReason(event.target.value)} inputProps={{ maxLength: 1000 }} required
          error={touched && tooShort} helperText={touched && tooShort ? `At least ${MIN_REASON} characters.` : `${reason.length}/1000`} />}
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2 }}>
        <Button onClick={() => setAction(null)} disabled={busy}>Back</Button>
        <Button variant="contained" color={action === 'REJECTED' ? 'error' : action === 'OVERRIDE' ? 'warning' : 'primary'} onClick={confirm} disabled={busy}>{action && copy[action].confirm}</Button>
      </DialogActions>
    </Dialog>
  </Stack>;
}
