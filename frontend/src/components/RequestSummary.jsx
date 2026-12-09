import { useEffect, useState } from 'react';
import { Box, Skeleton } from '@mui/material';
import { api } from '../api';
import { ErrorAlert, SummaryCard } from './Shared';

export function useRequestSummary() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setData(null); setError('');
    api('/dashboard/summary', { signal: controller.signal })
      .then(setData)
      .catch((err) => { if (err.name !== 'AbortError') setError(err.message); });
    return () => controller.abort();
  }, [attempt]);
  return { data, error, retry: () => setAttempt((value) => value + 1) };
}

export function SummaryGrid({ data, error, retry, cards }) {
  if (error) return <ErrorAlert error={error} onRetry={retry} />;
  return <Box sx={{ display: 'grid', gridTemplateColumns: { xs: 'repeat(2, minmax(0, 1fr))', lg: `repeat(${cards.length}, minmax(0, 1fr))` }, gap: 2, mb: 3 }}>
    {cards.map(({ key, ...card }) => data ? <SummaryCard key={key} {...card} value={data[key]} /> :
      <Skeleton key={key} variant="rounded" height={118} aria-label={`Loading ${card.label}`} />)}
  </Box>;
}
