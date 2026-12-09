import { useState } from 'react';
import { Alert, Box, Button, InputAdornment, Paper, Stack, TextField, Typography } from '@mui/material';
import { changePassword } from '../../services/admin';
import Icon from '../Icon';
import { ErrorAlert } from '../Shared';
import { tokens } from '../../theme';

// A credential returned once by the server. It is never stored or shown again.
export function OneTimeSecret({ label, value, username }) {
  const [copied, setCopied] = useState(false);
  return <Alert severity="success" icon={false} sx={{ display: 'block' }}>
    <Typography variant="body2" sx={{ fontWeight: 650, mb: 1 }}>Temporary password for {username}. Copy it now; it will not be shown again.</Typography>
    <TextField size="small" fullWidth label={label} value={value} slotProps={{ htmlInput: { readOnly: true, 'aria-label': label },
      input: { endAdornment: <InputAdornment position="end"><Button size="small" onClick={async () => { await navigator.clipboard.writeText(value).catch(() => {}); setCopied(true); }}>{copied ? 'Copied' : 'Copy'}</Button></InputAdornment> } }} />
    <Typography variant="caption" color="text.secondary" component="p" sx={{ mt: 1 }}>Share it through an approved channel. The user must choose a new password at first sign-in.</Typography>
  </Alert>;
}

export function ChangePasswordScreen({ user, onChanged, onLogout }) {
  const [form, setForm] = useState({ current_password: '', new_password: '', confirm: '' });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const change = (key) => (event) => setForm({ ...form, [key]: event.target.value });
  async function submit(event) {
    event.preventDefault(); setError('');
    if (form.new_password.length < 12) { setError('Use at least 12 characters.'); return; }
    if (form.new_password !== form.confirm) { setError('The new passwords do not match.'); return; }
    setBusy(true);
    try { await changePassword({ current_password: form.current_password, new_password: form.new_password }); await onChanged(); }
    catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  return <Box sx={{ minHeight: '100vh', display: 'grid', placeItems: 'center', p: 2, bgcolor: 'background.default' }}>
    <Paper variant="outlined" sx={{ p: { xs: 3, sm: 4 }, width: '100%', maxWidth: 440 }}>
      <Stack component="form" spacing={2.25} onSubmit={submit} noValidate>
        <Box sx={{ width: 40, height: 40, borderRadius: 2, display: 'grid', placeItems: 'center', bgcolor: tokens.blueSoft, color: tokens.blue }}><Icon name="shield" /></Box>
        <Box><Typography variant="h5" component="h1">Choose a new password</Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>Signed in as {user.username}. You must replace your temporary password before continuing.</Typography></Box>
        <ErrorAlert error={error} />
        <TextField label="Temporary password" type="password" autoComplete="current-password" value={form.current_password} onChange={change('current_password')} required />
        <TextField label="New password" type="password" autoComplete="new-password" value={form.new_password} onChange={change('new_password')} required helperText="At least 12 characters." />
        <TextField label="Confirm new password" type="password" autoComplete="new-password" value={form.confirm} onChange={change('confirm')} required />
        <Button type="submit" variant="contained" disabled={busy}>{busy ? 'Saving…' : 'Save password'}</Button>
        <Button onClick={onLogout} color="inherit" sx={{ color: 'text.secondary' }}>Sign out</Button>
      </Stack>
    </Paper>
  </Box>;
}
