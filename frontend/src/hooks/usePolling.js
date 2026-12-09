import { useEffect } from 'react';

// Re-run `refresh` every `intervalMs` while `active` is true (e.g. while jobs are queued or running).
export default function usePolling(active, refresh, intervalMs = 2500) {
  useEffect(() => {
    if (!active) return undefined;
    const timer = setInterval(refresh, intervalMs);
    return () => clearInterval(timer);
  }, [active, refresh, intervalMs]);
}
