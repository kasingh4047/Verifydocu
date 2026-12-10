import { Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogContentText, DialogTitle, InputAdornment, Paper, Skeleton, Stack, Table, TableContainer, TextField, Typography } from '@mui/material';

import Icon from './Icon';

import { tokens } from '../theme';



export const documentLabels = {

  PAN_CARD: 'PAN Card', AADHAAR_CARD: 'Aadhaar Card', PASSPORT: 'Passport', DRIVING_LICENCE: 'Driving Licence',

  VOTER_ID: 'Voter ID', ADDRESS_PROOF: 'Address proof',

};

export const statusLabels = {

  DRAFT: 'Draft', INITIATED: 'Initiated', AWAITING_DOCUMENTS: 'Awaiting documents', DOCUMENTS_SUBMITTED: 'Documents submitted',

  VERIFICATION_IN_PROGRESS: 'Verification in progress', PENDING_REVIEW: 'Pending review', CORRECTION_REQUIRED: 'Correction required',

  APPROVED: 'Approved', REJECTED: 'Rejected', CANCELLED: 'Cancelled', ACTIVE: 'Active', INACTIVE: 'Inactive',

};

export const documentStatusLabels = {
  UPLOADED: 'Uploaded', PROCESSING: 'Processing', PROCESSED: 'Processed', VERIFICATION_FAILED: 'Verification failed',
  PENDING_REVIEW: 'Pending review', ACCEPTED: 'Accepted', REJECTED: 'Rejected', RESUBMISSION_REQUIRED: 'Resubmission required',
  QUALITY_FAILED: 'Needs a clearer copy', WRONG_TYPE: 'Wrong document',
};
const documentStatusStyles = {
  UPLOADED: ['infoSoft', 'info'], PROCESSING: ['infoSoft', 'info'], PROCESSED: ['tealSoft', 'tealStrong'],
  VERIFICATION_FAILED: ['dangerSoft', 'danger'], PENDING_REVIEW: ['violetSoft', 'violet'], ACCEPTED: ['successSoft', 'success'],
  REJECTED: ['dangerSoft', 'danger'], RESUBMISSION_REQUIRED: ['warningSoft', 'warning'], MISSING: ['neutralSoft', 'neutral'],
  QUALITY_FAILED: ['dangerSoft', 'danger'], WRONG_TYPE: ['dangerSoft', 'danger'],
};
export function DocumentStatusChip({ status }) {
  const [background, color] = documentStatusStyles[status] || documentStatusStyles.MISSING;
  return <Chip size="small" label={documentStatusLabels[status] || 'Not uploaded'} sx={{ height: 22, borderRadius: '6px', bgcolor: tokens[background], color: tokens[color], fontSize: '0.6875rem', fontWeight: 650 }} />;
}
export function formatBytes(bytes) {
  if (bytes == null) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
export const statuses = ['DRAFT', 'INITIATED', 'AWAITING_DOCUMENTS', 'DOCUMENTS_SUBMITTED', 'VERIFICATION_IN_PROGRESS', 'PENDING_REVIEW', 'CORRECTION_REQUIRED', 'APPROVED', 'REJECTED', 'CANCELLED'];

export const priorities = ['LOW', 'NORMAL', 'HIGH', 'URGENT'];

export const priorityLabels = { LOW: 'Low', NORMAL: 'Normal', HIGH: 'High', URGENT: 'Urgent' };

export const roleLabels = {

  SUPER_ADMIN: 'Super Admin', BANK_ADMIN: 'Bank Admin', KYC_EXECUTIVE: 'KYC Executive', BANK_REVIEWER: 'KYC Reviewer', AUDITOR: 'Auditor', CUSTOMER: 'Customer',

};

export const bankRoles = ['BANK_ADMIN', 'KYC_EXECUTIVE', 'BANK_REVIEWER', 'AUDITOR'];

export const isStaff = (user) => ['BANK_ADMIN', 'KYC_EXECUTIVE'].includes(user?.role);

export const statusLabel = (status) => statusLabels[status] || humanize(status);



export function humanize(value) { return value?.replaceAll('_', ' ') ?? '—'; }

export function formatDate(value) {

  if (!value) return '—';

  return value.includes('T') ? new Date(value.endsWith('Z') ? value : `${value}Z`).toLocaleString(undefined, { timeZone: 'UTC' }) : value;

}

export function formatShortDate(value) {

  if (!value) return '—';

  const date = new Date(value.includes('T') ? (value.endsWith('Z') ? value : `${value}Z`) : `${value}T00:00:00Z`);

  return date.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });

}



