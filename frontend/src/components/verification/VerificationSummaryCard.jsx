import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, LinearProgress, Stack, Typography } from '@mui/material';
import { Link } from 'react-router-dom';
import Icon from '../Icon';
import { ErrorAlert, SectionCard } from '../Shared';
import useApiResource from '../../hooks/useApiResource';
import usePolling from '../../hooks/usePolling';
import { getVerification, rerunVerification } from '../../services/verification';
import { CheckCounts, jobStateLabels } from './CheckList';

export default function VerificationSummaryCard({ record, onChanged }) {
  const resource = useApiResource((signal) => getVerification(record.id, signal), [record.id, record.version]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const data = resource.data;
  const running = data && ['QUEUED', 'RUNNING'].includes(data.state);
  const refresh = useCallback(() => resource.retry(), [resource]);
  usePolling(running, refresh);
  // When processing finishes the request status may change (routed to review), so reload the page data.
  const previous = useRef(data?.state);
  useEffect(() => {
    if (previous.current && previous.current !== 'COMPLETED' && data?.state === 'COMPLETED') onChanged?.();
    previous.current = data?.state;
  }, [data?.state, onChanged]);

  if (!data && !resource.error) return null;
  const done = data ? data.documents.filter((item) => item.job && ['COMPLETED', 'FAILED'].includes(item.job.status)).length : 0;
  async function rerun() {
    setBusy(true); setError('');
    try { await rerunVerification(record.id); resource.retry(); } catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  return <SectionCard title="Automated verification" titleId="verification-title"
    description="Checks that support the reviewer. They do not approve or reject the application."
    action={data && data.state !== 'NOT_STARTED' && <Button component={Link} to={`/bank/requests/${record.id}/workspace`} variant="contained" size="small" endIcon={<Icon name="arrow" sx={{ fontSize: 16 }} />}>Open verification workspace</Button>}>
    <ErrorAlert error={error || resource.error} onRetry={resource.error ? resource.retry : undefined} />
    {data && <Stack spacing={1.5}>
      {data.state === 'NOT_STARTED' ? <Typography variant="body2" color="text.secondary">Checks start automatically when the customer submits their application.</Typography> : <>
        <Stack direction="row" spacing={1} alignItems="center">
          <Typography variant="body2" sx={{ fontWeight: 600 }}>{jobStateLabels[data.state]}</Typography>
          <Typography variant="body2" color="text.secondary">· {done} of {data.documents.length} documents processed</Typography>
        </Stack>
        {running && <LinearProgress aria-label="Verification in progress" sx={{ height: 5, borderRadius: 3 }} />}
        <CheckCounts counts={data.counts} />
      </>}
      {!data.values_visible && data.state !== 'NOT_STARTED' && <Alert severity="info" sx={{ py: 0 }}>Your role sees check outcomes without extracted personal data.</Alert>}
      {data.can_rerun && !running && <Button size="small" onClick={rerun} disabled={busy} startIcon={<Icon name="history" sx={{ fontSize: 16 }} />} sx={{ alignSelf: 'flex-start' }}>Re-run checks</Button>}
    </Stack>}
  </SectionCard>;
}
