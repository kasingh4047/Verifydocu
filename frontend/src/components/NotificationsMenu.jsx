import { useCallback, useEffect, useState } from 'react';
import { Badge, Box, Button, Divider, IconButton, Popover, Stack, Tab, Tabs, Tooltip, Typography } from '@mui/material';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import Icon from './Icon';
import { ErrorAlert, formatDate } from './Shared';
import { tokens } from '../theme';

const POLL_MS = 30_000;
const kindIcons = { ASSIGNED: 'users', DOCUMENTS_SUBMITTED: 'documents', REVIEW_PENDING: 'review', CORRECTION_REQUIRED: 'history', APPROVED: 'check', REJECTED: 'reject' };
const send = (path) => api(path, { method: 'POST', body: JSON.stringify({}) });

export default function NotificationsMenu() {
  const navigate = useNavigate();
  const [anchor, setAnchor] = useState(null);
  const [view, setView] = useState('inbox');
  const [data, setData] = useState({ items: [], unread: 0 });
  const [error, setError] = useState('');
  const load = useCallback(async (signal) => {
    try { setData(await api(`/notifications${view === 'archived' ? '?status=ARCHIVED' : ''}`, { signal })); setError(''); }
    catch (err) { if (err.name !== 'AbortError') setError(err.message); }
  }, [view]);
  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    const timer = setInterval(() => load(), POLL_MS);
    return () => { controller.abort(); clearInterval(timer); };
  }, [load]);

  async function act(path) { await send(path).catch((err) => setError(err.message)); load(); }
  async function open(item) {
    if (item.status === 'UNREAD') await send(`/notifications/${item.id}/read`).catch(() => {});
    setAnchor(null);
    load();
    if (item.request_id) navigate(item.kind === 'REVIEW_PENDING' ? `/bank/requests/${item.request_id}/workspace` : `/bank/requests/${item.request_id}`);
  }

  return <>
    <Tooltip title="Notifications">
      <IconButton aria-label={data.unread ? `Notifications, ${data.unread} unread` : 'Notifications'} onClick={(event) => setAnchor(event.currentTarget)} sx={{ color: 'text.secondary' }}>
        <Badge badgeContent={data.unread} color="error" max={99}><Icon name="bell" sx={{ fontSize: 19 }} /></Badge>
      </IconButton>
    </Tooltip>
    <Popover open={Boolean(anchor)} anchorEl={anchor} onClose={() => setAnchor(null)} anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }} transformOrigin={{ vertical: 'top', horizontal: 'right' }}
      slotProps={{ paper: { sx: { mt: 1, width: 380, maxWidth: 'calc(100vw - 24px)', borderRadius: 3, boxShadow: tokens.shadowRaised, border: `1px solid ${tokens.border}` } } }}>
      <Stack direction="row" alignItems="center" justifyContent="space-between" sx={{ px: 2, pt: 1.5 }}>
        <Typography variant="subtitle2" component="h2">Notifications</Typography>
        {data.unread > 0 && view === 'inbox' && <Button size="small" onClick={() => act('/notifications/read-all')}>Mark all as read</Button>}
      </Stack>
      <Tabs value={view} onChange={(_, value) => setView(value)} sx={{ px: 1, minHeight: 40, '& .MuiTab-root': { minHeight: 40, textTransform: 'none', fontWeight: 600 } }}>
        <Tab value="inbox" label="Inbox" /><Tab value="archived" label="Archived" />
      </Tabs>
      <Divider />
      {error && <Box sx={{ p: 1.5 }}><ErrorAlert error={error} /></Box>}
      {data.items.length === 0 ? <Typography variant="body2" color="text.secondary" sx={{ p: 3, textAlign: 'center' }}>{view === 'inbox' ? 'You are all caught up.' : 'No archived notifications.'}</Typography> :
        <Box component="ul" aria-label="Notification list" sx={{ listStyle: 'none', m: 0, p: 0, maxHeight: 420, overflowY: 'auto' }}>
          {data.items.map((item) => <Box component="li" key={item.id} sx={{ display: 'flex', gap: 1.25, px: 2, py: 1.25, borderBottom: `1px solid ${tokens.border}`, bgcolor: item.status === 'UNREAD' ? tokens.blueSoft : 'transparent' }}>
            <Box sx={{ width: 30, height: 30, borderRadius: 1.5, bgcolor: 'background.paper', border: `1px solid ${tokens.border}`, display: 'grid', placeItems: 'center', flexShrink: 0 }}>
              <Icon name={kindIcons[item.kind] || 'bell'} sx={{ fontSize: 16, color: tokens.textMuted }} />
            </Box>
            <Box sx={{ flex: 1, minWidth: 0, cursor: item.request_id ? 'pointer' : 'default' }} onClick={() => open(item)} role="button" tabIndex={0}
              onKeyDown={(event) => { if (event.key === 'Enter') open(item); }} aria-label={`${item.title}: ${item.body}`}>
              <Typography variant="body2" sx={{ fontWeight: item.status === 'UNREAD' ? 650 : 500 }}>{item.title}</Typography>
              <Typography variant="body2" color="text.secondary">{item.body}</Typography>
              <Typography variant="caption" color="text.secondary">{formatDate(item.created_at)}</Typography>
            </Box>
            <Stack spacing={0.25}>
              {item.status !== 'ARCHIVED' && <Tooltip title={item.status === 'UNREAD' ? 'Mark as read' : 'Mark as unread'}>
                <IconButton size="small" aria-label={item.status === 'UNREAD' ? 'Mark as read' : 'Mark as unread'} onClick={() => act(`/notifications/${item.id}/${item.status === 'UNREAD' ? 'read' : 'unread'}`)}>
                  <Icon name={item.status === 'UNREAD' ? 'check' : 'clock'} sx={{ fontSize: 16 }} />
                </IconButton></Tooltip>}
              {item.status !== 'ARCHIVED' && <Tooltip title="Archive"><IconButton size="small" aria-label="Archive" onClick={() => act(`/notifications/${item.id}/archive`)}><Icon name="inbox" sx={{ fontSize: 16 }} /></IconButton></Tooltip>}
            </Stack>
          </Box>)}
        </Box>}
    </Popover>
  </>;
}
