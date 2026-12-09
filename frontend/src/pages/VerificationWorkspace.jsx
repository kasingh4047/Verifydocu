import { useCallback, useEffect, useState } from 'react';
import {
  Alert, Box, Button, Paper, Skeleton, Stack, Tab, Table, TableBody, TableCell, TableHead, TableRow, Tabs, Typography,
} from '@mui/material';
import { Link, useOutletContext, useParams } from 'react-router-dom';
import { api } from '../api';
import Icon from '../components/Icon';
import { DocumentPreview, DocumentReviewPanel } from '../components/documents/DocumentViewer';
import WorkflowActions from '../components/requests/WorkflowActions';
import ReviewDecisionPanel from '../components/review/ReviewDecisionPanel';
import { CheckCounts, CheckList, CheckStatusChip, jobStateLabels } from '../components/verification/CheckList';
import { DocumentStatusChip, documentLabels, ErrorAlert, formatDate, isStaff, Loading, PriorityChip, StatusChip } from '../components/Shared';
import useApiResource from '../hooks/useApiResource';
import usePolling from '../hooks/usePolling';
import { getDocument } from '../services/documents';
import { getExtractedText, getVerification, rerunVerification } from '../services/verification';
import { tokens } from '../theme';

function FieldComparison({ rows }) {
  if (!rows.length) return <Typography variant="body2" color="text.secondary">No fields have been extracted for comparison.</Typography>;
  return <Box sx={{ overflowX: 'auto' }}>
    <Table size="small" aria-label="Field comparison" sx={{ minWidth: 520 }}>
      <TableHead><TableRow><TableCell>Field</TableCell><TableCell>On document</TableCell><TableCell>Customer declared</TableCell><TableCell>Bank record</TableCell><TableCell>Result</TableCell></TableRow></TableHead>
      <TableBody>{rows.map((row) => <TableRow key={row.field} sx={row.mismatch ? { bgcolor: tokens.dangerSoft } : undefined} data-mismatch={row.mismatch || undefined}>
        <TableCell sx={{ fontWeight: 600 }}>{row.label}</TableCell>
        <TableCell><Typography variant="body2" sx={{ fontWeight: 600 }}>{row.document_value || <Box component="span" sx={{ color: 'text.secondary', fontWeight: 400 }}>Not found</Box>}</Typography>
          {row.document_confidence != null && <Typography variant="caption" color="text.secondary">{Math.round(row.document_confidence * 100)}% · {row.method}</Typography>}</TableCell>
        <TableCell>{row.declared_value || '—'}</TableCell>
        <TableCell>{row.bank_value || '—'}</TableCell>
        <TableCell>{row.status ? <CheckStatusChip status={row.status} /> : '—'}</TableCell>
      </TableRow>)}</TableBody>
    </Table>
    <Typography variant="caption" color="text.secondary" component="p" sx={{ mt: 1 }}>Highlighted rows have a mismatch. Values are extracted automatically and may be misread; compare with the document image.</Typography>
  </Box>;
}

function ExtractedText({ document }) {
  const [text, setText] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => { setText(null); setError(''); }, [document.document_id, document.version_id]);
  if (!document.extraction?.has_text) return <Typography variant="body2" color="text.secondary">No text was extracted from this document.</Typography>;
  return <Stack spacing={1.25}>
    <Typography variant="body2" color="text.secondary">{document.extraction.engine} · {document.extraction.word_count} words{document.extraction.engine !== 'pdf-text' && document.extraction.mean_confidence != null ? ` · mean OCR confidence ${Math.round(document.extraction.mean_confidence * 100)}%` : ''}. Aadhaar numbers are masked. Viewing is audited.</Typography>
    <ErrorAlert error={error} />
    {text === null ? <Button variant="outlined" size="small" sx={{ alignSelf: 'flex-start' }} onClick={() => getExtractedText(document.document_id).then((value) => setText(value.text)).catch((err) => setError(err.message))}>Show extracted text</Button> :
      <Box component="pre" aria-label="Extracted text" sx={{ m: 0, p: 1.5, maxHeight: 420, overflow: 'auto', borderRadius: 2, bgcolor: tokens.surfaceMuted, fontSize: 12.5, whiteSpace: 'pre-wrap', fontFamily: 'ui-monospace, SFMono-Regular, Consolas, monospace' }}>{text}</Box>}
  </Stack>;
}