// Status → [background, foreground]. Status colour is always paired with a text label.

export const statusStyles = {

  ACTIVE: [tokens.successSoft, tokens.success], APPROVED: [tokens.successSoft, tokens.success],

  REJECTED: [tokens.dangerSoft, tokens.danger], CANCELLED: [tokens.neutralSoft, tokens.neutral], INACTIVE: [tokens.neutralSoft, tokens.neutral],

  PENDING_REVIEW: [tokens.violetSoft, tokens.violet], AWAITING_DOCUMENTS: [tokens.warningSoft, tokens.warning],

  CORRECTION_REQUIRED: [tokens.warningSoft, tokens.warning], DOCUMENTS_SUBMITTED: [tokens.tealSoft, tokens.tealStrong],

  VERIFICATION_IN_PROGRESS: [tokens.infoSoft, tokens.info], INITIATED: [tokens.infoSoft, tokens.info], DRAFT: [tokens.neutralSoft, tokens.neutral],

};



export function StatusChip({ status }) {

  const [background, color] = statusStyles[status] || statusStyles.DRAFT;

  return <Chip size="small" label={statusLabel(status)} icon={<Box component="span" sx={{ width: 6, height: 6, borderRadius: '50%', bgcolor: color, ml: '8px !important' }} />}

    sx={{ height: 24, borderRadius: '6px', bgcolor: background, color, fontSize: '0.6875rem', fontWeight: 650, letterSpacing: '.02em', '& .MuiChip-label': { pl: 0.75, pr: 1 } }} />;

}



const priorityStyles = {

  LOW: [tokens.neutralSoft, tokens.neutral], NORMAL: [tokens.surfaceMuted, tokens.textMuted],

  HIGH: [tokens.warningSoft, tokens.warning], URGENT: [tokens.dangerSoft, tokens.danger],

};



export function PriorityChip({ priority }) {

  const [background, color] = priorityStyles[priority] || priorityStyles.NORMAL;

  return <Chip size="small" variant="outlined" label={priorityLabels[priority] || priority}

    sx={{ height: 22, borderRadius: '6px', bgcolor: background, color, borderColor: 'transparent', fontSize: '0.6875rem', fontWeight: 650 }} />;

}



// Review SLA: state of the deadline and the time left or exceeded.
const slaStyles = {
  ON_TIME: ['On time', tokens.successSoft, tokens.success], DUE_SOON: ['Due soon', tokens.warningSoft, tokens.warning], OVERDUE: ['Overdue', tokens.dangerSoft, tokens.danger],
};

function duration(milliseconds) {
  const minutes = Math.max(1, Math.floor(Math.abs(milliseconds) / 60_000));
  if (minutes < 60) return `${minutes} min`;
  return minutes < 48 * 60 ? `${Math.floor(minutes / 60)} h` : `${Math.floor(minutes / 1440)} days`;
}

export function SlaChip({ status, dueAt }) {
  if (!slaStyles[status]) return '—';
  const [label, background, color] = slaStyles[status];
  const left = new Date(`${dueAt}Z`).getTime() - Date.now();
  return <Chip size="small" label={`${label} · ${duration(left)} ${status === 'OVERDUE' ? 'late' : 'left'}`} title={`Review deadline: ${formatDate(dueAt)}`}
    sx={{ height: 22, borderRadius: '6px', bgcolor: background, color, fontSize: '0.6875rem', fontWeight: 650 }} />;
}

// Label/value pair used in detail cards.

export function DetailItem({ label, children }) {

  return <Box sx={{ minWidth: 0 }}>

    <Typography variant="caption" color="text.secondary" component="dt" sx={{ fontWeight: 600 }}>{label}</Typography>

    <Typography variant="body2" component="dd" sx={{ m: 0, mt: 0.25, fontWeight: 500, overflowWrap: 'anywhere' }}>{children ?? '—'}</Typography>

  </Box>;

}



export function DetailGrid({ children, columns = 2 }) {

  return <Box component="dl" sx={{ m: 0, display: 'grid', gap: 2.25, gridTemplateColumns: { xs: '1fr', sm: `repeat(${columns}, minmax(0, 1fr))` } }}>{children}</Box>;

}



