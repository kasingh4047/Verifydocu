import { useEffect, useState } from 'react';
import {
  Alert, Box, Button, Dialog, Divider, IconButton, MenuItem, Skeleton, Stack, TextField, Tooltip, Typography,
} from '@mui/material';
import Icon from '../Icon';
import { DetailGrid, DetailItem, DocumentStatusChip, documentLabels, documentStatusLabels, ErrorAlert, formatBytes, formatDate } from '../Shared';
import useApiResource from '../../hooks/useApiResource';
import { commentOnDocument, decideDocument, downloadUrl, getDocument, previewUrl } from '../../services/documents';
import { tokens } from '../../theme';

const ZOOM_STEPS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];
const decisionCopy = {
  ACCEPTED: { label: 'Accept', color: 'success' },
  RESUBMISSION_REQUIRED: { label: 'Request resubmission', color: 'warning', comment: 'Message to the customer', help: 'Shown to the customer in the portal. Explain what to fix.' },
  REJECTED: { label: 'Reject', color: 'error', comment: 'Rejection reason', help: 'Internal only; not shown to the customer.' },
};

function ToolbarButton({ title, icon, onClick, disabled, rotate }) {
  return <Tooltip title={title}><span><IconButton aria-label={title} onClick={onClick} disabled={disabled} size="small" sx={{ color: '#E2E8F0', '&.Mui-disabled': { color: 'rgba(226,232,240,.35)' } }}>
    <Icon name={icon} sx={{ fontSize: 18, transform: rotate ? `rotate(${rotate}deg)` : undefined }} />
  </IconButton></span></Tooltip>;
}

export function DocumentPreview({ documentId, version }) {
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(2);
  const [rotation, setRotation] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => { setPage(1); setRotation(0); setZoom(2); }, [version.id]);
  useEffect(() => { setLoaded(false); setFailed(false); }, [version.id, page]);
  const scale = ZOOM_STEPS[zoom];
  const sideways = rotation % 180 !== 0;
  return <Box sx={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', bgcolor: '#0F1B2D' }}>
    <Stack direction="row" alignItems="center" spacing={0.5} sx={{ px: 1.5, py: 0.75, borderBottom: '1px solid rgba(255,255,255,.08)', color: '#E2E8F0' }} aria-label="Viewer controls">
      <ToolbarButton title="Zoom out" icon="minus" onClick={() => setZoom((value) => Math.max(0, value - 1))} disabled={zoom === 0} />
      <Typography variant="caption" sx={{ minWidth: 44, textAlign: 'center', fontVariantNumeric: 'tabular-nums' }} aria-live="polite">{Math.round(scale * 100)}%</Typography>
      <ToolbarButton title="Zoom in" icon="plus" onClick={() => setZoom((value) => Math.min(ZOOM_STEPS.length - 1, value + 1))} disabled={zoom === ZOOM_STEPS.length - 1} />
      <ToolbarButton title="Fit to width" icon="fit" onClick={() => setZoom(2)} />
      <ToolbarButton title="Rotate" icon="rotate" onClick={() => setRotation((value) => (value + 90) % 360)} />
      <Box sx={{ flex: 1 }} />
      {version.page_count > 1 && <>
        <ToolbarButton title="Previous page" icon="left" onClick={() => setPage((value) => value - 1)} disabled={page === 1} />
        <Typography variant="caption" sx={{ fontVariantNumeric: 'tabular-nums' }}>Page {page} of {version.page_count}</Typography>
        <ToolbarButton title="Next page" icon="right" onClick={() => setPage((value) => value + 1)} disabled={page === version.page_count} />
      </>}
    </Stack>
    <Box sx={{ flex: 1, overflow: 'auto', p: 3, display: 'grid', placeItems: 'center' }} tabIndex={0} aria-label="Document preview area">
      {version.deleted ? <Typography color="#94A3B8">This version was deleted and is no longer stored.</Typography> : failed ?
        <Alert severity="error">The preview could not be loaded.</Alert> : <>
          {!loaded && <Skeleton variant="rectangular" width={420} height={560} sx={{ bgcolor: 'rgba(255,255,255,.06)' }} />}
          <Box sx={{ width: `${(sideways ? 70 : 100) * scale}%`, maxWidth: 'none', transform: `rotate(${rotation}deg)`, transition: 'transform .2s ease', display: loaded ? 'block' : 'none', my: sideways ? `${15 * scale}%` : 0 }}>
            <Box component="img" src={previewUrl(documentId, version.id, page)} alt={`Page ${page} of version ${version.version_number}`} onLoad={() => setLoaded(true)} onError={() => setFailed(true)}
              sx={{ width: '100%', display: 'block', bgcolor: '#fff', boxShadow: '0 12px 40px rgba(0,0,0,.45)', borderRadius: 1 }} draggable={false} />
          </Box>
        </>}
    </Box>
  </Box>;
}


