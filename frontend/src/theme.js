import { createTheme } from '@mui/material/styles';

// Design tokens: the single source of truth for colour, radius and elevation.
// Components should reference these (or the MUI palette built from them)
// rather than hard-coding hex values.
export const tokens = {
  navy: '#14243A',
  navyRaised: '#1B2F4A',
  navyBorder: 'rgba(255,255,255,0.08)',
  navyText: '#A9B8CC',
  navyMuted: '#7189A6',
  blue: '#2563EB',
  blueDark: '#1D4ED8',
  blueSoft: '#EFF4FF',
  teal: '#14B8A6',
  tealStrong: '#0D9488',
  tealSoft: '#E6F7F5',
  background: '#F5F7FA',
  surface: '#FFFFFF',
  surfaceMuted: '#F8FAFC',
  text: '#1F2937',
  textMuted: '#64748B',
  textSubtle: '#94A3B8',
  border: '#E5E9F0',
  borderStrong: '#D5DCE6',
  // Status colours are reserved for state and always ship with a text label.
  success: '#15803D', successSoft: '#ECFDF3',
  warning: '#B45309', warningSoft: '#FFF7E6',
  danger: '#DC2626', dangerSoft: '#FEF2F2',
  info: '#2563EB', infoSoft: '#EFF4FF',
  neutral: '#64748B', neutralSoft: '#F1F5F9',
  violet: '#6D28D9', violetSoft: '#F3EEFF',
  // Validated categorical chart order (blue, teal, orange): see Dashboard charts.
  chart: ['#2563EB', '#0D9488', '#EB6834'],
  shadowCard: '0 1px 2px rgba(16, 24, 40, 0.04), 0 1px 3px rgba(16, 24, 40, 0.04)',
  shadowRaised: '0 8px 24px rgba(16, 24, 40, 0.08)',
  radius: 12,
};

const theme = createTheme({
  palette: {
    primary: { main: tokens.blue, dark: tokens.blueDark, contrastText: '#FFFFFF' },
    secondary: { main: tokens.navy, contrastText: '#FFFFFF' },
    info: { main: tokens.blue },
    success: { main: tokens.success },
    warning: { main: tokens.warning },
    error: { main: tokens.danger },
    background: { default: tokens.background, paper: tokens.surface },
    text: { primary: tokens.text, secondary: tokens.textMuted },
    divider: tokens.border,
  },
  shape: { borderRadius: 8 },
  typography: {
    fontFamily: '"Inter Variable", Inter, "Segoe UI", Roboto, Helvetica, Arial, sans-serif',
    h3: { fontSize: '2rem', lineHeight: 1.2, fontWeight: 700, letterSpacing: '-0.03em' },
    h4: { fontSize: '1.5rem', lineHeight: 1.25, fontWeight: 700, letterSpacing: '-0.022em' },
    h5: { fontSize: '1.125rem', lineHeight: 1.35, fontWeight: 650, letterSpacing: '-0.01em' },
    h6: { fontSize: '0.9375rem', lineHeight: 1.4, fontWeight: 650, letterSpacing: '-0.005em' },
    subtitle2: { fontSize: '0.8125rem', fontWeight: 600 },
    body1: { fontSize: '0.9375rem', lineHeight: 1.55 },
    body2: { fontSize: '0.8125rem', lineHeight: 1.55 },
    caption: { fontSize: '0.75rem', lineHeight: 1.45 },
    overline: { fontSize: '0.6875rem', fontWeight: 650, letterSpacing: '0.08em', lineHeight: 1.6 },
    button: { textTransform: 'none', fontWeight: 600, fontSize: '0.8125rem' },
  },
  components: {
    MuiCssBaseline: {
      styleOverrides: {
        body: { fontFeatureSettings: '"cv11", "ss01"', WebkitFontSmoothing: 'antialiased' },
        '::selection': { background: '#DBE6FE' },
      },
    },
    MuiButton: {
      defaultProps: { disableElevation: true },
      styleOverrides: {
        root: { minHeight: 36, borderRadius: 8, paddingInline: 14 },
        containedPrimary: { '&:hover': { backgroundColor: tokens.blueDark } },
        outlined: { borderColor: tokens.borderStrong, color: tokens.text, '&:hover': { borderColor: tokens.textSubtle, backgroundColor: tokens.surfaceMuted } },
      },
    },
    MuiPaper: {
      styleOverrides: {
        root: { backgroundImage: 'none' },
        outlined: { borderColor: tokens.border, borderRadius: tokens.radius, boxShadow: tokens.shadowCard },
      },
    },
    MuiOutlinedInput: {
      styleOverrides: {
        root: {
          backgroundColor: tokens.surface, fontSize: '0.875rem', borderRadius: 8,
          '& .MuiOutlinedInput-notchedOutline': { borderColor: tokens.borderStrong },
          '&:hover .MuiOutlinedInput-notchedOutline': { borderColor: tokens.textSubtle },
        },
      },
    },
    MuiTableCell: {
      styleOverrides: {
        head: { color: tokens.textMuted, fontSize: '0.6875rem', fontWeight: 650, textTransform: 'uppercase', letterSpacing: '0.06em', backgroundColor: tokens.surfaceMuted, whiteSpace: 'nowrap' },
        root: { borderBottom: `1px solid ${tokens.border}`, padding: '13px 16px' },
      },
    },
    MuiTableRow: { styleOverrides: { root: { '&:last-child td': { borderBottom: 0 } } } },
    MuiTooltip: {
      styleOverrides: { tooltip: { backgroundColor: tokens.navy, fontSize: '0.75rem', fontWeight: 500, borderRadius: 6, padding: '6px 10px' } },
    },
    MuiToggleButton: {
      styleOverrides: {
        root: {
          textTransform: 'none', fontWeight: 600, fontSize: '0.75rem', padding: '4px 12px', color: tokens.textMuted, borderColor: tokens.border,
          '&.Mui-selected': { backgroundColor: tokens.surface, color: tokens.text, boxShadow: tokens.shadowCard },
        },
      },
    },
    MuiAlert: { styleOverrides: { root: { borderRadius: 10, fontSize: '0.8125rem' } } },
  },
});

export default theme;
