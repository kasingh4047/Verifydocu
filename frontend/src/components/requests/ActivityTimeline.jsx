import { Box, Stack, Typography } from '@mui/material';
import Icon from '../Icon';
import { documentLabels, documentStatusLabels, EmptyState, formatDate, humanize, priorityLabels, SectionCard, statusLabel } from '../Shared';
import { tokens } from '../../theme';

const fieldLabels = { required_documents: 'documents', due_date: 'due date', remarks: 'remarks', priority: 'priority' };

// Turn an audit event into a readable sentence. Unknown actions fall back to a humanized name.
function describe(event, names) {
  const name = (id) => names[id] || 'a team member';
  const details = event.details || {};
  switch (event.action) {
    case 'REQUEST_CREATED': return ['Request created', 'plus', 'blue'];
    case 'STATUS_CHANGED': return [`${statusLabel(event.from_status)} → ${statusLabel(event.to_status)}`, 'arrow', 'violet'];
    case 'REQUEST_CANCELLED': return ['Request cancelled', 'reject', 'slate'];
    case 'REQUEST_UPDATED': return [`Details updated${details.fields?.length ? ` (${details.fields.map((field) => fieldLabels[field] || field).join(', ')})` : ''}`, 'requests', 'slate'];
    case 'REVIEWER_ASSIGNED': return [event.to_reviewer_id ? `Reviewer assigned${details.automatic ? ' automatically' : ''}: ${name(event.to_reviewer_id)}` : 'Reviewer unassigned', 'users', 'blue'];
    case 'EXECUTIVE_ASSIGNED': return [details.to_executive_id ? `Executive assigned: ${name(details.to_executive_id)}` : 'Executive unassigned', 'users', 'blue'];
    case 'PRIORITY_CHANGED': return [`Priority ${priorityLabels[details.from] || details.from} → ${priorityLabels[details.to] || details.to}`, 'trend', 'amber'];
    case 'ONBOARDING_LINK_ISSUED': return [`Onboarding link issued${details.replaced_previous ? ' (previous link revoked)' : ''}`, 'shield', 'teal'];
    case 'ONBOARDING_LINK_REVOKED': return ['Onboarding link revoked', 'shield', 'red'];
    case 'PORTAL_ACCESSED': return ['Customer opened the onboarding link', 'users', 'teal'];
    case 'APPLICANT_DETAILS_SAVED': return ['Customer saved their details', 'requests', 'teal'];
    case 'CONSENT_RECORDED': return ['Customer consent recorded', 'check', 'green'];
    case 'DOCUMENT_UPLOADED': return details.quality === 'FAILED'
      ? [`${documentLabels[details.category] || 'Document'} uploaded (version ${details.version}): ${(details.quality_issues || []).includes('WRONG_DOCUMENT_TYPE') ? 'wrong document type'
        : (details.quality_issues || []).includes('TYPE_UNCERTAIN') ? 'document could not be identified' : 'failed the quality check'}, customer asked to replace it`, 'documents', 'red']
      : [`${documentLabels[details.category] || 'Document'} uploaded (version ${details.version})`, 'documents', 'teal'];
    case 'DOCUMENT_QUALITY_ASSESSED': return [`Quality check on an earlier upload (version ${details.version}): ${details.quality === 'FAILED' ? 'failed' : 'passed'}`, 'verify', details.quality === 'FAILED' ? 'red' : 'teal'];
    case 'SUBMISSION_BLOCKED': return [`Submission blocked: ${(details.documents || []).map((key) => documentLabels[key] || key).join(', ')} failed the quality check`, 'shield', 'amber'];
    case 'DOCUMENT_STATUS_CHANGED': return [`Document ${documentStatusLabels[event.from_status] || ''} → ${documentStatusLabels[event.to_status] || event.to_status} (version ${details.version})`, 'verify', 'violet'];
    case 'DOCUMENT_COMMENTED': return ['Comment added to a document', 'review', 'slate'];
    case 'DOCUMENT_DOWNLOADED': return [`Document downloaded (version ${details.version})`, 'download', 'amber'];
    case 'VERIFICATION_COMPLETED': return [event.entity_type === 'DOCUMENT' ? `Automated checks completed (version ${details.version})` : 'Automated verification completed', 'verify', 'teal'];
    case 'VERIFICATION_FAILED': return ['Automated checks could not complete; manual review needed', 'reject', 'red'];
    case 'VERIFICATION_REQUESTED': return ['Checks re-run requested', 'history', 'slate'];
    case 'DOCUMENT_TEXT_VIEWED': return ['Extracted text viewed', 'requests', 'slate'];
    case 'REVIEW_DECISION': return [`Review decision: ${statusLabel(details.decision)}${details.override ? ' with documented override' : ''}`, details.override ? 'shield' : 'check', details.override ? 'amber' : 'green'];
    case 'REVIEW_COMMENT_ADDED': return ['Internal comment added', 'review', 'slate'];
    case 'DOCUMENT_DELETED': return [details.reason === 'replaced_after_quality_failure'
      ? `Unusable upload removed after the customer replaced it (version ${details.version})`
      : `Unsubmitted document removed (version ${details.version})`, 'reject', 'red'];
    default: return [humanize(event.action), 'history', 'slate'];
  }
}

const tones = {
  blue: [tokens.blueSoft, tokens.blue], violet: [tokens.violetSoft, tokens.violet], slate: [tokens.neutralSoft, tokens.neutral],
  teal: [tokens.tealSoft, tokens.tealStrong], red: [tokens.dangerSoft, tokens.danger], amber: [tokens.warningSoft, tokens.warning],
  green: [tokens.successSoft, tokens.success],
};

export default function ActivityTimeline({ events, names = {} }) {
  return <SectionCard title="Activity timeline" titleId="timeline-title" description="Every change to this request, oldest first (UTC).">
    {events.length === 0 ? <EmptyState title="No activity yet" description="Changes to this request will appear here." icon="history" /> :
      <Box component="ol" sx={{ listStyle: 'none', m: 0, p: 0 }} aria-label="Request activity">
        {events.map((event, index) => {
          const [text, icon, tone] = describe(event, names);
          const [background, color] = tones[tone];
          return <Stack component="li" key={event.id || index} direction="row" spacing={1.5} sx={{ position: 'relative', pb: index === events.length - 1 ? 0 : 2.25 }}>
            {index < events.length - 1 && <Box aria-hidden="true" sx={{ position: 'absolute', left: 13, top: 30, bottom: 2, width: '1.5px', bgcolor: tokens.border }} />}
            <Box sx={{ width: 28, height: 28, borderRadius: '50%', bgcolor: background, color, display: 'grid', placeItems: 'center', flexShrink: 0 }}><Icon name={icon} sx={{ fontSize: 15 }} /></Box>
            <Box sx={{ minWidth: 0, pt: 0.25 }}>
              <Typography variant="body2" sx={{ fontWeight: 600 }}>{text}</Typography>
              {event.details?.reason && <Typography variant="body2" color="text.secondary" sx={{ mt: 0.25, pl: 1.25, borderLeft: `2px solid ${tokens.border}` }}>“{event.details.reason}”</Typography>}
              <Typography variant="caption" color="text.secondary">{event.actor_name || 'Unknown actor'} · {formatDate(event.created_at)}</Typography>
            </Box>
          </Stack>;
        })}
      </Box>}
  </SectionCard>;
}