// Reviewer decision and comment thread for one document. Shared by the viewer and the workspace.
export function DocumentReviewPanel({ document, onChanged }) {
  const [decision, setDecision] = useState(null);
  const [comment, setComment] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function act(promise) {
    setBusy(true); setError('');
    try { await promise(); await onChanged?.(); return true; }
    catch (err) { setError(err.message); return false; } finally { setBusy(false); }
  }
  async function decide() {
    if (decisionCopy[decision].comment && !comment.trim()) { setError('A comment is required for this decision.'); return; }
    if (await act(() => decideDocument(document.id, { status: decision, comment: comment.trim() || null, version: document.version }))) { setDecision(null); setComment(''); }
  }
  async function addNote() {
    if (!note.trim()) return;
    if (await act(() => commentOnDocument(document.id, note.trim()))) setNote('');
  }
  return <Stack spacing={2.5}>
    <ErrorAlert error={error} />
          {document.allowed_decisions.length > 0 && <Box>
            <Divider sx={{ mb: 2 }} />
            <Typography variant="subtitle2" sx={{ mb: 1 }}>Review decision</Typography>
            <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
              {['ACCEPTED', 'RESUBMISSION_REQUIRED', 'REJECTED'].filter((value) => document.allowed_decisions.includes(value)).map((value) =>
                <Button key={value} size="small" variant={decision === value ? 'contained' : 'outlined'} color={decisionCopy[value].color} onClick={() => { setDecision(value); setError(''); }}>{decisionCopy[value].label}</Button>)}
            </Stack>
            {decision && <Stack spacing={1.25} sx={{ mt: 1.5 }}>
              {decisionCopy[decision].comment && <TextField multiline minRows={3} size="small" label={decisionCopy[decision].comment} value={comment} onChange={(event) => setComment(event.target.value)} inputProps={{ maxLength: 1000 }} required helperText={decisionCopy[decision].help} />}
              <Stack direction="row" spacing={1} justifyContent="flex-end">
                <Button size="small" onClick={() => { setDecision(null); setComment(''); }} disabled={busy}>Cancel</Button>
                <Button size="small" variant="contained" onClick={decide} disabled={busy}>Confirm: {documentStatusLabels[decision]}</Button>
              </Stack>
            </Stack>}
          </Box>}

          <Box>
            <Divider sx={{ mb: 2 }} />
            <Typography variant="subtitle2" sx={{ mb: 1 }}>Comments and decisions</Typography>
            {document.comments.length === 0 ? <Typography variant="body2" color="text.secondary">No comments yet.</Typography> :
              <Stack spacing={1.25} component="ol" sx={{ listStyle: 'none', p: 0, m: 0 }}>
                {document.comments.map((item) => <Box component="li" key={item.id} sx={{ p: 1.25, borderRadius: 2, bgcolor: item.kind === 'DECISION' ? tokens.warningSoft : tokens.surfaceMuted }}>
                  {item.kind === 'DECISION' && <Typography variant="caption" sx={{ fontWeight: 650, display: 'block' }}>{documentStatusLabels[item.status]} · version {item.version_number}</Typography>}
                  <Typography variant="body2">{item.body}</Typography>
                  <Typography variant="caption" color="text.secondary">{item.author_name || 'Team member'} · {formatDate(item.created_at)}</Typography>
                </Box>)}
              </Stack>}
            {document.can_view && <Stack direction="row" spacing={1} sx={{ mt: 1.5 }}>
              <TextField size="small" fullWidth label="Add an internal comment" value={note} onChange={(event) => setNote(event.target.value)} inputProps={{ maxLength: 1000 }} />
              <Button variant="outlined" onClick={addNote} disabled={busy || !note.trim()}>Add</Button>
            </Stack>}
          </Box>
  </Stack>;
}