function History({ history, documents }) {
  const names = Object.fromEntries(documents.map((item) => [item.document_id, documentLabels[item.category]]));
  return <Stack component="ol" spacing={1} sx={{ p: 0, m: 0, listStyle: 'none' }}>
    {history.map((job) => <Box component="li" key={job.id} sx={{ p: 1.25, borderRadius: 2, border: `1px solid ${tokens.border}` }}>
      <Stack direction="row" justifyContent="space-between" spacing={1}>
        <Typography variant="body2" sx={{ fontWeight: 600 }}>{names[job.document_id] || 'Document'}</Typography>
        <Typography variant="caption" sx={{ fontWeight: 650, color: job.status === 'FAILED' ? tokens.danger : 'text.secondary' }}>{job.status}</Typography>
      </Stack>
      <Typography variant="caption" color="text.secondary" component="p">
        Requested {formatDate(job.created_at)} by {job.triggered_by_type.toLowerCase()}{job.finished_at ? ` · finished ${formatDate(job.finished_at)}` : ''}{job.attempts > 1 ? ` · ${job.attempts} attempts` : ''}
      </Typography>
      {job.error && <Typography variant="caption" color="error">{job.error}</Typography>}
    </Box>)}
  </Stack>;
}

export default function VerificationWorkspace() {
  const { user } = useOutletContext();
  const { id } = useParams();
  const path = `/kyc-requests/${encodeURIComponent(id)}`;
  const request = useApiResource((signal) => api(path, { signal }), [path]);
  const verification = useApiResource((signal) => getVerification(id, signal), [id]);
  const [active, setActive] = useState(0);
  const [tab, setTab] = useState(user.role === 'BANK_REVIEWER' ? 'review' : 'checks');
  const [error, setError] = useState('');
  const documents = verification.data?.documents || [];
  const current = documents[Math.min(active, Math.max(documents.length - 1, 0))];
  const detail = useApiResource((signal) => (current ? getDocument(current.document_id, signal) : Promise.resolve(null)), [current?.document_id, current?.document_status]);
  const running = verification.data && ['QUEUED', 'RUNNING'].includes(verification.data.state);
  const refreshAll = useCallback(() => { verification.retry(); request.retry(); }, [verification, request]);
  usePolling(running, refreshAll);

  if (request.error || verification.error) return <ErrorAlert error={request.error || verification.error} onRetry={refreshAll} />;
  if (!request.data || !verification.data) return <Loading />;
  const record = request.data;
  const data = verification.data;
  const version = detail.data?.versions.find((item) => item.id === current?.version_id);

  async function transition(status, reason) {
    setError('');
    try { await api(`${path}/status`, { method: 'POST', body: JSON.stringify({ status, reason, version: record.version }) }); refreshAll(); }
    catch (err) { setError(err.message); }
  }
  async function rerun() {
    setError('');
    try { await rerunVerification(id); verification.retry(); } catch (err) { setError(err.message); }
  }

  return <Stack spacing={2}>
    <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} justifyContent="space-between" alignItems={{ md: 'center' }}>
      <Box sx={{ minWidth: 0 }}>
        <Button component={Link} to={`/bank/requests/${id}`} size="small" startIcon={<Icon name="left" sx={{ fontSize: 16 }} />} sx={{ ml: -1, mb: 0.5 }}>Back to request</Button>
        <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
          <Typography variant="h4" component="h1">Verification workspace</Typography>
          <StatusChip status={record.status} /><PriorityChip priority={record.priority} />
        </Stack>
        <Typography variant="body2" color="text.secondary">{record.reference} · {record.customer_name} · checks {jobStateLabels[data.state].toLowerCase()}</Typography>
      </Box>
      <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap alignItems="center">
        {data.can_rerun && !running && <Button variant="outlined" onClick={rerun} startIcon={<Icon name="history" sx={{ fontSize: 16 }} />}>Re-run checks</Button>}
        {/* Reviewer decisions live in the Review tab, where the approval policy is shown. */}
        <WorkflowActions record={record} onTransition={transition} exclude={['APPROVED', 'REJECTED', 'CORRECTION_REQUIRED']} />
      </Stack>
    </Stack>
    <Alert severity="info" icon={<Icon name="shield" />}>Automated results help you review; they are not proof of identity and never approve or reject on their own. Face verification is disabled.</Alert>
    <ErrorAlert error={error} />
    {running && <Alert severity="info">Checks are {data.state.toLowerCase()}. Results will appear automatically.</Alert>}
    <CheckCounts counts={data.counts} />

    {documents.length === 0 ? <Paper variant="outlined" sx={{ p: 4, textAlign: 'center' }}><Typography color="text.secondary">No documents have been submitted yet.</Typography></Paper> :
      <Paper variant="outlined" sx={{ overflow: 'hidden' }}>
        <Tabs value={Math.min(active, documents.length - 1)} onChange={(_, value) => setActive(value)} variant="scrollable" aria-label="Documents"
          sx={{ px: 1.5, borderBottom: `1px solid ${tokens.border}`, '& .MuiTab-root': { textTransform: 'none', fontWeight: 600, minHeight: 52 } }}>
          {documents.map((item) => <Tab key={item.document_id} label={<Stack direction="row" spacing={1} alignItems="center"><span>{documentLabels[item.category]}</span><DocumentStatusChip status={item.document_status} /></Stack>} />)}
        </Tabs>
        <Box sx={{ display: 'flex', flexDirection: { xs: 'column', lg: 'row' }, minHeight: { lg: 680 } }}>
          <Box sx={{ flex: '1 1 55%', minWidth: 0, display: 'flex', minHeight: { xs: 460, lg: 'auto' } }}>
            {detail.data && version && detail.data.can_view ? <DocumentPreview documentId={current.document_id} version={version} /> :
              <Box sx={{ flex: 1, display: 'grid', placeItems: 'center', bgcolor: tokens.surfaceMuted, p: 3 }}>
                {detail.data && !detail.data.can_view ? <Typography color="text.secondary">Your role cannot view document images.</Typography> : <Skeleton variant="rounded" width="80%" height={400} />}
              </Box>}
          </Box>
          <Box component="aside" aria-label="Verification details" sx={{ flex: '1 1 45%', minWidth: 0, borderLeft: { lg: `1px solid ${tokens.border}` }, display: 'flex', flexDirection: 'column' }}>
            <Tabs value={tab} onChange={(_, value) => setTab(value)} variant="scrollable" aria-label="Verification sections"
              sx={{ px: 1.5, borderBottom: `1px solid ${tokens.border}`, '& .MuiTab-root': { textTransform: 'none', fontWeight: 600 } }}>
              <Tab value="review" label="Review" /><Tab value="checks" label="Checks" /><Tab value="fields" label="Fields" /><Tab value="text" label="Text" /><Tab value="document" label="Document" /><Tab value="history" label="History" />
            </Tabs>
            <Box sx={{ p: 2.25, overflowY: 'auto', maxHeight: { lg: 760 } }}>
              {tab === 'checks' && <Stack spacing={2.5}>
                {current.job?.status === 'FAILED' && <Alert severity="warning">Automated processing failed for this document. Review it manually.</Alert>}
                {!current.job && <Typography variant="body2" color="text.secondary">This version has not been processed yet.</Typography>}
                <CheckList results={current.results} summarizeIssues />
                {data.request_checks.length > 0 && <Box><Typography variant="subtitle2" sx={{ mb: 1 }}>Application-level checks</Typography><CheckList results={data.request_checks} /></Box>}
              </Stack>}
              {tab === 'fields' && (data.values_visible ? <FieldComparison rows={current.comparison} /> : <Typography variant="body2" color="text.secondary">Your role cannot view extracted personal data.</Typography>)}
              {tab === 'text' && (data.values_visible ? <ExtractedText document={current} /> : <Typography variant="body2" color="text.secondary">Your role cannot view extracted text.</Typography>)}
              {tab === 'review' && <ReviewDecisionPanel record={record} onDecided={async () => refreshAll()}
                canDecide={user.role === 'BANK_REVIEWER' && record.assigned_reviewer_id === user.id}
                canComment={isStaff(user) || record.assigned_reviewer_id === user.id} />}
              {tab === 'document' && (detail.data ? <DocumentReviewPanel document={detail.data} onChanged={async () => { detail.retry(); verification.retry(); }} /> : <Loading />)}
              {tab === 'history' && <History history={data.history} documents={documents} />}
            </Box>
          </Box>
        </Box>
      </Paper>}
    {user.role === 'AUDITOR' && <Typography variant="caption" color="text.secondary">Read-only view for auditors.</Typography>}
  </Stack>;
}
