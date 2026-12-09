import { useRef, useState } from 'react';
import { Alert, Box, Button, LinearProgress, Stack, Typography } from '@mui/material';
import { uploadFile } from '../../api';
import Icon from '../Icon';
import { DocumentStatusChip, documentLabels, formatBytes, formatDate } from '../Shared';
import { tokens } from '../../theme';

export const ACCEPTED_TYPES = { 'application/pdf': ['.pdf'], 'image/jpeg': ['.jpg', '.jpeg'], 'image/png': ['.png'] };
const ACCEPT_ATTRIBUTE = '.pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png';

// Quick client-side checks for fast feedback; the server re-validates the actual file contents.
export function precheck(file, maxMb) {
  const extension = `.${file.name.split('.').pop().toLowerCase()}`;
  const known = Object.values(ACCEPTED_TYPES).flat();
  if (!known.includes(extension)) return 'Upload a PDF, JPG or PNG file.';
  if (file.size === 0) return 'The file is empty.';
  if (file.size > maxMb * 1024 * 1024) return `Files must be ${maxMb} MB or smaller.`;
  return '';
}

// Upload gate result for the current version: quality (blur, resolution, blank, readability)
// and document type (e.g. an Aadhaar card uploaded as the PAN card). FAILED blocks submission
// until the document is replaced; WARNING is advice only. The server decides; this only displays.
export function qualityOf(document) {
  const quality = document?.current_version?.quality;
  const issues = quality?.issues || [];
  const problems = issues.filter((item) => item.severity === 'FAILED');
  return {
    failed: quality?.status === 'FAILED',
    wrongType: problems.some((item) => item.code === 'WRONG_DOCUMENT_TYPE'),
    // Only image-quality problems get the "failed the quality check" heading; an unidentified
    // document (TYPE_UNCERTAIN) is explained by its own message.
    qualityProblem: problems.some((item) => !['WRONG_DOCUMENT_TYPE', 'TYPE_UNCERTAIN'].includes(item.code)),
    problems,
    tips: issues.filter((item) => item.severity === 'WARNING'),
    confirmed: issues.find((item) => item.code === 'TYPE_CONFIRMED') || null,
  };
}

// Real cards with details on a second side: Aadhaar and Voter ID (address on the back), driving
// licence smart cards, passport (last page: address, parents). The server combines both sides.
export const SECOND_SIDE_LABELS = { AADHAAR_CARD: 'Add back side', VOTER_ID: 'Add back side', DRIVING_LICENCE: 'Add back side', PASSPORT: 'Add last page' };

