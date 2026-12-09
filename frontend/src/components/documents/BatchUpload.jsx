import { useRef, useState } from 'react';
import { Box, Button, LinearProgress, MenuItem, Stack, TextField, Typography } from '@mui/material';
import { uploadFile } from '../../api';
import Icon from '../Icon';
import { documentLabels, formatBytes } from '../Shared';
import { tokens } from '../../theme';
import { precheck, qualityOf } from './DocumentUploadCard';

// Select several files at once, match each to a requested document type, upload in parallel.
export default function BatchUpload({ categories, pathFor, maxMb = 10, onUploaded }) {
  const input = useRef(null);
  const [rows, setRows] = useState([]);
  const [busy, setBusy] = useState(false);

  function choose(files) {
    const free = [...categories];
    setRows([...files].map((file, index) => ({ key: `${file.name}-${index}-${file.size}`, file, category: free.shift() || '', progress: null,
      error: precheck(file, maxMb), done: false })));
  }
  const update = (key, patch) => setRows((current) => current.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  const duplicates = new Set(rows.map((row) => row.category).filter((value, index, all) => value && all.indexOf(value) !== index));
  const ready = rows.length > 0 && rows.every((row) => row.done || (row.category && !precheck(row.file, maxMb))) && duplicates.size === 0;

  async function uploadAll() {
    setBusy(true);
    let last = null;
    await Promise.all(rows.filter((row) => !row.done).map(async (row) => {
      update(row.key, { progress: 0, error: '' });
      try {
        last = await uploadFile(pathFor(row.category), row.file, { onProgress: (value) => update(row.key, { progress: value }) });
        // The server checks quality on upload; a failed check is reported here and on the document card.
        const quality = qualityOf(last?.documents?.find((item) => item.category === row.category));
        update(row.key, { progress: null, done: true,
          error: quality.failed ? `${quality.wrongType ? 'Not accepted' : 'Failed the quality check'}: ${quality.problems.map((item) => item.message).join(' ')}` : '' });
      } catch (err) { update(row.key, { progress: null, error: err.message }); }
    }));
    setBusy(false);
    if (last) await onUploaded(last);
  }

  return <Box sx={{ p: 2, borderRadius: 2.5, border: `1px dashed ${tokens.borderStrong}`, bgcolor: tokens.surfaceMuted }}>
    <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} alignItems={{ sm: 'center' }} justifyContent="space-between">
      <Box><Typography variant="subtitle2">Upload several files at once</Typography>
        <Typography variant="caption" color="text.secondary">Select multiple files, then choose which document each one is.</Typography></Box>
      <Button variant="outlined" size="small" startIcon={<Icon name="plus" />} onClick={() => input.current?.click()} disabled={busy}>Select files</Button>
    </Stack>
    <input ref={input} type="file" multiple hidden accept=".pdf,.jpg,.jpeg,.png" aria-label="Choose several files"
      onChange={(event) => { choose(event.target.files); event.target.value = ''; }} />
    {rows.length > 0 && <Stack spacing={1.25} sx={{ mt: 2 }}>
      {rows.map((row) => <Stack key={row.key} direction={{ xs: 'column', sm: 'row' }} spacing={1.25} alignItems={{ sm: 'center' }} sx={{ p: 1.25, borderRadius: 2, bgcolor: 'background.paper', border: `1px solid ${tokens.border}` }}>
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography variant="body2" noWrap sx={{ fontWeight: 600 }} title={row.file.name}>{row.file.name}</Typography>
          <Typography variant="caption" color={row.error ? 'error' : row.done ? 'success.main' : 'text.secondary'}>
            {row.error || (row.done ? 'Uploaded' : formatBytes(row.file.size))}</Typography>
          {row.progress !== null && <LinearProgress variant="determinate" value={row.progress} sx={{ mt: 0.5, height: 5, borderRadius: 3 }} aria-label={`Uploading ${row.file.name}`} />}
        </Box>
        <TextField select size="small" label="Document" value={row.category} disabled={row.done || busy} sx={{ minWidth: 190 }}
          error={duplicates.has(row.category)} helperText={duplicates.has(row.category) ? 'Chosen twice' : ' '}
          onChange={(event) => update(row.key, { category: event.target.value })}>
          {categories.map((category) => <MenuItem key={category} value={category}>{documentLabels[category] || category}</MenuItem>)}
        </TextField>
      </Stack>)}
      <Stack direction="row" spacing={1} justifyContent="flex-end">
        <Button onClick={() => setRows([])} disabled={busy}>Clear</Button>
        <Button variant="contained" onClick={uploadAll} disabled={!ready || busy || rows.every((row) => row.done)}>{busy ? 'Uploading…' : 'Upload all'}</Button>
      </Stack>
    </Stack>}
  </Box>;
}
