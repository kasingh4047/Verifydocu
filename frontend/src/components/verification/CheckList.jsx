import { Box, Chip, LinearProgress, Stack, Tooltip, Typography } from '@mui/material';
import Icon from '../Icon';
import { tokens } from '../../theme';

// Check outcomes: colour always paired with an icon and a label.
export const checkStatusMeta = {
  PASSED: { label: 'Passed', icon: 'check', color: tokens.success, soft: tokens.successSoft },
  WARNING: { label: 'Warning', icon: 'alert', color: tokens.warning, soft: tokens.warningSoft },
  MANUAL_REVIEW: { label: 'Manual review', icon: 'review', color: tokens.violet, soft: tokens.violetSoft },
  FAILED: { label: 'Failed', icon: 'reject', color: tokens.danger, soft: tokens.dangerSoft },
  NOT_APPLICABLE: { label: 'Not applicable', icon: 'minus', color: tokens.neutral, soft: tokens.neutralSoft },
};
export const groupLabels = {
  QUALITY: 'Image quality', EXTRACTION: 'Text extraction', VALIDATION: 'Field validation', MATCHING: 'Data matching',
  DUPLICATES: 'Duplicate detection', INTEGRITY: 'Alteration indicators', BIOMETRIC: 'Biometrics', SYSTEM: 'Processing',
};
export const jobStateLabels = { NOT_STARTED: 'Not started', QUEUED: 'Queued', RUNNING: 'Running', COMPLETED: 'Completed' };

export function CheckStatusChip({ status, size = 'small' }) {
  const meta = checkStatusMeta[status] || checkStatusMeta.NOT_APPLICABLE;
  return <Chip size={size} icon={<Icon name={meta.icon} sx={{ fontSize: '15px !important', color: `${meta.color} !important` }} />} label={meta.label}
    sx={{ height: 22, bgcolor: meta.soft, color: meta.color, fontWeight: 650, fontSize: 11, '& .MuiChip-label': { pl: 0.5, pr: 1 } }} />;
}

export function CheckCounts({ counts = {} }) {
  return <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap aria-label="Check outcome counts">
    {['FAILED', 'MANUAL_REVIEW', 'WARNING', 'PASSED', 'NOT_APPLICABLE'].filter((key) => counts[key]).map((key) =>
      <Stack key={key} direction="row" spacing={0.75} alignItems="center" sx={{ px: 1, py: 0.5, borderRadius: 1.5, bgcolor: checkStatusMeta[key].soft }}>
        <Icon name={checkStatusMeta[key].icon} sx={{ fontSize: 15, color: checkStatusMeta[key].color }} />
        <Typography variant="caption" sx={{ fontWeight: 650, color: checkStatusMeta[key].color }}>{counts[key]} {checkStatusMeta[key].label.toLowerCase()}</Typography>
      </Stack>)}
  </Stack>;
}

function Confidence({ value }) {
  if (value == null) return null;
  return <Tooltip title="Confidence of this automated result, not of the customer's identity">
    <Stack direction="row" spacing={0.75} alignItems="center" sx={{ minWidth: 110 }}>
      <LinearProgress variant="determinate" value={value * 100} aria-label={`Confidence ${Math.round(value * 100)}%`}
        sx={{ flex: 1, height: 4, borderRadius: 2, bgcolor: tokens.neutralSoft, '& .MuiLinearProgress-bar': { bgcolor: tokens.textMuted } }} />
      <Typography variant="caption" color="text.secondary" sx={{ fontVariantNumeric: 'tabular-nums' }}>{Math.round(value * 100)}%</Typography>
    </Stack>
  </Tooltip>;
}