export default function DocumentUploadCard({ category, document, uploadPath, previewUrl, canUpload, maxMb = 10, onUploaded, onDelete, onOpen, compact = false }) {
  const input = useRef(null);
  const backInput = useRef(null);
  const [progress, setProgress] = useState(null);
  const [error, setError] = useState('');
  const [failedFile, setFailedFile] = useState(null);
  const [dragging, setDragging] = useState(false);
  const current = document?.current_version;
  const label = documentLabels[category] || category;
  const quality = qualityOf(document);

  const secondSide = SECOND_SIDE_LABELS[category];
  const canAddSecondSide = Boolean(canUpload && secondSide && current && current.page_count === 1 && !quality.failed);

  async function send(file, path = uploadPath) {
    const problem = precheck(file, maxMb);
    if (problem) { setError(problem); setFailedFile(null); return; }
    setError(''); setFailedFile(null); setProgress(0);
    try {
      const result = await uploadFile(path, file, { onProgress: setProgress });
      await onUploaded(result);
    } catch (err) {
      setError(err.message);
      // Retrying makes sense for transient failures, not for files the server rejected as invalid.
      if (err.status === 0 || err.status >= 500) setFailedFile(file);
    } finally { setProgress(null); }
  }

  function pick(files) { if (files?.[0]) send(files[0]); }

  return <Box role="group" aria-label={`${label} document`}
    onDragOver={(event) => { if (canUpload) { event.preventDefault(); setDragging(true); } }}
    onDragLeave={() => setDragging(false)}
    onDrop={(event) => { event.preventDefault(); setDragging(false); if (canUpload) pick(event.dataTransfer.files); }}
    sx={{ p: compact ? 1.5 : 2, borderRadius: 2.5, border: `1px ${dragging ? 'dashed' : 'solid'} ${dragging ? tokens.blue : tokens.border}`, bgcolor: dragging ? tokens.blueSoft : 'background.paper', transition: 'all .15s ease' }}>
    <Stack direction="row" spacing={1.75} alignItems="flex-start">
      <Box sx={{ width: 56, height: 56, borderRadius: 2, overflow: 'hidden', flexShrink: 0, bgcolor: tokens.surfaceMuted, border: `1px solid ${tokens.border}`, display: 'grid', placeItems: 'center' }}>
        {current && previewUrl ? <Box component="img" src={previewUrl} alt={`Preview of ${label}`} sx={{ width: '100%', height: '100%', objectFit: 'cover' }} /> :
          <Icon name="documents" sx={{ color: tokens.textSubtle }} />}
      </Box>
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
          <Typography variant="subtitle2" component="h3">{label}</Typography>
          <DocumentStatusChip status={!current ? 'MISSING' : quality.wrongType ? 'WRONG_TYPE' : quality.failed ? 'QUALITY_FAILED' : document.status} />
        </Stack>
        {current ? <Typography variant="caption" color="text.secondary" component="p" noWrap title={current.original_filename}>
          {current.original_filename} · {formatBytes(current.size_bytes)}{current.page_count > 1 ? ` · ${current.page_count} pages` : ''} · {formatDate(current.created_at)}
        </Typography> : <Typography variant="caption" color="text.secondary" component="p">{canUpload ? 'PDF, JPG or PNG up to ' + maxMb + ' MB. Drag a file here or browse.' : 'Not uploaded'}</Typography>}
        {document?.resubmission_note && <Alert severity="warning" sx={{ mt: 1, py: 0 }}>{document.resubmission_note}</Alert>}
        {quality.failed && progress === null && <Alert severity="error" role="alert" sx={{ mt: 1 }}>
          {quality.wrongType ? <>
            {quality.problems.filter((item) => item.code === 'WRONG_DOCUMENT_TYPE').map((item) => <Typography key={item.code} variant="body2" sx={{ fontWeight: 650 }}>{item.message}</Typography>)}
            {canUpload && <Typography variant="body2" sx={{ mt: 0.5 }}>Choose <strong>Replace</strong> to upload the correct document. You can submit once every document passes.</Typography>}
          </> : <>
            {quality.qualityProblem && <Typography variant="body2" sx={{ fontWeight: 650 }}>This document can’t be used because it failed the quality check.</Typography>}
            {quality.problems.map((item) => <Typography key={item.code} variant="body2" sx={{ fontWeight: quality.qualityProblem ? 400 : 650 }}>{item.message}</Typography>)}
            {canUpload && <Typography variant="body2" sx={{ mt: 0.5 }}>Choose <strong>Replace</strong> to upload a clearer copy. You can submit once every document passes.</Typography>}
          </>}
        </Alert>}
        {!quality.failed && quality.confirmed && progress === null && <Typography variant="caption" component="p" role="status"
          sx={{ mt: 0.5, color: tokens.success, display: 'flex', alignItems: 'center', gap: 0.5 }}>
          <Icon name="check" sx={{ fontSize: 15 }} />{quality.confirmed.message}</Typography>}
        {!quality.failed && quality.tips.length > 0 && progress === null && quality.tips.map((item) =>
          <Typography key={item.code} variant="caption" component="p" color="text.secondary"
            sx={{ mt: 0.5, display: 'flex', alignItems: 'flex-start', gap: 0.5 }}>
            <Icon name="info" sx={{ fontSize: 15, mt: '1px', color: tokens.textSubtle, flexShrink: 0 }} />{item.message}
          </Typography>)}
        {progress !== null && <Box sx={{ mt: 1 }}><LinearProgress variant={progress >= 100 ? 'indeterminate' : 'determinate'} value={progress} aria-label={`Uploading ${label}`} sx={{ height: 6, borderRadius: 3 }} />
          <Typography variant="caption" color="text.secondary" role="status">{progress >= 100 ? 'Checking document quality…' : `Uploading… ${progress}%`}</Typography></Box>}
        {error && <Alert severity="error" sx={{ mt: 1, py: 0 }} action={failedFile && <Button color="inherit" size="small" onClick={() => send(failedFile)}>Retry</Button>}>{error}</Alert>}
        {canAddSecondSide && progress === null && <Button size="small" variant="text" startIcon={<Icon name="plus" />} sx={{ mt: 0.5, ml: -0.75 }}
          onClick={() => backInput.current?.click()} aria-label={`${secondSide} of ${label}`}>{secondSide}</Button>}
        {current && current.page_count > 1 && SECOND_SIDE_LABELS[category] && <Typography variant="caption" color="text.secondary" component="p">
          Includes {category === 'PASSPORT' ? 'the data page and last page' : 'front and back'}.</Typography>}
      </Box>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={0.75} sx={{ flexShrink: 0 }}>
        {onOpen && current && <Button size="small" variant="outlined" onClick={onOpen}>Open</Button>}
        {canUpload && <Button size="small" variant={current && !quality.failed ? 'outlined' : 'contained'} color={quality.failed ? 'error' : 'primary'} disabled={progress !== null} onClick={() => input.current?.click()}
          aria-label={`${current ? 'Replace' : 'Upload'} ${label}`}>{current ? 'Replace' : 'Upload'}</Button>}
        {onDelete && current?.can_delete && <Button size="small" color="error" disabled={progress !== null} onClick={onDelete} aria-label={`Remove ${label}`}>Remove</Button>}
      </Stack>
    </Stack>
    <input ref={input} type="file" hidden accept={ACCEPT_ATTRIBUTE} aria-label={`Choose file for ${label}`} onChange={(event) => { pick(event.target.files); event.target.value = ''; }} />
    {secondSide && <input ref={backInput} type="file" hidden accept={ACCEPT_ATTRIBUTE} aria-label={`Choose ${category === 'PASSPORT' ? 'last page' : 'back side'} for ${label}`}
      onChange={(event) => { if (event.target.files?.[0]) send(event.target.files[0], `${uploadPath}/back`); event.target.value = ''; }} />}
  </Box>;
}
