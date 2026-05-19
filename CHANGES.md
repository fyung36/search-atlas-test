# Changes & Optimizations

A working log of everything shipped in this assessment, grouped by ticket and concern. Behavior-preserving refactors and performance work follow the tickets.

---

## Headline metrics

| Endpoint / surface | Before | After |
|---|---|---|
| `GET /api/domains/{id}/insights/` | ~1500ms (blocking provider call) | **22ms** (cached + status-driven background refresh) |
| `GET /api/domains/{id}/backlinks/` | ~1500ms | **~25ms** |
| `GET /api/pages/{id}/seo-score/` | ~1500ms | **~85ms** (after refactor — see "Refactor" section) |
| `GET /api/stats/` | O(rows) Python loop | **~10ms warm** / 68ms cold (Redis cache) — 1 DB hit/min regardless of QPS |
| `GET /api/domains/` (repeat) | Full serialize every time | **`304 Not Modified`** via `Last-Modified` |
| `GET /api/pages/` | N+1 on `links` field | `prefetch_related('links')` — 2 queries total |
| CSV export | Inline HTTP write blocked browser at scale | **`202 Accepted`** in ms; Celery materializes file |
| CSV export filenames | All `export.csv` (collisions in Downloads) | `crawl-pages-{id}-{stamp}.csv` |
| Search input | Backend call per keystroke | **300ms debounce** |
| Dashboard `setInterval` | Leaked, stacked on remount | SWR-managed |
| Dashboard stats poll | Every 5s indefinitely | Every 60s |
| Exports page poll | Every 2s on full list | Every 3s, focus revalidation off |
| Enrichment polling | Infinite loop on wedged endpoint | Capped at 30 attempts (≈60s) with retry UI |
| Test suite | 5 tests | **15 tests** (700ms total runtime, no real provider sleeps) |

---

## Ticket 1 — Ship Domain Insights properly

**Problem:** 3–5s hang on first load; second visit "magically" fast; "feels broken"; Domains list slow at scale.

### Backend
- **`DomainViewSet.insights` & `.backlinks`** ([views.py](backend/crawl/views.py))
  - Was: synchronous call to `fetch_domain_authority()` (1.5s `time.sleep`) on every request, ignoring the cached `authority_score` already on the model.
  - Now: stale-while-revalidate. Returns cached value + `status: fresh | refreshing | loading`. Stale rows trigger Celery refresh; first-time loads return `loading` and the client polls.
  - Atomic dedup via Redis `cache.add()` (SETNX) with a 60s window — concurrent requests don't pile up duplicate Celery jobs.
- **New Celery tasks** ([tasks.py](backend/crawl/tasks.py))
  - `refresh_domain_authority(domain_id)` / `refresh_domain_backlinks(domain_id)` — move the slow provider calls out of the request path.
- **`stats_view`** rewritten ([views.py](backend/crawl/views.py))
  - Was: `for _ in Page.objects.all(): total += 1` (Python loop, O(rows) memory + CPU).
  - Now: single `.aggregate()` with `Count('id', filter=Q(...))` per status bucket. One SQL roundtrip per metric.
- **`Last-Modified` + `Cache-Control` on `/api/domains/`** ([views.py](backend/crawl/views.py))
  - Conditional GET via `MAX(last_seen_at)` aggregate (uses indexed column). Repeat requests get `304` with empty body.

### Frontend
- **[domains/[id].tsx](frontend/src/pages/domains/[id].tsx)** — replaced bare "Loading…" text with **skeleton cards**. Migrated from `useEffect + useState` to SWR; polls every 2s while `status !== 'fresh'`, shows "Refreshing…" pill over stale values.
- **[pages/index.tsx](frontend/src/pages/index.tsx)** (Dashboard) — killed leaked `setInterval` (no cleanup, stacked on remount). Backlinks card uses the same skeleton + poll treatment.
- **[domains/index.tsx](frontend/src/pages/domains/index.tsx)** — added Prev/Next pagination (URL-driven `?page=N`, survives refresh). `keepPreviousData: true` to avoid empty flash on page swap. `prefetch={false}` on row links to kill Next.js prefetch storm.
- **[types/api.ts](frontend/src/types/api.ts)** — added `RefreshStatus` discriminator.

### Bonus fix (outside ticket scope)
- **[backend/.env](backend/.env)** had `DB_HOST=localhost` + `CELERY_BROKER_URL=redis://localhost:…` — these break container-to-container networking. Changed to `db` / `redis` so `make setup` actually boots.

---

## Ticket 2 — Ship CSV export for filtered Pages

**Problem:** small filters should feel instant; big filters can't hang the browser; back-to-back exports collided in Downloads; some exports "silently did nothing."

### Backend
- **`ExportJobViewSet.create()`** ([views.py](backend/crawl/views.py))
  - Was: inline `HttpResponse('text/csv')` streaming — blocked the request thread; never used the existing `ExportJob` model.
  - Now: validates/whitelists filter keys, creates `ExportJob`, enqueues `build_export.delay(job.id)`, returns **`202 Accepted`** with serialized job.
  - `EXPORT_FILTER_KEYS = {'domain', 'host', 'http_status', 'language', 'search'}` — defense-in-depth against arbitrary ORM kwargs.
