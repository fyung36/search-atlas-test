"""Stale-while-revalidate helpers for the enrichment endpoints.

Domain Authority, backlink counts, and page-level SEO scores all share the
same shape: a cached value + a `_fetched_at` timestamp on the model, refreshed
out-of-band by a Celery task. This module owns the read-or-enqueue logic so
the view actions stay one-liners and the policy lives in one place.
"""
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Callable, Optional

from django.core.cache import cache
from django.utils import timezone

# After this much time the cached value is considered stale and a background
# refresh is scheduled. Domain Authority and backlink counts move slowly
# upstream; 24h sits comfortably inside provider freshness expectations.
ENRICHMENT_TTL = timedelta(hours=24)

# Atomic dedup window for refresh enqueues. If a refresh was scheduled within
# this many seconds, additional callers skip enqueueing and instead observe
# the in-flight refresh by polling.
ENQUEUE_DEDUP_SECONDS = 60


@dataclass
class EnrichmentSnapshot:
    value: Any
    fetched_at: Any
    status: str  # 'fresh' | 'refreshing' | 'loading'


def _is_stale(fetched_at) -> bool:
    return fetched_at is None or (timezone.now() - fetched_at) > ENRICHMENT_TTL


def _try_enqueue(dedup_key: str) -> bool:
    """Atomic dedup via Redis SETNX. True if we won the race and should enqueue."""
    return cache.add(f'refresh:{dedup_key}', 1, timeout=ENQUEUE_DEDUP_SECONDS)


def _status(value, refreshing: bool) -> str:
    """fresh = serve from cache; refreshing = stale value shown, worker in flight;
    loading = no cached value yet, client should poll."""
    if value is None:
        return 'loading'
    return 'refreshing' if refreshing else 'fresh'


def read_or_enqueue(
    *,
    value: Any,
    fetched_at: Optional[Any],
    dedup_key: str,
    enqueue: Callable[[], None],
) -> EnrichmentSnapshot:
    """Return the cached value with a freshness status; schedule a refresh if stale.

    The caller passes a no-arg `enqueue` callable rather than the task and its
    args so this helper stays decoupled from any specific Celery signature.
    """
    refreshing = False
    if _is_stale(fetched_at):
        if _try_enqueue(dedup_key):
            enqueue()
        # Either we just enqueued, or another caller did within the dedup window.
        # Either way the client sees the same "stale value + worker in flight"
        # state and will poll until the value becomes fresh.
        refreshing = True
    return EnrichmentSnapshot(value=value, fetched_at=fetched_at, status=_status(value, refreshing))
