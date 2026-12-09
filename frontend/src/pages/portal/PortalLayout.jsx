import { Box, Button, Container, Stack, Typography } from '@mui/material';
import Icon from '../../components/Icon';
import { tokens } from '../../theme';

// Customer-facing shell: no bank navigation, no staff controls.
export default function PortalLayout({ bankName, onExit, children }) {
  return <Box sx={{ minHeight: '100vh', bgcolor: 'background.default' }}>
    <Box component="header" sx={{ bgcolor: tokens.navy, color: '#fff' }}>
      <Container maxWidth="md" sx={{ display: 'flex', alignItems: 'center', gap: 1.5, minHeight: 64 }}>
        <Box sx={{ width: 32, height: 32, display: 'grid', placeItems: 'center', background: `linear-gradient(135deg, ${tokens.blue} 0%, ${tokens.teal} 100%)`, borderRadius: 2 }}><Icon name="shield" sx={{ fontSize: 18 }} /></Box>
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography sx={{ fontWeight: 700, lineHeight: 1.2 }} noWrap>{bankName || 'Secure KYC onboarding'}</Typography>
          <Typography sx={{ fontSize: 11.5, color: tokens.navyText }}>Secure onboarding · powered by DocuVerify</Typography>
        </Box>
        {onExit && <Button onClick={onExit} size="small" sx={{ color: tokens.navyText }}>Exit</Button>}
      </Container>
    </Box>
    <Container component="main" maxWidth="md" sx={{ py: { xs: 3, md: 5 } }}>
      {children}
      <Stack direction="row" spacing={1} alignItems="center" justifyContent="center" sx={{ mt: 4, color: 'text.secondary' }}>
        <Icon name="shield" sx={{ fontSize: 14 }} />
        <Typography variant="caption">Your connection to this page is private to this link. Never share your onboarding link.</Typography>
      </Stack>
    </Container>
  </Box>;
}
