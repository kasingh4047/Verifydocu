import { useEffect, useRef, useState } from 'react';
import { Paper, Stack, Typography } from '@mui/material';
import { useNavigate } from 'react-router-dom';
import { LoadingSkeleton } from '../../components/Shared';
import { startSession } from '../../services/portal';
import PortalLayout from './PortalLayout';
import { InvalidLink } from './PortalApplication';

// Exchanges the link token (in the URL fragment, never sent to servers or logs) for an
// HttpOnly portal cookie, then removes the token from the address bar and history.
export default function PortalEntry() {
  const navigate = useNavigate();
  const [failed, setFailed] = useState(false);
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const token = new URLSearchParams(window.location.hash.slice(1)).get('token');
    window.history.replaceState(null, '', '/onboard');
    if (!token) { navigate('/onboard/application', { replace: true }); return; }
    startSession(token)
      .then(() => navigate('/onboard/application', { replace: true }))
      .catch(() => setFailed(true));
  }, [navigate]);
  return <PortalLayout>
    {failed ? <InvalidLink /> : <Paper variant="outlined" sx={{ p: 3 }}><Stack spacing={1}>
      <Typography variant="h6" component="h1">Opening your secure onboarding link…</Typography>
      <LoadingSkeleton rows={2} />
    </Stack></Paper>}
  </PortalLayout>;
}
