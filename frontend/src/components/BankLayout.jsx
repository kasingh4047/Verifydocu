import { Suspense, useEffect, useState } from 'react';
import { Alert, Box, Button, Container, useMediaQuery, useTheme } from '@mui/material';
import { Link, Navigate, Outlet, useNavigate } from 'react-router-dom';
import { ChangePasswordScreen } from './admin/Secrets';
import { api } from '../api';
import { bankRoles, ErrorAlert, Loading } from './Shared';
import Sidebar from './Sidebar';
import TopHeader from './TopHeader';

export default function BankLayout() {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const theme = useTheme();
  const mobile = useMediaQuery(theme.breakpoints.down('md'));
  const navigate = useNavigate();

  const loadUser = () => api('/auth/me').then(setUser);
  useEffect(() => {
    const controller = new AbortController();
    api('/auth/me', { signal: controller.signal })
      .then(setUser)
      .catch((err) => { if (err.name !== 'AbortError') setError(err.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, []);

  // The session cookie is shared by every tab of this browser: signing in as someone else in
  // another tab silently changes who this tab acts as. Re-check when the tab regains focus and,
  // if the account changed, reload so the screen shows that account's permissions.
  const userId = user?.id;
  useEffect(() => {
    if (!userId) return undefined;
    let checking = false;
    async function verify() {
      if (checking || document.visibilityState === 'hidden') return;
      checking = true;
      try {
        const current = await api('/auth/me');
        if (current.id !== userId) window.location.reload();
      } catch (err) {
        if (err.status === 401) navigate('/login', { replace: true });
      } finally { checking = false; }
    }
    window.addEventListener('focus', verify);
    document.addEventListener('visibilitychange', verify);
    return () => { window.removeEventListener('focus', verify); document.removeEventListener('visibilitychange', verify); };
  }, [userId, navigate]);

  async function logout() {
    try {
      await api('/auth/logout', { method: 'POST' });
      navigate('/login', { replace: true });
    } catch (err) {
      setError(err.message);
    }
  }

  if (loading) return <Loading />;
  if (!user) return <Container sx={{ py: 4 }}><ErrorAlert error={error} /><Button component={Link} to="/login">Sign in</Button></Container>;
  if (user.must_change_password) return <ChangePasswordScreen user={user} onChanged={loadUser} onLogout={logout} />;
  if (user.role === 'SUPER_ADMIN') return <Navigate to="/platform" replace />;
  if (!bankRoles.includes(user.role)) return <Container sx={{ py: 4 }}><Alert severity="warning">This account cannot access the bank portal.</Alert><Button onClick={logout}>Sign out</Button><ErrorAlert error={error} /></Container>;

  return <Box sx={{ display: 'flex', minHeight: '100vh' }}>
    <Sidebar user={user} mobile={mobile} open={sidebarOpen} onClose={() => setSidebarOpen(false)} collapsed={collapsed} onToggle={() => setCollapsed((value) => !value)} />
    <Box sx={{ flex: 1, minWidth: 0 }}>
      <TopHeader user={user} onUserChanged={loadUser} onMenu={() => setSidebarOpen(true)} onLogout={logout} />
      <Container component="main" maxWidth={false} sx={{ maxWidth: 1480, py: { xs: 2.5, md: 3.5 }, px: { xs: 2, md: 3.5 } }}><ErrorAlert error={error} /><Suspense fallback={<Loading />}><Outlet context={{ user }} /></Suspense></Container>
    </Box>
  </Box>;
}
