import { useCallback, useEffect, useRef, useState } from 'react';
import useSWR, { SWRResponse } from 'swr';
import type { RefreshStatus } from '@/types/api';

interface WithStatus {
  status: RefreshStatus;
}

interface UseEnrichmentOptions {
  pollIntervalMs?: number;
  maxAttempts?: number;
}

export interface UseEnrichmentResult<T> extends SWRResponse<T> {
  /** True once polling has been capped — the value never became fresh. */
  timedOut: boolean;
  /** Reset the attempt counter and force a fresh fetch. */
  retry: () => void;
}

/**
 * SWR wrapper for enrichment endpoints (`/insights`, `/backlinks`, `/seo-score`).
 *
 * Polls while the backend reports the value as `loading` or `refreshing`, and
 * stops automatically once status flips to `fresh`. To protect against a wedged
 * worker or a stuck provider, polling is capped at `maxAttempts` (default 30,
 * i.e. ~60s at the 2s default interval). When the cap trips, `timedOut`
 * becomes true so the caller can render a retry affordance instead of an
 * eternal skeleton.
 */
export function useEnrichment<T extends WithStatus>(
  key: string | null,
  options: UseEnrichmentOptions = {},
): UseEnrichmentResult<T> {
  const { pollIntervalMs = 2000, maxAttempts = 30 } = options;
  const attemptsRef = useRef(0);
  const [timedOut, setTimedOut] = useState(false);

  const swr = useSWR<T>(key, {
    refreshInterval: (latest) =>
      !timedOut && latest && latest.status !== 'fresh' ? pollIntervalMs : 0,
    revalidateOnFocus: false,
  });

  // Count attempts; flip `timedOut` once we exceed the cap. Reset when the
  // value finally becomes fresh so a stale-then-fresh cycle works correctly.
  useEffect(() => {
    if (!swr.data) return;
    if (swr.data.status === 'fresh') {
      attemptsRef.current = 0;
      if (timedOut) setTimedOut(false);
      return;
    }
    attemptsRef.current += 1;
    if (attemptsRef.current >= maxAttempts) {
      setTimedOut(true);
    }
  }, [swr.data, maxAttempts, timedOut]);

  // Navigating to a different resource resets the budget.
  useEffect(() => {
    attemptsRef.current = 0;
    setTimedOut(false);
  }, [key]);

  const retry = useCallback(() => {
    attemptsRef.current = 0;
    setTimedOut(false);
    swr.mutate();
  }, [swr]);

  return { ...swr, timedOut, retry };
}