- **`build_export` Celery task** hardened ([tasks.py](backend/crawl/tasks.py))
  - Factored out `_filtered_pages_queryset()` so the view and task share filter semantics.
  - `qs.iterator(chunk_size=2000)` — bounded memory on million-row exports.
  - Wrapped in `try/except`: failures persist `{type, message}` to `job.error`. **"Silently did nothing" → visible failed state.**
- **`download` action** ([views.py](backend/crawl/views.py))
  - Was: hardcoded `filename='export.csv'` — collided in user's Downloads.
  - Now: `crawl-pages-{id}-{YYYYMMDD-HHMMSS}.csv`.

### Frontend
- **New hook [useDebouncedValue](frontend/src/hooks/useDebouncedValue.ts)** — 10 lines.
- **[pages/pages/index.tsx](frontend/src/pages/pages/index.tsx)**
  - Search + status inputs now debounce 300ms before triggering fetches. Fixes "search feels weird when you type" — backend was hit every keystroke.
  - Export button kicks off async job; banner polls the job at 1.5s; browser auto-downloads on `completed`; surfaces persisted `error` on failure.
- **[exports/index.tsx](frontend/src/pages/exports/index.tsx)** — auto-refresh only while jobs are in flight (no idle polling). Status pills; failed rows show the persisted error inline.

---

## Ticket 3 — Make the dashboard not feel broken

**Problem:** Backlink widget slow first time, stats sluggish, fan spinning overnight on idle tab, "No results found" before search, stale `page_count` on Domains.

| Papercut | Resolution |
|---|---|
| Backlink Overview slow first time | **Resolved by T1** — SWR + status-driven polling, skeleton during loading |
| Stats tiles sluggish | **Resolved by T1** — `.aggregate()` rewrite |
| Laptop fan overnight | Dashboard stats `refreshInterval` 5s → **60s** (720 → 60 polls/hr); `refreshWhenHidden: false` explicit |
| "No results found" pre-search | Branched empty state — *"No pages match these filters" + Clear filters button* vs *"No pages indexed yet"* |
| "127 pages tracked" stale | `DomainViewSet.queryset` now `.annotate(live_page_count=Count('pages'))`; `_LivePageCountMixin` on serializer prefers live count over denormalized column |

The connecting thread: information arriving slowly, incorrectly, or never. T1 fixed slow; T2 fixed silent failure; T3 closed out wrong (stale count), confusing (empty state), and wasteful (5s poll) cases.

---

## Refactor pass (behavior-preserving)

**Goal:** kill consistency drift between the three enrichment endpoints; eliminate triplicated frontend primitives.

### Backend
- **New [backend/crawl/enrichment.py](backend/crawl/enrichment.py)** — owns `read_or_enqueue()`, `_is_stale()`, `_try_enqueue()`, `_status()`. Application logic moved out of view-action bodies.
- **`PageViewSet.seo_score`** ([views.py](backend/crawl/views.py)) — was still using the old blocking pattern. Now uses `read_or_enqueue` like its siblings. **~1500ms → ~85ms.**
- **New Celery task** `refresh_page_seo_score(page_id)` ([tasks.py](backend/crawl/tasks.py)).
- **`PageViewSet.queryset`** — added `.prefetch_related('links')` to fix the documented N+1 on the Pages list response.

### Frontend
- **New shared primitives**
  - [components/Skeleton.tsx](frontend/src/components/Skeleton.tsx) — was inlined 3 places.
  - [components/RefreshingPill.tsx](frontend/src/components/RefreshingPill.tsx) — was inlined 2 places.
  - [hooks/useEnrichment.ts](frontend/src/hooks/useEnrichment.ts) — was hand-rolled SWR `refreshInterval` in 3 places.
- **[pages/pages/[id].tsx](frontend/src/pages/pages/[id].tsx)** — last `useEffect + useState` data-fetch pattern in the app; migrated to SWR + `useEnrichment` + Skeleton/Pill.
- All three enrichment consumers (`domains/[id]`, `pages/[id]`, dashboard backlinks card) now share the same hook and primitives.

---

## UX additions

- **Pagination on `/pages`** ([pages/pages/index.tsx](frontend/src/pages/pages/index.tsx))
  - URL-driven `?page=N`, mirrors the `/domains` pattern.
  - Auto-resets to page 1 when filters change — prevents the "page 5 of 1 result" trap.
- **"← Back to …" links** on both detail pages
  - [pages/pages/[id].tsx](frontend/src/pages/pages/[id].tsx) → `/pages`
  - [pages/domains/[id].tsx](frontend/src/pages/domains/[id].tsx) → `/domains`
  - Plain `<Link>`, not `router.back()` — `router.back()` breaks when users land via direct URL/refresh.

---

## Performance work (post-tickets)

