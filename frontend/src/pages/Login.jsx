import { useEffect, useState } from 'react';
import { Alert, Box, Button, Paper, Stack, TextField, Typography } from '@mui/material';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import { ErrorAlert } from '../components/Shared';
import Icon from '../components/Icon';

export default function Login() {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [serviceDown, setServiceDown] = useState(false);
  const navigate = useNavigate();

  useEffect(() => {
    const controller = new AbortController();
    // Already signed in: go straight to the workspace (BankLayout routes platform admins onward).
    api('/auth/me', { signal: controller.signal }).then(() => navigate('/bank', { replace: true })).catch(() => {});
    // Tell staff up front if the service is down, instead of a confusing sign-in failure.
    fetch('/api/health', { signal: controller.signal })
      .then((response) => setServiceDown(!response.ok))
      .catch((err) => { if (err.name !== 'AbortError') setServiceDown(true); });
    return () => controller.abort();
  }, [navigate]);

  async function submit(event) {
    event.preventDefault();
    setError(''); setBusy(true);
    try {
      await api('/auth/login', { method: 'POST', body: JSON.stringify({ username, password }) });
      setPassword('');
      navigate('/bank', { replace: true });
    } catch (err) {
      setError(err.message === 'Session expired or not signed in.' ? 'Invalid username or password.' : err.message);
    } finally { setBusy(false); }
  }

  return <Box sx={{ minHeight: '100vh', display: 'grid', gridTemplateColumns: { xs: '1fr', md: 'minmax(300px, 42%) 1fr' } }}>
    <Box sx={{ bgcolor: '#14243A', color: '#fff', p: { xs: 3, md: 5 }, display: 'flex', flexDirection: 'column' }}>
      <Stack direction="row" spacing={1.5} alignItems="center">
        <Box sx={{ width: 38, height: 38, borderRadius: 1.5, bgcolor: 'primary.main', display: 'grid', placeItems: 'center' }}><Icon name="shield" /></Box>
        <Typography variant="h6">DocuVerify</Typography>
      </Stack>
      <Box sx={{ my: 'auto', py: { xs: 3, md: 8 }, maxWidth: 360 }}>
        <Typography variant="overline" sx={{ color: '#A9B8CC', letterSpacing: '.12em', fontWeight: 700 }}>BANK WORKSPACE</Typography>
        <Typography variant="h3" component="p" sx={{ mt: 1, color: '#fff' }}>A clearer view of KYC requests.</Typography>
        <Typography sx={{ mt: 2, color: '#A9B8CC' }}>Manage customer records and verification workflows in one place.</Typography>
      </Box>
      <Typography variant="caption" sx={{ color: '#A9B8CC', display: { xs: 'none', md: 'block' } }}>DocuVerify · Bank portal</Typography>
    </Box>
    <Box sx={{ display: 'grid', placeItems: 'center', p: { xs: 2.5, sm: 4 } }}>
      <Paper variant="outlined" sx={{ p: { xs: 3, sm: 4 }, width: '100%', maxWidth: 440, borderColor: 'divider', borderRadius: 2 }}>
        <Stack component="form" spacing={2.25} onSubmit={submit}>
          <Box><Typography variant="h4" component="h1">Bank sign in</Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>Use your locally provisioned bank account to continue.</Typography></Box>
          {serviceDown && <Alert severity="warning" role="alert">DocuVerify can’t be reached right now, so sign-in won’t work. Please try again shortly or contact your administrator.</Alert>}
          <ErrorAlert error={error} />
          <TextField label="Username" autoComplete="username" required value={username} onChange={(e) => setUsername(e.target.value)} />
          <TextField label="Password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          <Button type="submit" variant="contained" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</Button>
          <Alert severity="info" icon={false} role="note" sx={{ fontSize: 13 }}>Automated checks assist reviewers; they do not confirm identity and never make the final
            KYC decision. Not yet approved for real customer data: use synthetic data only.</Alert>
        </Stack>
      </Paper>
    </Box>
  </Box>;
}