export default function DocumentViewer({ documentId, open, onClose, onChanged }) {
  const resource = useApiResource((signal) => (documentId ? getDocument(documentId, signal) : Promise.resolve(null)), [documentId]);
  const [versionId, setVersionId] = useState('');
  const document = resource.data;
  useEffect(() => { if (document) setVersionId(document.current_version?.id || document.versions[0]?.id || ''); }, [document?.id, document?.current_version?.id]);
  const version = document?.versions.find((item) => item.id === versionId);

  return <Dialog fullScreen open={open} onClose={onClose} aria-labelledby="viewer-title">
    <Stack direction="row" alignItems="center" spacing={1.5} sx={{ px: 2.5, minHeight: 60, borderBottom: `1px solid ${tokens.border}` }}>
      <IconButton aria-label="Close viewer" onClick={onClose} edge="start"><Icon name="close" /></IconButton>
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography id="viewer-title" variant="h6" component="h2" noWrap>{document ? documentLabels[document.category] : 'Document'}</Typography>
        {document && <Typography variant="caption" color="text.secondary">{document.request_reference}</Typography>}
      </Box>
      {document && <DocumentStatusChip status={document.status} />}
      {document?.can_download && version && !version.deleted && <Button variant="outlined" size="small" component="a" href={downloadUrl(document.id, version.id)} startIcon={<Icon name="download" />}>Download</Button>}
    </Stack>
    {resource.error && <Box sx={{ p: 3 }}><ErrorAlert error={resource.error} onRetry={resource.retry} /></Box>}
    {!document && !resource.error && <Box sx={{ p: 3 }}><Skeleton variant="rounded" height={400} /></Box>}
    {document && <Box sx={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: { xs: 'column', md: 'row' } }}>
      {version && document.can_view ? <DocumentPreview documentId={document.id} version={version} /> :
        <Box sx={{ flex: 1, display: 'grid', placeItems: 'center', bgcolor: tokens.surfaceMuted, p: 4 }}>
          <Typography color="text.secondary">{document.can_view ? 'No file uploaded yet.' : 'Your role can see document details but not the document itself.'}</Typography>
        </Box>}
      <Box component="aside" aria-label="Document details" sx={{ width: { md: 380 }, flexShrink: 0, borderLeft: { md: `1px solid ${tokens.border}` }, overflowY: 'auto', p: 2.5 }}>
        <Stack spacing={2.5}>
          {document.versions.length > 0 && <TextField select size="small" label="Version" value={versionId} onChange={(event) => setVersionId(event.target.value)}>
            {document.versions.map((item) => <MenuItem key={item.id} value={item.id}>
              Version {item.version_number}{item.id === document.current_version?.id ? ' (current)' : ''}{item.deleted ? ' (deleted)' : ''}
            </MenuItem>)}
          </TextField>}
          {version && <DetailGrid>
            <DetailItem label="File name">{version.original_filename}</DetailItem>
            <DetailItem label="Type">{version.content_type === 'application/pdf' ? 'PDF' : version.content_type === 'image/png' ? 'PNG image' : 'JPEG image'}</DetailItem>
            <DetailItem label="Size">{formatBytes(version.size_bytes)}</DetailItem>
            <DetailItem label={version.content_type === 'application/pdf' ? 'Pages' : 'Dimensions'}>{version.content_type === 'application/pdf' ? version.page_count : `${version.width} × ${version.height}px`}</DetailItem>
            <DetailItem label="Uploaded by">{version.uploaded_by_type === 'CUSTOMER' ? 'Customer' : version.uploaded_by_name || 'Staff'}</DetailItem>
            <DetailItem label="Uploaded (UTC)">{formatDate(version.created_at)}</DetailItem>
            <DetailItem label="Submitted (UTC)">{version.submitted_at ? formatDate(version.submitted_at) : 'Not submitted'}</DetailItem>
          </DetailGrid>}

          <DocumentReviewPanel document={document} onChanged={async () => { resource.retry(); await onChanged?.(); }} />
        </Stack>
      </Box>
    </Box>}
  </Dialog>;
}
