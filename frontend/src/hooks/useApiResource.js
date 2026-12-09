import { useEffect, useState } from 'react';

// Loads a resource with abort-on-unmount, an explicit error state and a retry.
// `load(signal)` must return a promise; pass `deps` that should trigger a reload.
export default function useApiResource(load, deps = []) {
  const [state, setState] = useState({ data: null, error: '', loading: true });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setState((previous) => ({ data: previous.data, error: '', loading: true }));
    load(controller.signal)
      .then((data) => { if (!controller.signal.aborted) setState({ data, error: '', loading: false }); })
      .catch((err) => { if (err.name !== 'AbortError') setState({ data: null, error: err.message, loading: false }); });
    return () => controller.abort();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, attempt]);
  return { ...state, retry: () => setAttempt((value) => value + 1) };
}
