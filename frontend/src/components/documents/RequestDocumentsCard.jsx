import { useState } from 'react';
import { Stack, Typography } from '@mui/material';
import useApiResource from '../../hooks/useApiResource';
import { listDocuments, previewUrl, staffUploadPath } from '../../services/documents';
import { ErrorAlert, LoadingSkeleton, SectionCard } from '../Shared';
import DocumentUploadCard from './DocumentUploadCard';
import DocumentViewer from './DocumentViewer';

const STAFF_UPLOAD_STATUSES = ['INITIATED', 'AWAITING_DOCUMENTS', 'CORRECTION_REQUIRED'];

export default function RequestDocumentsCard({ record, staff, maxMb, onChanged }) {
  const documents = useApiResource((signal) => listDocuments(record.id, signal), [record.id, record.version]);
  const [openId, setOpenId] = useState(null);
  const byCategory = Object.fromEntries((documents.data || []).map((item) => [item.category, item]));
  const uploaded = (documents.data || []).filter((item) => item.current_version).length;
  const canUpload = staff && STAFF_UPLOAD_STATUSES.includes(record.status);
  const refresh = async () => { documents.retry(); await onChanged?.(); };

  return <SectionCard title="Documents" titleId="documents-title"
    description={`${uploaded} of ${record.required_documents.length} requested documents uploaded.${canUpload ? ' You can upload on the customer’s behalf.' : ''}`}>
    <ErrorAlert error={documents.error} onRetry={documents.retry} />
    {!documents.data && !documents.error ? <LoadingSkeleton rows={2} /> : <Stack spacing={1.25}>
      {record.required_documents.map((category) => {
        const item = byCategory[category];
        return <DocumentUploadCard key={category} category={category} document={item} compact maxMb={maxMb} canUpload={canUpload}
          uploadPath={staffUploadPath(record.id, category)} onUploaded={refresh}
          previewUrl={item?.current_version && item.can_view ? previewUrl(item.id, item.current_version.id) : null}
          onOpen={item ? () => setOpenId(item.id) : undefined} />;
      })}
      {documents.data && !uploaded && <Typography variant="body2" color="text.secondary">Documents uploaded by the customer through the onboarding link will appear here.</Typography>}
    </Stack>}
    {openId && <DocumentViewer documentId={openId} open onClose={() => setOpenId(null)} onChanged={refresh} />}
  </SectionCard>;
}