export function CheckRow({ item }) {
  // Only results that need action are tinted; a warning is a note and keeps a plain card.
  const flagged = ['FAILED', 'MANUAL_REVIEW'].includes(item.status);
  return <Box component="li" aria-label={item.check_name} sx={{ listStyle: 'none', p: 1.5, borderRadius: 2, border: `1px solid ${flagged ? checkStatusMeta[item.status].soft : tokens.border}`,
    bgcolor: flagged ? `${checkStatusMeta[item.status].soft}66` : 'background.paper' }}>
    <Stack direction="row" spacing={1} alignItems="flex-start" justifyContent="space-between">
      <Typography variant="body2" sx={{ fontWeight: 600 }}>{item.check_name}</Typography>
      <CheckStatusChip status={item.status} />
    </Stack>
    {item.failure_reason && <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>{item.failure_reason}</Typography>}
    {(item.extracted_value || item.expected_value) && <Stack direction={{ xs: 'column', sm: 'row' }} spacing={{ xs: 0.25, sm: 2 }} sx={{ mt: 0.75 }}>
      {item.extracted_value && <Typography variant="caption"><Box component="span" sx={{ color: 'text.secondary' }}>Found: </Box><strong>{item.extracted_value}</strong></Typography>}
      {item.expected_value && <Typography variant="caption"><Box component="span" sx={{ color: 'text.secondary' }}>Expected: </Box><strong>{item.expected_value}</strong></Typography>}
    </Stack>}
    {item.details?.requests && <Typography variant="caption" color="text.secondary" component="p">Related requests: {item.details.requests.join(', ')}</Typography>}
    {item.details?.customers && <Typography variant="caption" color="text.secondary" component="p">Related customers: {item.details.customers.join(', ')}</Typography>}
    {item.confidence != null && <Box sx={{ mt: 0.75 }}><Confidence value={item.confidence} /></Box>}
  </Box>;
}

const SEVERITY = { FAILED: 0, MANUAL_REVIEW: 1 };

export function CheckList({ results, summarizeIssues = false }) {
  if (!results.length) return <Typography variant="body2" color="text.secondary">No results yet.</Typography>;
  const groups = results.reduce((all, item) => ({ ...all, [item.group]: [...(all[item.group] || []), item] }), {});
  const issues = results.filter((item) => item.status in SEVERITY).sort((a, b) => SEVERITY[a.status] - SEVERITY[b.status]);
  const notes = results.filter((item) => item.status === 'WARNING');
  return <Stack spacing={2}>
    {summarizeIssues && <Box sx={{ p: 1.5, borderRadius: 2, bgcolor: issues.length ? tokens.warningSoft : tokens.successSoft }}>
      <Typography variant="subtitle2" component="h3" sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
        <Icon name={issues.length ? 'alert' : 'check'} sx={{ fontSize: 17, color: issues.length ? tokens.warning : tokens.success }} />
        {issues.length ? `Needs attention (${issues.length})` : 'No issues need action'}
      </Typography>
      {issues.length > 0 && <Stack component="ul" spacing={0.5} sx={{ m: 0, mt: 0.75, pl: 2.25 }} aria-label="Checks needing attention">
        {issues.map((item) => <Typography component="li" variant="body2" key={item.id}><strong>{item.check_name}</strong> · {checkStatusMeta[item.status].label}</Typography>)}
      </Stack>}
    </Box>}
    {summarizeIssues && notes.length > 0 && <Box sx={{ p: 1.5, borderRadius: 2, border: `1px solid ${tokens.border}` }}>
      <Typography variant="subtitle2" component="h3" sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
        <Icon name="info" sx={{ fontSize: 17, color: tokens.textSubtle }} />Notes ({notes.length})
      </Typography>
      <Typography variant="caption" color="text.secondary" component="p">Worth a glance; they do not block approval.</Typography>
      <Stack component="ul" spacing={0.5} sx={{ m: 0, mt: 0.75, pl: 2.25 }} aria-label="Check notes">
        {notes.map((item) => <Typography component="li" variant="body2" color="text.secondary" key={item.id}><strong>{item.check_name}</strong>{item.failure_reason ? ` · ${item.failure_reason}` : ''}</Typography>)}
      </Stack>
    </Box>}
    {Object.entries(groups).map(([group, items]) => <Box key={group}>
      <Typography variant="overline" sx={{ color: 'text.secondary' }}>{groupLabels[group] || group}</Typography>
      <Stack component="ul" spacing={1} sx={{ p: 0, m: 0 }}>{items.map((item) => <CheckRow key={item.id} item={item} />)}</Stack>
    </Box>)}
  </Stack>;
}
