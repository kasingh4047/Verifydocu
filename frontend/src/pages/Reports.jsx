import { useState } from 'react';
import {
  Alert, Box, Button, ListItemText, Menu, MenuItem, Paper, Stack, TableBody, TableCell, TableHead, TableRow, TextField, Typography,
} from '@mui/material';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { useOutletContext } from 'react-router-dom';
import { queryString } from '../api';
import Icon from '../components/Icon';
import {
  DataTable, documentLabels, ErrorAlert, FilterToolbar, KpiCard, LoadingSkeleton, MeterList, PageHeading, priorities, priorityLabels,
  SectionCard, statusLabel, statuses, statusStyles,
} from '../components/Shared';
import useApiResource from '../hooks/useApiResource';
import { api } from '../api';
import { tokens } from '../theme';

const isoDaysAgo = (days) => new Date(Date.now() - days * 86_400_000).toISOString().slice(0, 10);
const SERIES = [['created', 'Created', tokens.chart[0]], ['approved', 'Approved', tokens.chart[1]], ['rejected', 'Rejected', tokens.chart[2]]];
const EXPORTS = [['summary', 'csv', 'Summary (CSV)'], ['summary', 'xlsx', 'Summary (Excel)'], ['summary', 'pdf', 'Summary report (PDF)'],
  ['requests', 'csv', 'Applications (CSV)'], ['requests', 'xlsx', 'Applications (Excel)'], ['requests', 'pdf', 'Applications (PDF, up to 1,000)'],
  ['audit', 'csv', 'Audit log (CSV)'], ['audit', 'xlsx', 'Audit log (Excel)']];

function hours(value) {
  if (value == null) return '—';
  if (value < 1) return `${Math.max(1, Math.round(value * 60))} min`;
  return value < 48 ? `${value} h` : `${(value / 24).toFixed(1)} d`;
}

function ChartTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  return <Paper sx={{ px: 1.5, py: 1, borderRadius: 2, boxShadow: tokens.shadowRaised }}>
    <Typography variant="caption" sx={{ fontWeight: 650 }}>{label}</Typography>
    {SERIES.map(([key, name, color]) => <Stack key={key} direction="row" spacing={2} justifyContent="space-between">
      <Stack direction="row" spacing={0.75} alignItems="center"><Box sx={{ width: 8, height: 8, borderRadius: '2px', bgcolor: color }} /><Typography variant="caption" color="text.secondary">{name}</Typography></Stack>
      <Typography variant="caption" sx={{ fontWeight: 650 }}>{payload.find((item) => item.dataKey === key)?.value ?? 0}</Typography>
    </Stack>)}
  </Paper>;
}

function ProcessingTile({ label, stats, help }) {
  return <Paper variant="outlined" sx={{ p: 2 }}>
    <Typography variant="body2" color="text.secondary" sx={{ fontWeight: 600 }}>{label}</Typography>
    <Typography variant="h5" component="p" sx={{ mt: 0.5, fontVariantNumeric: 'tabular-nums' }}>{hours(stats.average_hours)}</Typography>
    <Typography variant="caption" color="text.secondary">{stats.count ? `Median ${hours(stats.median_hours)} · 90th pct ${hours(stats.p90_hours)} · ${stats.count} ${stats.count === 1 ? 'case' : 'cases'}` : help}</Typography>
  </Paper>;
}