export function PageHeader({ title, description, action, eyebrow }) {

  return <Stack direction={{ xs: 'column', sm: 'row' }} justifyContent="space-between" alignItems={{ xs: 'flex-start', sm: 'flex-end' }} spacing={2} sx={{ mb: 3 }}>

    <Box>

      {eyebrow && <Typography variant="overline" sx={{ color: 'primary.main' }}>{eyebrow}</Typography>}

      <Typography component="h1" variant="h4">{title}</Typography>

      {description && <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>{description}</Typography>}

    </Box>{action}

  </Stack>;

}

export const PageHeading = PageHeader;



const tones = {

  blue: [tokens.blueSoft, tokens.blue], amber: [tokens.warningSoft, tokens.warning], green: [tokens.successSoft, tokens.success],

  purple: [tokens.violetSoft, tokens.violet], red: [tokens.dangerSoft, tokens.danger], teal: [tokens.tealSoft, tokens.tealStrong],

  slate: [tokens.neutralSoft, tokens.neutral],

};



export function IconBadge({ icon, tone = 'blue', size = 36 }) {

  const [background, color] = tones[tone] || tones.blue;

  return <Box sx={{ width: size, height: size, borderRadius: 2, bgcolor: background, color, display: 'grid', placeItems: 'center', flexShrink: 0 }}><Icon name={icon} sx={{ fontSize: Math.round(size * 0.5) }} /></Box>;

}



// KPI tile: label, headline value and an optional supporting line. Values come from the API;

// pass `unavailable` text instead of a value when the metric cannot be computed yet.

export function KpiCard({ label, value, icon = 'requests', tone = 'blue', hint, unavailable }) {

  return <Paper variant="outlined" sx={{ p: 2.25, height: '100%', display: 'flex', flexDirection: 'column' }}>

    <Stack direction="row" justifyContent="space-between" alignItems="flex-start" spacing={1}>

      <Typography variant="body2" color="text.secondary" sx={{ fontWeight: 600 }}>{label}</Typography>

      <IconBadge icon={icon} tone={tone} size={32} />

    </Stack>

    {unavailable ?

      <Typography component="p" variant="h4" sx={{ mt: 0.75, color: tokens.textSubtle }} aria-label={`${label}: not available`}>—</Typography> :

      <Typography component="p" variant="h4" sx={{ mt: 0.75, fontVariantNumeric: 'tabular-nums' }}>{value}</Typography>}

    {(hint || unavailable) && <Typography variant="caption" color="text.secondary" sx={{ mt: 'auto', pt: 0.5 }}>{unavailable || hint}</Typography>}

  </Paper>;

}

export const SummaryCard = KpiCard;



// Standard white content card with a header row (title, description, optional action).

export function SectionCard({ title, description, action, children, padded = true, titleId, sx }) {

  return <Paper variant="outlined" component="section" aria-labelledby={titleId} sx={{ overflow: 'hidden', ...sx }}>

    <Stack direction="row" justifyContent="space-between" alignItems="flex-start" sx={{ px: 2.5, pt: 2.25, pb: padded ? 0 : 1.75, flexWrap: 'wrap', gap: 1.5 }}>

      <Box sx={{ minWidth: 0, flex: '1 1 200px' }}>

        <Typography variant="h6" component="h2" id={titleId}>{title}</Typography>

        {description && <Typography variant="body2" color="text.secondary" sx={{ mt: 0.25 }}>{description}</Typography>}

      </Box>

      {action}

    </Stack>

    <Box sx={padded ? { p: 2.5 } : undefined}>{children}</Box>

  </Paper>;

}



// Explicitly marks a capability whose backend does not exist yet. Never replace with sample data.

export function UnavailableNotice({ title, description, milestone, icon = 'gauge' }) {

  return <Stack alignItems="center" textAlign="center" spacing={1} sx={{ py: 4, px: 2, border: `1px dashed ${tokens.borderStrong}`, borderRadius: 2, bgcolor: tokens.surfaceMuted }}>

    <IconBadge icon={icon} tone="slate" size={40} />

    <Typography variant="subtitle2">{title}</Typography>

    <Typography variant="body2" color="text.secondary" sx={{ maxWidth: 320 }}>{description}</Typography>

    {milestone && <Chip size="small" label={milestone} sx={{ height: 22, fontSize: '0.6875rem', fontWeight: 600, bgcolor: tokens.neutralSoft, color: tokens.textMuted }} />}

  </Stack>;

}



