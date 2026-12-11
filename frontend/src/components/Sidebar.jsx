import { Box, Chip, Drawer, IconButton, List, ListItemButton, Stack, Tooltip, Typography } from '@mui/material';
import { NavLink } from 'react-router-dom';
import Icon from './Icon';
import { tokens } from '../theme';
import { isStaff } from './Shared';

export const SIDEBAR_WIDTH = 256;
export const SIDEBAR_COLLAPSED_WIDTH = 72;

// `available: false` items are planned modules. They are shown so the product
// structure is visible, but rendered as disabled entries rather than links.
const sections = [
  { heading: 'Overview', items: [
    { label: 'Dashboard', path: '/bank', icon: 'dashboard', end: true },
  ] },
  { heading: 'KYC operations', items: [
    { label: 'Customers', path: '/bank/customers', icon: 'users', staff: true },
    { label: 'KYC requests', path: '/bank/requests', icon: 'requests' },
    { label: 'Verification queue', path: '/bank/queue', icon: 'queue' },
    { label: 'Re-KYC', path: '/bank/re-kyc', icon: 'history', staff: true },
  ] },
  { heading: 'Compliance', items: [
    { label: 'Reports', path: '/bank/reports', icon: 'reports', roles: ['BANK_ADMIN', 'KYC_EXECUTIVE', 'AUDITOR'] },
    { label: 'Audit logs', path: '/bank/audit', icon: 'audit', roles: ['BANK_ADMIN', 'AUDITOR'] },
    { label: 'Settings', path: '/bank/settings', icon: 'settings', roles: ['BANK_ADMIN', 'AUDITOR'] },
  ] },
];

const itemSx = (compact) => ({
  minHeight: 40, mb: 0.25, borderRadius: 2, px: compact ? 1.6 : 1.4, gap: 1.4, color: tokens.navyText,
  transition: 'background-color .15s ease, color .15s ease',
  '&:hover': { bgcolor: 'rgba(255,255,255,.06)', color: '#fff' },
  '&.active': { bgcolor: 'rgba(37,99,235,.22)', color: '#fff', '& .nav-icon': { color: '#8DB4FF' } },
  '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: -2 },
});

export default function Sidebar({ user, mobile, open, onClose, collapsed, onToggle }) {
  const compact = collapsed && !mobile;
  const width = compact ? SIDEBAR_COLLAPSED_WIDTH : SIDEBAR_WIDTH;
  return <Drawer variant={mobile ? 'temporary' : 'permanent'} open={mobile ? open : true} onClose={onClose}
    ModalProps={mobile ? { keepMounted: true } : undefined}
    sx={{ width: mobile ? 0 : width, flexShrink: 0, transition: 'width .2s ease', '& .MuiDrawer-paper': { width, boxSizing: 'border-box', bgcolor: tokens.navy, color: '#fff', border: 0, overflowX: 'hidden', transition: 'width .2s ease' } }}>
    <Stack direction="row" alignItems="center" spacing={1.25} sx={{ minHeight: 68, px: compact ? 2 : 2.25 }}>
      <Box sx={{ width: 34, height: 34, display: 'grid', placeItems: 'center', color: '#fff', background: `linear-gradient(135deg, ${tokens.blue} 0%, ${tokens.teal} 100%)`, borderRadius: 2, flexShrink: 0 }}><Icon name="shield" sx={{ fontSize: 19 }} /></Box>
      {!compact && <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography sx={{ fontWeight: 700, fontSize: '1rem', lineHeight: 1.15, letterSpacing: '-0.01em' }}>DocuVerify</Typography>
        <Typography sx={{ fontSize: 11, color: tokens.navyMuted, mt: 0.2 }}>KYC platform</Typography>
      </Box>}
      {mobile && <IconButton aria-label="Close navigation" onClick={onClose} sx={{ color: tokens.navyText }}><Icon name="close" fontSize="small" /></IconButton>}
    </Stack>

    {!compact && user.bank_name && <Box sx={{ mx: 1.5, mb: 1, px: 1.5, py: 1.25, borderRadius: 2, bgcolor: tokens.navyRaised, border: `1px solid ${tokens.navyBorder}` }}>
      <Typography sx={{ fontSize: 10.5, color: tokens.navyMuted, fontWeight: 600, letterSpacing: '.06em', textTransform: 'uppercase' }}>Organization</Typography>
      <Typography noWrap sx={{ fontSize: 13, fontWeight: 600, mt: 0.25 }} title={user.bank_name}>{user.bank_name}</Typography>
    </Box>}

    <Box component="nav" aria-label="Bank navigation" sx={{ px: 1.25, flex: 1, overflowY: 'auto' }}>
      {sections.map((section) => {
        const items = section.items.filter((item) => (!item.staff || isStaff(user)) && (!item.roles || item.roles.includes(user.role)));
        if (!items.length) return null;
        return <Box key={section.heading} sx={{ pt: compact ? 1.5 : 2 }}>
          {!compact && <Typography sx={{ px: 1.4, pb: 0.75, fontSize: 10.5, fontWeight: 650, letterSpacing: '.1em', textTransform: 'uppercase', color: tokens.navyMuted }}>{section.heading}</Typography>}
          <List disablePadding>
            {items.map((item) => {
              const content = <>
                <Icon name={item.icon} className="nav-icon" sx={{ fontSize: 19, flexShrink: 0 }} />
                {!compact && <Typography variant="body2" sx={{ fontWeight: 550, whiteSpace: 'nowrap', flex: 1 }}>{item.label}</Typography>}
                {!compact && item.available === false && <Chip label="Soon" size="small" sx={{ height: 18, fontSize: 10, fontWeight: 600, bgcolor: 'rgba(255,255,255,.07)', color: tokens.navyMuted, '& .MuiChip-label': { px: 0.75 } }} />}
              </>;
              const tooltip = compact ? (item.available === false ? `${item.label} (coming soon)` : item.label) : '';
              return <Tooltip key={item.label} title={tooltip} placement="right">
                {item.available === false ?
                  <ListItemButton component="div" aria-disabled="true" aria-label={`${item.label} (coming soon)`} tabIndex={-1} disableRipple
                    sx={{ ...itemSx(compact), cursor: 'default', opacity: 0.6, '&:hover': { bgcolor: 'transparent' } }}>{content}</ListItemButton> :
                  <ListItemButton component={NavLink} to={item.path} end={item.end} onClick={mobile ? onClose : undefined} aria-label={item.label} sx={itemSx(compact)}>{content}</ListItemButton>}
              </Tooltip>;
            })}
          </List>
        </Box>;
      })}
    </Box>

    {!mobile && <Box sx={{ px: 1.25, pb: 1.75, pt: 1, borderTop: `1px solid ${tokens.navyBorder}` }}>
      <ListItemButton onClick={onToggle} aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} sx={{ ...itemSx(compact), mb: 0 }}>
        <Icon name={collapsed ? 'right' : 'left'} sx={{ fontSize: 18 }} />{!collapsed && <Typography variant="body2" sx={{ fontWeight: 550 }}>Collapse sidebar</Typography>}
      </ListItemButton>
    </Box>}
  </Drawer>;
}