### Shipped
- **Redis cache on `stats_view`** ([views.py](backend/crawl/views.py))
  - Versioned key `stats:v1`, 60s TTL. Global metric, all users see the same numbers → single cache entry serves all concurrent tabs.
  - **68ms cold → 10ms warm.** At millions of rows the cold cost grows; warm cost stays flat.
- **Exports page polling** ([exports/index.tsx](frontend/src/pages/exports/index.tsx))
  - 2s → 3s, `revalidateOnFocus: false`. ~33% less polling traffic + eliminates piggyback fetches.
- **`useEnrichment` polling cap** ([useEnrichment.ts](frontend/src/hooks/useEnrichment.ts))
  - After 30 failed attempts (≈60s), polling stops, `timedOut` flips, caller renders a *"Couldn't fetch … Try again"* affordance with a `retry()` callback. Same UX applied across all three enrichment consumers.

### Flagged but not shipped (production work)
- **`pg_trgm` + GIN index for Page search** — `title__icontains | url__icontains` is currently a Seq Scan. Catastrophic at millions of rows.
  - Migration sketch:
    ```python
    operations = [
        TrigramExtension(),
        AddIndex(model_name='page', index=GinIndex(name='page_title_trgm', fields=['title'], opclasses=['gin_trgm_ops'])),
        AddIndex(model_name='page', index=GinIndex(name='page_url_trgm',   fields=['url'],   opclasses=['gin_trgm_ops'])),
    ]
    ```
- **`Cache-Control` + `Last-Modified` on detail (`retrieve`) endpoints** — marginal, the data is cheap.
- **`Page.url` indexed at `max_length=2048`** — Postgres btree limit (~2700 bytes per entry); long Unicode URLs can fail to insert.
- **Bare `admin.site.register()`** — admin is functional but useless without `list_display`/`search_fields`/`list_filter`.
- **No-op [frontend/middleware.ts](frontend/middleware.ts)** — costs an extra invocation on matched routes; either implement or delete.
- **`apiFetch` does no runtime shape validation** — a backend rename silently produces `undefined` fields. `zod` candidate.
- **Dedup cache key persists 60s after task failure** — failed enrichment refresh can't be retried for a minute. Clear key on Celery `on_failure`.
- **`refresh_domain_authority` vs `refresh_domain_backlinks`** — ~90% similar. Kept separate intentionally; revisit at the third instance.
- **`CORS_ALLOW_ALL_ORIGINS = True`** — dev only; lock down for prod.
- **`DataTable` has no virtualization** — only matters if `max_page_size=500` is exercised.

---

## Test coverage added

`docker compose exec web python manage.py test crawl` — **15 tests, ~700ms total**, no real provider sleeps.

| Suite | Tests | Covers |
|---|---|---|
| `SeedDataTests` | 3 | Pre-existing fixture sanity |
| `ReadApiTests` | 3 | Pre-existing read API shape |
| `InsightsEndpointTests` | 4 | Cold-start `loading`, fresh skip, stale enqueue, dedup |
| `ExportJobTests` | 3 | 202 + filter whitelist, failure persists error, per-job filenames |
| `DomainPageCountTests` | 1 | Live `page_count` over denormalized column |
| `DomainListConditionalGetTests` | 1 | `Last-Modified` short-circuit returns 304 |

---

## Operational notes

- **Celery doesn't hot-reload tasks.** After editing `tasks.py` (adding `refresh_page_seo_score`), the worker silently rejected unregistered tasks. Always `docker compose restart celery` after touching `tasks.py`, or add `watchmedo auto-restart` in dev.
- **`.env` fix** mentioned in T1 bonus.

---

## File-by-file summary

### Added
- `backend/crawl/enrichment.py`
- `frontend/src/components/Skeleton.tsx`
- `frontend/src/components/RefreshingPill.tsx`
- `frontend/src/hooks/useDebouncedValue.ts`
- `frontend/src/hooks/useEnrichment.ts`
- `CHANGES.md` (this file)

### Modified
- `backend/.env` — container hostnames
- `backend/crawl/views.py` — enrichment helpers, async export, stats cache, `prefetch_related`, conditional GET
- `backend/crawl/tasks.py` — refresh tasks for all three enrichments + hardened `build_export`
- `backend/crawl/serializers.py` — `_LivePageCountMixin`, removed stale N+1 comment
- `backend/crawl/tests.py` — +10 new tests; import path repair
- `frontend/src/types/api.ts` — `RefreshStatus`, `status` field on enrichment payloads
- `frontend/src/pages/index.tsx` — dashboard SWR migration, retry UX
- `frontend/src/pages/domains/index.tsx` — pagination, Skeleton, prefetch tuning
- `frontend/src/pages/domains/[id].tsx` — SWR + hook + back button + retry UX
- `frontend/src/pages/pages/index.tsx` — debounce, async export banner, pagination, smarter empty state
- `frontend/src/pages/pages/[id].tsx` — SWR + hook + back button + retry UX
- `frontend/src/pages/exports/index.tsx` — conditional polling, status pills, error display
