import { useState } from 'react';
import { Box, Paper, Skeleton, Stack, ToggleButton, ToggleButtonGroup, Typography } from '@mui/material';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import useApiResource from '../../hooks/useApiResource';
import { getTrends } from '../../services/dashboard';
import { ErrorAlert, SectionCard } from '../Shared';
import { tokens } from '../../theme';

// Fixed categorical order, validated for colour-vision deficiency on white.
const series = [
  { key: 'created', label: 'Created', color: tokens.chart[0] },
  { key: 'approved', label: 'Approved', color: tokens.chart[1] },
  { key: 'rejected', label: 'Rejected', color: tokens.chart[2] },
];
const periods = [['daily', 'Daily'], ['weekly', 'Weekly'], ['monthly', 'Monthly']];

function bucketLabel(start, period, long = false) {
  const date = new Date(`${start}T00:00:00Z`);
  if (period === 'monthly') return date.toLocaleDateString(undefined, { month: long ? 'long' : 'short', year: long ? 'numeric' : '2-digit', timeZone: 'UTC' });
  const day = date.toLocaleDateString(undefined, { day: 'numeric', month: 'short', ...(long ? { year: 'numeric' } : {}), timeZone: 'UTC' });
  return period === 'weekly' && long ? `Week of ${day}` : day;
}

function ChartTooltip({ active, payload, label, period }) {
  if (!active || !payload?.length) return null;
  return <Paper sx={{ px: 1.5, py: 1.25, borderRadius: 2, boxShadow: tokens.shadowRaised, border: `1px solid ${tokens.border}`, minWidth: 160 }}>
    <Typography variant="caption" sx={{ fontWeight: 650, display: 'block', mb: 0.5 }}>{bucketLabel(label, period, true)}</Typography>
    {series.map((item) => {
      const entry = payload.find((value) => value.dataKey === item.key);
      return <Stack key={item.key} direction="row" justifyContent="space-between" spacing={2} alignItems="center">
        <Stack direction="row" spacing={0.75} alignItems="center"><Box sx={{ width: 8, height: 8, borderRadius: '2px', bgcolor: item.color }} /><Typography variant="caption" color="text.secondary">{item.label}</Typography></Stack>
        <Typography variant="caption" sx={{ fontWeight: 650, fontVariantNumeric: 'tabular-nums' }}>{entry?.value ?? 0}</Typography>
      </Stack>;
    })}
  </Paper>;
}

export default function TrendChart() {
  const [period, setPeriod] = useState('daily');
  const { data, error, loading, retry } = useApiResource((signal) => getTrends(period, signal), [period]);
  const buckets = data?.period === period ? data.buckets : null;
  const isEmpty = buckets && buckets.every((bucket) => !bucket.created && !bucket.approved && !bucket.rejected);
  const totals = buckets && Object.fromEntries(series.map((item) => [item.key, buckets.reduce((sum, bucket) => sum + bucket[item.key], 0)]));

  return <SectionCard title="KYC request trends" titleId="trend-title" description="Requests created and decided, by period (UTC)."
    action={<ToggleButtonGroup size="small" exclusive value={period} onChange={(_, value) => value && setPeriod(value)} aria-label="Trend period"
      sx={{ bgcolor: tokens.surfaceMuted, p: 0.25, borderRadius: 2, '& .MuiToggleButton-root': { border: 0, borderRadius: '6px !important' } }}>
      {periods.map(([value, label]) => <ToggleButton key={value} value={value}>{label}</ToggleButton>)}
    </ToggleButtonGroup>}>
    <ErrorAlert error={error} onRetry={retry} />
    <Stack direction="row" spacing={3} sx={{ mb: 2, flexWrap: 'wrap', rowGap: 1 }} aria-label="Chart legend">
      {series.map((item) => <Stack key={item.key} direction="row" spacing={1} alignItems="center">
        <Box sx={{ width: 10, height: 10, borderRadius: '3px', bgcolor: item.color }} />
        <Typography variant="body2" color="text.secondary">{item.label}</Typography>
        {totals && <Typography variant="body2" sx={{ fontWeight: 650, fontVariantNumeric: 'tabular-nums' }}>{totals[item.key]}</Typography>}
      </Stack>)}
    </Stack>
    <Box sx={{ position: 'relative', height: 260 }}>
      {!buckets && loading && <Skeleton variant="rounded" height={260} aria-label="Loading trends" />}
      {buckets && <>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={buckets} margin={{ top: 4, right: 4, left: -18, bottom: 0 }} barGap={2} barCategoryGap="22%" accessibilityLayer>
            <CartesianGrid vertical={false} stroke={tokens.border} />
            <XAxis dataKey="start" tickFormatter={(value) => bucketLabel(value, period)} tickLine={false} axisLine={{ stroke: tokens.border }} tick={{ fill: tokens.textMuted, fontSize: 11 }} interval="preserveStartEnd" minTickGap={12} />
            <YAxis allowDecimals={false} tickLine={false} axisLine={false} tick={{ fill: tokens.textMuted, fontSize: 11 }} width={44} />
            <Tooltip cursor={{ fill: 'rgba(100,116,139,.08)' }} content={<ChartTooltip period={period} />} />
            {series.map((item) => <Bar key={item.key} dataKey={item.key} name={item.label} fill={item.color} radius={[4, 4, 0, 0]} maxBarSize={18} isAnimationActive={false} />)}
          </BarChart>
        </ResponsiveContainer>
        {isEmpty && <Stack alignItems="center" justifyContent="center" sx={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
          <Typography variant="body2" color="text.secondary" sx={{ bgcolor: 'rgba(255,255,255,.9)', px: 1.5, py: 0.5, borderRadius: 1 }}>No requests created or decided in this range.</Typography>
        </Stack>}
      </>}
    </Box>
    {buckets && <Box sx={visuallyHidden}><table aria-label={`KYC request trends, ${period}`}>
      <thead><tr><th>Period</th>{series.map((item) => <th key={item.key}>{item.label}</th>)}</tr></thead>
      <tbody>{buckets.map((bucket) => <tr key={bucket.start}><td>{bucketLabel(bucket.start, period, true)}</td>{series.map((item) => <td key={item.key}>{bucket[item.key]}</td>)}</tr>)}</tbody>
    </table></Box>}
  </SectionCard>;
}

const visuallyHidden = { position: 'absolute', width: '1px', height: '1px', p: 0, m: '-1px', overflow: 'hidden', clip: 'rect(0 0 0 0)', whiteSpace: 'nowrap', border: 0 };
