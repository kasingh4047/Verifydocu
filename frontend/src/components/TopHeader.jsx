import { Avatar, Box, Breadcrumbs, Button, Divider, IconButton, Menu, MenuItem, Popover, Stack, Switch, Tooltip, Typography } from '@mui/material';
import { useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import Icon from './Icon';
import NotificationsMenu from './NotificationsMenu';
import { humanize, roleLabels } from './Shared';
import { setAvailability } from '../services/admin';
import { tokens } from '../theme';


function contextFor(pathname) {
  if (pathname === '/bank') return { section: 'Dashboard', title: 'Overview' };
  if (pathname === '/bank/queue') return { section: 'Verification queue', title: 'Work queue' };
  if (pathname === '/bank/re-kyc') return { section: 'Re-KYC', title: 'Re-KYC due' };
  if (pathname === '/bank/reports') return { section: 'Compliance', title: 'Reports and analytics' };
  if (pathname === '/bank/audit') return { section: 'Compliance', title: 'Audit logs' };
  if (pathname === '/bank/settings') return { section: 'Compliance', title: 'Settings' };
  if (pathname.startsWith('/bank/customers')) return { section: 'Customers', title: pathname === '/bank/customers' ? 'Customer directory' : pathname.endsWith('/new') ? 'New customer' : 'Customer details' };
  return { section: 'KYC requests', title: pathname === '/bank/requests' ? 'Request management' : pathname.endsWith('/new') ? 'New request' : pathname.endsWith('/workspace') ? 'Verification workspace' : 'Request details' };
}

export default function TopHeader({ user, onMenu, onLogout, onUserChanged }) {
  const [anchor, setAnchor] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const reviewer = user.role === 'BANK_REVIEWER';
  const away = reviewer && user.is_available === false;
  async function toggleAvailability() {
    setBusy(true); setError('');
    try { await setAvailability(away); await onUserChanged(); } catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  const context = contextFor(useLocation().pathname);
  const roleLabel = roleLabels[user.role] || humanize(user.role);
  return <Box component="header" sx={{ position: 'sticky', top: 0, zIndex: 10, minHeight: 64, px: { xs: 2, md: 3.5 }, bgcolor: 'rgba(255,255,255,.92)', backdropFilter: 'saturate(180%) blur(8px)', borderBottom: 1, borderColor: 'divider', display: 'flex', alignItems: 'center', gap: { xs: 1, sm: 1.5 } }}>
    <IconButton aria-label="Open navigation" onClick={onMenu} sx={{ display: { md: 'none' }, ml: -1 }}><Icon name="menu" /></IconButton>
    <Box sx={{ flexGrow: 1, minWidth: 0 }}>
      <Breadcrumbs separator={<Icon name="right" sx={{ fontSize: 13, color: tokens.textSubtle }} />} aria-label="Breadcrumb" sx={{ '& .MuiBreadcrumbs-separator': { mx: 0.5 } }}>
        <Typography component={Link} to="/bank" variant="caption" sx={{ color: 'text.secondary', textDecoration: 'none', '&:hover': { color: 'text.primary' } }}>Workspace</Typography>
        <Typography variant="caption" color="text.secondary" noWrap>{context.section}</Typography>
        <Typography variant="caption" color="text.primary" sx={{ fontWeight: 600 }} noWrap aria-current="page">{context.title}</Typography>
      </Breadcrumbs>
    </Box>

    {user.bank_name && <Stack direction="row" spacing={0.75} alignItems="center" sx={{ display: { xs: 'none', lg: 'flex' }, px: 1.25, py: 0.5, borderRadius: 5, bgcolor: tokens.surfaceMuted, border: `1px solid ${tokens.border}` }}>
      <Box sx={{ width: 6, height: 6, borderRadius: '50%', bgcolor: tokens.teal }} aria-hidden="true" />
      <Typography variant="caption" sx={{ fontWeight: 600 }}>{user.bank_name}</Typography>
    </Stack>}

    <NotificationsMenu />

    <Button onClick={onLogout} color="inherit" size="small" sx={{ display: { xs: 'none', sm: 'inline-flex' }, color: 'text.secondary' }}>Sign out</Button>
    <Button onClick={(event) => setAnchor(event.currentTarget)} aria-label="Profile menu" aria-haspopup="menu" aria-expanded={Boolean(anchor)}
      sx={{ minWidth: 0, px: 0.75, color: 'text.primary', gap: 1, textAlign: 'left', borderRadius: 2 }}>
      <Avatar sx={{ width: 32, height: 32, bgcolor: tokens.navy, color: '#fff', fontSize: 12, fontWeight: 650 }}>{user.username.slice(0, 2).toUpperCase()}</Avatar>
      <Box sx={{ display: { xs: 'none', lg: 'block' }, minWidth: 0 }}><Typography variant="body2" sx={{ fontWeight: 650, lineHeight: 1.25 }}>{user.username}</Typography><Typography variant="caption" color="text.secondary">{roleLabel}{away ? ' · Away' : ''}</Typography></Box>
      <Icon name="down" sx={{ fontSize: 16, color: 'text.secondary' }} />
    </Button>
    <Menu anchorEl={anchor} open={Boolean(anchor)} onClose={() => setAnchor(null)} slotProps={{ list: { 'aria-label': 'Profile options' }, paper: { sx: { mt: 1, minWidth: 220, borderRadius: 3, boxShadow: tokens.shadowRaised, border: `1px solid ${tokens.border}` } } }}
      anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }} transformOrigin={{ vertical: 'top', horizontal: 'right' }}>
      <Box sx={{ px: 2, py: 1.25 }}>
        <Typography variant="body2" fontWeight={650}>{user.username}</Typography>
        <Typography variant="caption" color="text.secondary" component="p">{roleLabel}{user.bank_name ? ` · ${user.bank_name}` : ''}</Typography>
      </Box>
      <Divider />
      {reviewer && <MenuItem role="menuitemcheckbox" aria-checked={!away} aria-label="Available for new requests" disabled={busy} onClick={toggleAvailability} sx={{ mt: 0.5, fontSize: 14, gap: 1.5, whiteSpace: 'normal' }}>
        <Box sx={{ flex: 1, maxWidth: 220 }}>{away ? 'Away' : 'Available'}
          <Typography variant="caption" color="text.secondary" component="p">{away ? 'You get no new requests automatically.' : 'New requests can be assigned to you.'}</Typography></Box>
        <Switch checked={!away} size="small" tabIndex={-1} slotProps={{ input: { 'aria-hidden': true, tabIndex: -1 } }} sx={{ pointerEvents: 'none' }} />
      </MenuItem>}
      {error && <Typography role="alert" variant="caption" color="error" component="p" sx={{ px: 2, py: 0.5 }}>{error}</Typography>}
      <MenuItem onClick={() => { setAnchor(null); onLogout(); }} sx={{ mt: 0.5, fontSize: 14 }}><Icon name="logout" sx={{ fontSize: 18, mr: 1.25 }} />Sign out</MenuItem>
    </Menu>
  </Box>;
}