export default function Reports() {
  const { user } = useOutletContext();
  const initial = { date_from: isoDaysAgo(29), date_to: isoDaysAgo(0), status: '', priority: '' };
  const [draft, setDraft] = useState(initial);
  const [filters, setFilters] = useState(initial);
  const [menu, setMenu] = useState(null);
  const report = useApiResource((signal) => api(`/reports?${queryString(filters)}`, { signal }), [filters]);
  if (!['BANK_ADMIN', 'KYC_EXECUTIVE', 'AUDITOR'].includes(user.role)) return <Alert severity="warning">Reports are available to administrators, executives and auditors.</Alert>;
  const data = report.data;
  const change = (key) => (event) => setDraft({ ...draft, [key]: event.target.value });
  const exportUrl = (dataset, format) => `/api/reports/export?${queryString({ ...filters, dataset, format })}`;
  const exportOptions = EXPORTS.filter(([dataset]) => dataset !== 'audit' || ['BANK_ADMIN', 'AUDITOR'].includes(user.role));

  return <>
    <PageHeading title="Reports and analytics" description="All figures are calculated from your bank's records for the selected period (UTC)."
      action={data?.export.allowed && <>
        <Button variant="contained" startIcon={<Icon name="download" />} onClick={(event) => setMenu(event.currentTarget)} aria-haspopup="menu">Export</Button>
        <Menu anchorEl={menu} open={Boolean(menu)} onClose={() => setMenu(null)}>
          {exportOptions.map(([dataset, format, label]) => <MenuItem key={`${dataset}-${format}`} component="a" href={exportUrl(dataset, format)} download onClick={() => setMenu(null)}>
            <ListItemText primary={label} /></MenuItem>)}
        </Menu>
      </>} />
    <Paper variant="outlined" sx={{ mb: 2.5, overflow: 'hidden' }}>
      <FilterToolbar component="form" onSubmit={(event) => { event.preventDefault(); setFilters({ ...draft }); }} sx={{ flexWrap: 'wrap', rowGap: 1.5 }}>
        <TextField size="small" type="date" label="From" value={draft.date_from} onChange={change('date_from')} slotProps={{ inputLabel: { shrink: true } }} />
        <TextField size="small" type="date" label="To" value={draft.date_to} onChange={change('date_to')} slotProps={{ inputLabel: { shrink: true } }} />
        <TextField select size="small" label="Status" value={draft.status} onChange={change('status')} sx={{ minWidth: 190 }}>
          <MenuItem value="">All statuses</MenuItem>{statuses.map((value) => <MenuItem key={value} value={value}>{statusLabel(value)}</MenuItem>)}
        </TextField>
        <TextField select size="small" label="Priority" value={draft.priority} onChange={change('priority')} sx={{ minWidth: 140 }}>
          <MenuItem value="">All priorities</MenuItem>{priorities.map((value) => <MenuItem key={value} value={value}>{priorityLabels[value]}</MenuItem>)}
        </TextField>
        <Button type="submit" variant="contained">Apply</Button>
        <Stack direction="row" spacing={0.5}>{[['7 days', 6], ['30 days', 29], ['90 days', 89], ['1 year', 364]].map(([label, days]) =>
          <Button key={label} size="small" color="inherit" sx={{ color: 'text.secondary' }} onClick={() => { const next = { ...draft, date_from: isoDaysAgo(days), date_to: isoDaysAgo(0) }; setDraft(next); setFilters(next); }}>{label}</Button>)}</Stack>
      </FilterToolbar>
    </Paper>
    <ErrorAlert error={report.error} onRetry={report.retry} />
    {!data && !report.error && <LoadingSkeleton rows={8} />}
    {data && <Stack spacing={2.5}>
      {data.export.allowed && data.export.masked && <Typography variant="caption" color="text.secondary">Exports mask customer names and mobile numbers. Every export is recorded in the audit log.</Typography>}
      <Box component="section" aria-label="Report summary" sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: 'repeat(2, minmax(0, 1fr))', md: 'repeat(3, minmax(0, 1fr))', lg: 'repeat(6, minmax(0, 1fr))' } }}>
        <KpiCard label="Applications" value={data.summary.total} icon="requests" hint="Created in period" />
        <KpiCard label="Open" value={data.summary.open} icon="clock" tone="amber" hint="Not yet decided" />
        <KpiCard label="Approved" value={data.summary.approved} icon="check" tone="green" />
        <KpiCard label="Rejected" value={data.summary.rejected} icon="reject" tone="red" />
        <KpiCard label="Failed verification" value={data.summary.failed_verification} icon="verify" tone="purple" hint={`${data.summary.flagged_verification} with warnings`} />
        <KpiCard label="Approval rate" value={data.summary.approval_rate == null ? undefined : `${data.summary.approval_rate}%`} unavailable={data.summary.approval_rate == null ? 'No decisions yet' : undefined}
          icon="percent" tone="teal" hint={`${data.summary.decisions} decisions · ${data.summary.overrides} overrides`} />
      </Box>
      <Box sx={{ display: 'grid', gap: 2.5, gridTemplateColumns: { xs: 'minmax(0, 1fr)', lg: 'minmax(0, 2fr) minmax(0, 1fr)' } }}>
        <SectionCard title={`Applications by ${data.range.granularity}`} titleId="report-trend-title" description="Created, and decided as approved or rejected.">
          <Stack direction="row" spacing={2.5} sx={{ mb: 1.5 }}>{SERIES.map(([key, name, color]) => <Stack key={key} direction="row" spacing={0.75} alignItems="center">
            <Box sx={{ width: 10, height: 10, borderRadius: '3px', bgcolor: color }} /><Typography variant="body2" color="text.secondary">{name}</Typography></Stack>)}</Stack>
          <Box sx={{ height: 260 }}><ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.trend} margin={{ top: 4, right: 4, left: -18, bottom: 0 }} barGap={2}>
              <CartesianGrid vertical={false} stroke={tokens.border} />
              <XAxis dataKey="period" tickLine={false} axisLine={{ stroke: tokens.border }} tick={{ fill: tokens.textMuted, fontSize: 11 }} minTickGap={16} />
              <YAxis allowDecimals={false} tickLine={false} axisLine={false} tick={{ fill: tokens.textMuted, fontSize: 11 }} width={44} />
              <Tooltip cursor={{ fill: 'rgba(100,116,139,.08)' }} content={<ChartTooltip />} />
              {SERIES.map(([key, name, color]) => <Bar key={key} dataKey={key} name={name} fill={color} radius={[4, 4, 0, 0]} maxBarSize={16} isAnimationActive={false} />)}
            </BarChart>
          </ResponsiveContainer></Box>
        </SectionCard>
        <SectionCard title="Status breakdown" titleId="report-status-title">
          <MeterList label="Applications by status" total={data.summary.total} rows={Object.entries(data.by_status).sort((a, b) => b[1] - a[1])
            .map(([key, value]) => ({ key, label: statusLabel(key), value, color: (statusStyles[key] || statusStyles.DRAFT)[1] }))} />
          {!data.summary.total && <Typography variant="body2" color="text.secondary">No applications in this period.</Typography>}
        </SectionCard>
      </Box>
      <SectionCard title="Processing time" titleId="processing-title" description="Measured from the audit trail for applications created in the period.">
        <Box sx={{ display: 'grid', gap: 2, gridTemplateColumns: { xs: '1fr', md: 'repeat(3, minmax(0, 1fr))' } }}>
          <ProcessingTile label="Creation to decision" stats={data.processing.creation_to_decision} help="No decisions yet" />
          <ProcessingTile label="Submission to ready for review" stats={data.processing.submission_to_review_ready} help="No completed automated checks" />
          <ProcessingTile label="Reviewer time" stats={data.processing.review_time} help="No review decisions yet" />
        </Box>
      </SectionCard>
      <Box sx={{ display: 'grid', gap: 2.5, gridTemplateColumns: { xs: 'minmax(0, 1fr)', lg: 'repeat(2, minmax(0, 1fr))' } }}>
        <SectionCard title="Document results" titleId="documents-report-title" padded={false}>
          {data.documents.length === 0 ? <Typography sx={{ p: 2.5 }} variant="body2" color="text.secondary">No documents in this period.</Typography> :
            <DataTable size="small" minWidth={520} aria-label="Document results"><TableHead><TableRow><TableCell>Document</TableCell><TableCell align="right">Total</TableCell><TableCell align="right">Accepted</TableCell><TableCell align="right">Rejected</TableCell><TableCell align="right">Resubmit</TableCell><TableCell align="right">Failed</TableCell></TableRow></TableHead>
              <TableBody>{data.documents.map((row) => <TableRow key={row.category}><TableCell>{documentLabels[row.category] || row.category}</TableCell>
                <TableCell align="right">{row.total || 0}</TableCell><TableCell align="right">{row.ACCEPTED || 0}</TableCell><TableCell align="right">{row.REJECTED || 0}</TableCell>
                <TableCell align="right">{row.RESUBMISSION_REQUIRED || 0}</TableCell><TableCell align="right">{row.VERIFICATION_FAILED || 0}</TableCell></TableRow>)}</TableBody></DataTable>}
        </SectionCard>
        <SectionCard title="Checks with issues" titleId="checks-report-title" description="Applications affected by each automated check." padded={false}>
          {data.checks.length === 0 ? <Typography sx={{ p: 2.5 }} variant="body2" color="text.secondary">No failed or flagged checks in this period.</Typography> :
            <DataTable size="small" minWidth={460} aria-label="Checks with issues"><TableHead><TableRow><TableCell>Check</TableCell><TableCell align="right">Failed</TableCell><TableCell align="right">Manual review</TableCell><TableCell align="right">Warning</TableCell></TableRow></TableHead>
              <TableBody>{data.checks.map((row) => <TableRow key={row.check_name}><TableCell>{row.check_name}</TableCell><TableCell align="right" sx={{ color: row.failed ? tokens.danger : undefined, fontWeight: row.failed ? 650 : 400 }}>{row.failed}</TableCell>
                <TableCell align="right">{row.manual_review}</TableCell><TableCell align="right">{row.warning}</TableCell></TableRow>)}</TableBody></DataTable>}
        </SectionCard>
      </Box>
      <SectionCard title="Reviewer productivity" titleId="reviewers-title" description="Decisions recorded on applications created in the period, and current open assignments." padded={false}>
        {data.reviewers.length === 0 ? <Typography sx={{ p: 2.5 }} variant="body2" color="text.secondary">No reviewer activity in this period.</Typography> :
          <DataTable size="small" minWidth={720} aria-label="Reviewer productivity"><TableHead><TableRow><TableCell>Reviewer</TableCell><TableCell align="right">Decisions</TableCell><TableCell align="right">Approved</TableCell><TableCell align="right">Rejected</TableCell><TableCell align="right">Corrections</TableCell><TableCell align="right">Overrides</TableCell><TableCell align="right">Avg review time</TableCell><TableCell align="right">Open assigned</TableCell></TableRow></TableHead>
            <TableBody>{data.reviewers.map((row) => <TableRow key={row.reviewer}><TableCell sx={{ fontWeight: 600 }}>{row.reviewer}</TableCell><TableCell align="right">{row.decisions}</TableCell>
              <TableCell align="right">{row.approved}</TableCell><TableCell align="right">{row.rejected}</TableCell><TableCell align="right">{row.corrections}</TableCell>
              <TableCell align="right">{row.overrides}</TableCell><TableCell align="right">{hours(row.average_review_hours)}</TableCell><TableCell align="right">{row.open_assigned}</TableCell></TableRow>)}</TableBody></DataTable>}
      </SectionCard>
    </Stack>}
  </>;
}