// Meter list: one row per category with a label, a bar against the whole, and the count.

export function MeterList({ rows, total, label }) {

  return <Stack spacing={1.75} role="list" aria-label={label}>

    {rows.map((row) => {

      const share = total ? (row.value / total) * 100 : 0;

      return <Box key={row.key} role="listitem">

        <Stack direction="row" justifyContent="space-between" alignItems="baseline" spacing={1}>

          <Stack direction="row" spacing={1} alignItems="center">

            <Box sx={{ width: 8, height: 8, borderRadius: '2px', bgcolor: row.color }} />

            <Typography variant="body2" sx={{ fontWeight: 500 }}>{row.label}</Typography>

          </Stack>

          <Typography variant="body2" sx={{ fontVariantNumeric: 'tabular-nums' }}>

            <Box component="span" sx={{ fontWeight: 650 }}>{row.value}</Box>

            <Box component="span" sx={{ color: 'text.secondary', ml: 0.75 }}>{total ? `${Math.round(share)}%` : '—'}</Box>

          </Typography>

        </Stack>

        <Box sx={{ mt: 0.75, height: 6, borderRadius: 3, bgcolor: tokens.neutralSoft, overflow: 'hidden' }} aria-hidden="true">

          <Box sx={{ width: `${share}%`, height: '100%', bgcolor: row.color, borderRadius: 3, transition: 'width .4s ease' }} />

        </Box>

      </Box>;

    })}

  </Stack>;

}



export function SearchInput(props) {

  return <TextField size="small" {...props} slotProps={{ ...props.slotProps, input: { ...props.slotProps?.input, startAdornment: <InputAdornment position="start"><Icon name="search" sx={{ fontSize: 18, color: 'text.secondary' }} /></InputAdornment> } }} />;

}



export function FilterToolbar({ children, ...props }) {

  return <Stack {...props} direction={{ xs: 'column', md: 'row' }} spacing={1.5} sx={{ p: 2, alignItems: { md: 'center' }, ...props.sx }}>{children}</Stack>;

}



export function DataTable({ children, minWidth = 760, ...props }) {

  return <TableContainer sx={{ overflowX: 'auto' }}><Table {...props} sx={{ minWidth, ...props.sx }}>{children}</Table></TableContainer>;

}



export function EmptyState({ title, description, action, icon = 'inbox' }) {

  return <Stack alignItems="center" textAlign="center" spacing={1} sx={{ px: 3, py: 6 }}>

    <IconBadge icon={icon} tone="blue" size={48} />

    <Typography variant="h6" sx={{ pt: 0.5 }}>{title}</Typography>

    <Typography variant="body2" color="text.secondary" sx={{ maxWidth: 350 }}>{description}</Typography>

    {action && <Box sx={{ pt: 1 }}>{action}</Box>}

  </Stack>;

}



export function LoadingSkeleton({ rows = 4 }) {

  return <Box role="status" aria-label="Loading" sx={{ p: 2.5 }}>{Array.from({ length: rows }, (_, index) => <Skeleton key={index} height={38} sx={{ mb: 0.75 }} />)}</Box>;

}

export const Loading = LoadingSkeleton;



export function ErrorAlert({ error, onRetry }) {

  return error ? <Alert severity="error" sx={{ mb: 2 }} action={onRetry && <Button color="inherit" size="small" onClick={onRetry}>Retry</Button>}>{error}</Alert> : null;

}



export function ConfirmationDialog({ open, title, children, onCancel, onConfirm, confirmLabel = 'Confirm', busy = false }) {

  return <Dialog open={open} onClose={busy ? undefined : onCancel} aria-labelledby="confirm-title" slotProps={{ paper: { sx: { borderRadius: 3 } } }}>

    <DialogTitle id="confirm-title">{title}</DialogTitle>

    <DialogContent><DialogContentText component="div">{children}</DialogContentText></DialogContent>

    <DialogActions sx={{ px: 3, pb: 2 }}><Button onClick={onCancel} disabled={busy}>Back</Button><Button onClick={onConfirm} disabled={busy} variant="contained">{confirmLabel}</Button></DialogActions>

  </Dialog>;

}

export const ConfirmDialog = ConfirmationDialog;

