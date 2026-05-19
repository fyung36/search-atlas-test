import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/router';
import useSWR from 'swr';
import Layout from '@/components/Layout';
import DataTable from '@/components/DataTable';
import { apiFetch } from '@/lib/api';
import { useDebouncedValue } from '@/hooks/useDebouncedValue';
import { API_URL } from '@/utils/config';
import type { Paginated, PageSummary, ExportJob } from '@/types/api';

const PAGE_SIZE = 50;

function buildQuery(filters: Record<string, string>) {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(filters)) {
    if (v) params.set(k, v);
  }
  const qs = params.toString();
  return qs ? `?${qs}` : '';
}

export default function PagesList() {
  const router = useRouter();
  const page = Math.max(1, Number(router.query.page) || 1);

  // `search` is what the user is typing right now; `debouncedSearch` is what
  // we actually fetch on — keeps the network from firing on every keystroke.
  const [search, setSearch] = useState('');
  const debouncedSearch = useDebouncedValue(search, 300);
  const [httpStatus, setHttpStatus] = useState('');
  const debouncedHttpStatus = useDebouncedValue(httpStatus, 300);

  const filters: Record<string, string> = {};
  if (debouncedSearch) filters.search = debouncedSearch;
  if (debouncedHttpStatus) filters.http_status = debouncedHttpStatus;

  // When filters change, snap back to page 1 — otherwise users get stranded
  // on "page 5 of 1 result." We watch the debounced values, not the raw input,
  // so we only reset when an actual fetch is going to happen.
  useEffect(() => {
    if (page !== 1) {
      router.replace(
        { pathname: router.pathname, query: { ...router.query, page: 1 } },
        undefined,
        { shallow: true },
      );
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedSearch, debouncedHttpStatus]);

  const setPage = (next: number) => {
    router.push(
      { pathname: router.pathname, query: { ...router.query, page: next } },
      undefined,
      { shallow: true },
    );
  };

  const key = `/api/pages/${buildQuery({ ...filters, page: String(page) })}`;
  const { data, isLoading } = useSWR<Paginated<PageSummary>>(key, {
    keepPreviousData: true,
  });

  const totalPages = data ? Math.max(1, Math.ceil(data.count / PAGE_SIZE)) : 1;

  // ---- Export job lifecycle ----
  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [autoDownloaded, setAutoDownloaded] = useState<number | null>(null);

  const jobKey = activeJobId ? `/api/exports/${activeJobId}/` : null;
  const { data: job } = useSWR<ExportJob>(jobKey, {
    // Poll the in-flight job every 1.5s; stop once terminal.
    refreshInterval: (j) =>
      !j || j.status === 'pending' || j.status === 'running' ? 1500 : 0,
    revalidateOnFocus: false,
  });

  // Trigger the browser download once the job flips to completed.
  useEffect(() => {
    if (!job || job.status !== 'completed' || !job.download_url) return;
    if (autoDownloaded === job.id) return;
    setAutoDownloaded(job.id);
    window.location.href = `${API_URL}${job.download_url}`;
  }, [job, autoDownloaded]);

  async function onExport() {
    setExportError(null);
    try {
      const created = await apiFetch<ExportJob>('/api/exports/', {
        method: 'POST',
        body: JSON.stringify({ filter_params: filters }),
      });
      setActiveJobId(created.id);
    } catch (e: unknown) {
      setExportError(e instanceof Error ? e.message : String(e));
    }
  }

  const exporting = job && (job.status === 'pending' || job.status === 'running');

  return (
    <Layout>
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-xl font-semibold">Pages</h2>
        <button
          type="button"
          disabled={!!exporting}
          onClick={onExport}
          className="bg-blue-600 text-white text-sm px-4 py-2 rounded disabled:opacity-50"
        >
          {exporting ? 'Exporting…' : 'Export CSV'}
        </button>
      </div>

      {exportError && (
        <div className="bg-red-50 border border-red-200 text-red-700 p-3 rounded mb-4 text-sm">
          {exportError}
        </div>
      )}

      {job && (
        <ExportStatusBanner job={job} onDismiss={() => setActiveJobId(null)} />
      )}

      <div className="flex gap-3 mb-4">
        <input
          className="border border-gray-300 rounded px-3 py-1.5 flex-1"
          placeholder="Search title or URL"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <input
          className="border border-gray-300 rounded px-3 py-1.5 w-32"
          placeholder="Status"
          value={httpStatus}
          onChange={(e) => setHttpStatus(e.target.value)}
        />
      </div>

      {isLoading && !data ? (
        <div className="text-gray-500">Loading…</div>
      ) : data && data.results.length === 0 ? (
        // Distinguish "no rows matched your filter" from "no data exists yet".
        // The pre-T3 UI showed "No results found" on first paint and customers
        // thought their account was broken.
        Object.keys(filters).length > 0 ? (
          <div className="text-gray-500 py-8 text-center">
            No pages match these filters.{' '}
            <button
              type="button"
              onClick={() => {
                setSearch('');
                setHttpStatus('');
              }}
              className="text-blue-600 hover:underline"
            >
              Clear filters
            </button>
          </div>
        ) : (
          <div className="text-gray-500 py-8 text-center">
            No pages indexed yet — once a crawl completes you'll see them here.
          </div>
        )
      ) : data ? (
        <>
          <DataTable
            rowKey={(p) => p.id}
            rows={data.results}
            columns={[
              {
                key: 'title',
                header: 'Title',
                render: (p) => (
                  <Link href={`/pages/${p.id}`} prefetch={false} className="text-blue-600 hover:underline">
                    {p.title || p.url}
                  </Link>
                ),
              },
              { key: 'host', header: 'Host', render: (p) => p.host },
              { key: 'status', header: 'Status', render: (p) => p.http_status },
              { key: 'lang', header: 'Lang', render: (p) => p.language || '—' },
              {
                key: 'fetched',
                header: 'Fetched',
                render: (p) => new Date(p.fetched_at).toLocaleDateString(),
              },
            ]}
          />
          <div className="flex items-center justify-between mt-4 text-sm">
            <div className="text-gray-600">
              Page {page} of {totalPages} · {data.count} total
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                className="px-3 py-1 border rounded bg-white disabled:opacity-50 disabled:cursor-not-allowed"
                onClick={() => setPage(page - 1)}
                disabled={!data.previous}
              >
                Previous
              </button>
              <button
                type="button"
                className="px-3 py-1 border rounded bg-white disabled:opacity-50 disabled:cursor-not-allowed"
                onClick={() => setPage(page + 1)}
                disabled={!data.next}
              >
                Next
              </button>
            </div>
          </div>
        </>
      ) : null}
    </Layout>
  );
}

function ExportStatusBanner({
  job,
  onDismiss,
}: {
  job: ExportJob;
  onDismiss: () => void;
}) {
  if (job.status === 'failed') {
    const reason =
      job.error && typeof job.error === 'object' && 'message' in job.error
        ? String((job.error as { message: unknown }).message)
        : 'Unknown error';
    return (
      <div className="bg-red-50 border border-red-200 text-red-700 p-3 rounded mb-4 text-sm flex items-center justify-between">
        <span>Export #{job.id} failed: {reason}</span>
        <button onClick={onDismiss} className="text-red-700 hover:underline ml-4">Dismiss</button>
      </div>
    );
  }

  if (job.status === 'completed') {
    return (
      <div className="bg-green-50 border border-green-200 text-green-800 p-3 rounded mb-4 text-sm flex items-center justify-between">
        <span>
          Export #{job.id} ready · {job.row_count?.toLocaleString() ?? '—'} rows · download started.
          {job.download_url && (
            <>
              {' '}
              <a className="underline" href={`${API_URL}${job.download_url}`}>
                Download again
              </a>
            </>
          )}
        </span>
        <button onClick={onDismiss} className="text-green-800 hover:underline ml-4">Dismiss</button>
      </div>
    );
  }

  return (
    <div className="bg-blue-50 border border-blue-200 text-blue-800 p-3 rounded mb-4 text-sm flex items-center gap-3">
      <span className="inline-block h-3 w-3 rounded-full bg-blue-500 animate-pulse" />
      <span>
        Export #{job.id} {job.status === 'pending' ? 'queued' : 'building'}… you can keep working; we'll start the download when it's ready.
      </span>
    </div>
  );
}
