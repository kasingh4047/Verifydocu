import { useEffect, useState } from 'react';
import { Alert, Box, Button, Container, Paper, Stack, TableBody, TableCell, TableHead, TableRow, TextField, Typography } from '@mui/material';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import Icon from '../components/Icon';
import { ChangePasswordScreen, OneTimeSecret } from '../components/admin/Secrets';
import { DataTable, ErrorAlert, Loading, LoadingSkeleton, PageHeading, SectionCard } from '../components/Shared';
import useApiResource from '../hooks/useApiResource';
import { createBank, createBankAdmin, listBanks } from '../services/admin';
import { tokens } from '../theme';

// Super admin workspace: provision banks and their first administrator. No access to bank KYC data.
export default function PlatformAdmin() {
  const navigate = useNavigate();
  const [user, setUser] = useState(null);
  const [error, setError] = useState('');
  const banks = useApiResource((signal) => (user?.role === 'SUPER_ADMIN' && !user.must_change_password ? listBanks(signal) : Promise.resolve([])), [user?.role, user?.must_change_password]);
  const statistics = useApiResource((signal) => (user?.role === 'SUPER_ADMIN' && !user.must_change_password ? api('/platform/reports', { signal }) : Promise.resolve(null)), [user?.role, user?.must_change_password]);
  const [name, setName] = useState('');
  const [admin, setAdmin] = useState({});
  const [secret, setSecret] = useState(null);
  const loadUser = () => api('/auth/me').then(setUser).catch((err) => setError(err.message));
  useEffect(() => { loadUser(); }, []);
  async function logout() { await api('/auth/logout', { method: 'POST' }).catch(() => {}); navigate('/login', { replace: true }); }
  async function run(promise) {
    setError('');
    try { const result = await promise(); banks.retry(); statistics.retry(); return result; } catch (err) { setError(err.message); return null; }
  }

  if (!user) return error ? <Container sx={{ py: 4 }}><ErrorAlert error={error} /><Button onClick={() => navigate('/login')}>Sign in</Button></Container> : <Loading />;
  if (user.must_change_password) return <ChangePasswordScreen user={user} onChanged={loadUser} onLogout={logout} />;
  if (user.role !== 'SUPER_ADMIN') return <Container sx={{ py: 4 }}><Alert severity="warning">Only platform administrators can use this page.</Alert></Container>;

  return <Box sx={{ minHeight: '100vh', bgcolor: 'background.default' }}>
    <Box component="header" sx={{ bgcolor: tokens.navy, color: '#fff' }}>
      <Container maxWidth="lg" sx={{ display: 'flex', alignItems: 'center', gap: 1.5, minHeight: 64 }}>
        <Icon name="shield" /><Typography sx={{ fontWeight: 700, flex: 1 }}>DocuVerify · Platform administration</Typography>
        <Typography variant="body2" sx={{ color: tokens.navyText }}>{user.username}</Typography>
        <Button onClick={logout} sx={{ color: tokens.navyText }}>Sign out</Button>
      </Container>
    </Box>
    <Container maxWidth="lg" component="main" sx={{ py: 4 }}>
      <PageHeading title="Banks" description="Each bank is an isolated tenant. Platform administrators provision banks but cannot see their customers, applications or documents." />
      <Stack spacing={2.5}>
        <ErrorAlert error={error} />
        {secret && <OneTimeSecret label="Temporary password" value={secret.value} username={secret.username} />}
        <SectionCard title="Add a bank" titleId="add-bank-title">
          <Stack component="form" direction={{ xs: 'column', sm: 'row' }} spacing={1.5} onSubmit={async (event) => { event.preventDefault(); if (await run(() => createBank(name))) setName(''); }}>
            <TextField size="small" label="Bank name" value={name} onChange={(event) => setName(event.target.value)} required sx={{ flex: 1 }} />
            <Button type="submit" variant="contained">Create bank</Button>
          </Stack>
        </SectionCard>
        <Paper variant="outlined" sx={{ overflow: 'hidden' }}>
          {!banks.data ? <LoadingSkeleton rows={3} /> : <DataTable size="small" minWidth={640} aria-label="Banks">
            <TableHead><TableRow><TableCell>Bank</TableCell><TableCell>Active users</TableCell><TableCell>Add administrator</TableCell></TableRow></TableHead>
            <TableBody>{banks.data.map((bank) => <TableRow key={bank.id}>
              <TableCell><Typography variant="body2" sx={{ fontWeight: 600 }}>{bank.name}</Typography><Typography variant="caption" color="text.secondary">{bank.id}</Typography></TableCell>
              <TableCell>{bank.active_users}</TableCell>
              <TableCell><Stack direction="row" spacing={1}>
                <TextField size="small" label="Admin username" value={admin[bank.id] || ''} onChange={(event) => setAdmin({ ...admin, [bank.id]: event.target.value })}
                  slotProps={{ htmlInput: { 'aria-label': `Administrator username for ${bank.name}` } }} />
                <Button variant="outlined" size="small" onClick={async () => {
                  const result = await run(() => createBankAdmin(bank.id, admin[bank.id] || ''));
                  if (result) { setSecret({ username: result.user.username, value: result.temporary_password }); setAdmin({ ...admin, [bank.id]: '' }); }
                }}>Create</Button>
              </Stack></TableCell>
            </TableRow>)}</TableBody>
          </DataTable>}
        </Paper>
        <Paper variant="outlined" sx={{ overflow: 'hidden' }}>
          <Box sx={{ px: 2.5, pt: 2.25, pb: 1.5 }}><Typography variant="h6" component="h2">Bank-wise statistics</Typography>
            <Typography variant="body2" color="text.secondary">Applications created in the last 30 days. Aggregate counts only; no customer or application details.</Typography></Box>
          {!statistics.data ? <LoadingSkeleton rows={3} /> : <DataTable size="small" minWidth={640} aria-label="Bank-wise statistics">
            <TableHead><TableRow><TableCell>Bank</TableCell><TableCell align="right">Applications</TableCell><TableCell align="right">Open</TableCell><TableCell align="right">Approved</TableCell><TableCell align="right">Rejected</TableCell><TableCell align="right">Avg processing</TableCell></TableRow></TableHead>
            <TableBody>{statistics.data.banks.map((row) => <TableRow key={row.bank_id}><TableCell>{row.bank_name}</TableCell><TableCell align="right">{row.total}</TableCell>
              <TableCell align="right">{row.open}</TableCell><TableCell align="right">{row.approved}</TableCell><TableCell align="right">{row.rejected}</TableCell>
              <TableCell align="right">{row.average_processing_hours == null ? '—' : `${row.average_processing_hours} h`}</TableCell></TableRow>)}</TableBody>
          </DataTable>}
        </Paper>
      </Stack>
    </Container>
  </Box>;
}
