import { useEffect, useState } from 'react';
import useSWR from 'swr';
import Link from 'next/link';
import Layout from '@/components/Layout';
import { Skeleton } from '@/components/Skeleton';
import { RefreshingPill } from '@/components/RefreshingPill';
import { useEnrichment } from '@/hooks/useEnrichment';
import type { Stats, Paginated, Domain, DomainBacklinks } from '@/types/api';

function Kpi({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="bg-white rounded-md shadow-sm p-5 border border-gray-200">
      <div className="text-xs uppercase tracking-wide text-gray-500">{label}</div>
      <div className="text-3xl font-semibold mt-2">{value}</div>
    </div>
  );
}

export default function Home() {
  // KPIs are snapshot data, not realtime — 60s keeps the dashboard "live enough"
  // without an open tab burning CPU at 12 polls/min. refreshWhenHidden=false is
  // the SWR default; declared here so the intent is obvious.
  const { data: stats, error: statsError } = useSWR<Stats>('/api/stats/', {
    refreshInterval: 60_000,
    refreshWhenHidden: false,
  });
  const { data: domainsResp } = useSWR<Paginated<Domain>>('/api/domains/');
  const domains = domainsResp?.results ?? [];

  const [selectedId, setSelectedId] = useState<number | null>(null);
  useEffect(() => {
    if (selectedId === null && domains.length) setSelectedId(domains[0].id);
  }, [domains, selectedId]);

  const selectedDomain = domains.find((d) => d.id === selectedId) ?? null;
  const backlinksKey = selectedId ? `/api/domains/${selectedId}/backlinks/` : null;
  const {
    data: backlinks,
    timedOut: backlinksTimedOut,
    retry: retryBacklinks,
  } = useEnrichment<DomainBacklinks>(backlinksKey);

  const backlinksReady = backlinks?.backlink_count != null;
  const isRefreshing = backlinks?.status === 'refreshing';

  return (
    <Layout>
      <div className="space-y-8">
        {statsError && (
          <div className="bg-red-50 border border-red-200 text-red-700 p-3 rounded">
            Stats failed to load: {statsError.message}
          </div>
        )}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <Kpi label="Domains tracked" value={stats?.total_domains ?? '—'} />
          <Kpi label="Pages indexed" value={stats?.total_pages ?? '—'} />
          <Kpi label="Backlinks" value={stats?.total_backlinks ?? '—'} />
          <Kpi label="4xx / 5xx" value={stats ? `${stats.pages_4xx} / ${stats.pages_5xx}` : '—'} />
        </div>

        <section className="bg-white rounded-md shadow-sm border border-gray-200 p-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-xl font-semibold">Backlink Overview</h2>
            {domains.length > 0 && (
              <div className="flex items-center gap-2">
                {isRefreshing && <RefreshingPill />}
                <select
                  className="border border-gray-300 rounded px-2 py-1 text-sm"
                  value={selectedId ?? ''}
                  onChange={(e) => setSelectedId(Number(e.target.value))}
                >
                  {domains.map((d) => (
                    <option key={d.id} value={d.id}>{d.host}</option>
                  ))}
                </select>
              </div>
            )}
          </div>

          {!selectedDomain ? (
            <div className="text-gray-500">Pick a domain</div>
          ) : backlinksTimedOut && !backlinksReady ? (
            <div className="text-sm text-gray-600">
              We couldn't fetch backlinks for this domain yet.{' '}
              <button
                type="button"
                onClick={retryBacklinks}
                className="text-blue-600 hover:underline"
              >
                Try again
              </button>
            </div>
          ) : !backlinksReady ? (
            <div>
              <Skeleton className="h-12 w-32 mb-2" />
              <Skeleton className="h-4 w-48" />
            </div>
          ) : (
            <div>
              <div className="text-4xl font-semibold">{backlinks!.backlink_count!.toLocaleString()}</div>
              <div className="text-xs text-gray-500 mt-1">
                inbound links to {selectedDomain.host}
              </div>
              <Link
                href={`/domains/${selectedDomain.id}`}
                className="text-blue-600 hover:underline text-sm mt-3 inline-block"
              >
                Open domain →
              </Link>
            </div>
          )}
        </section>
      </div>
    </Layout>
  );
}
