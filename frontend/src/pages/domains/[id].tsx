import Link from 'next/link';
import { useRouter } from 'next/router';
import useSWR from 'swr';
import Layout from '@/components/Layout';
import { Skeleton } from '@/components/Skeleton';
import { RefreshingPill } from '@/components/RefreshingPill';
import { useEnrichment } from '@/hooks/useEnrichment';
import type { Domain, DomainInsights } from '@/types/api';

export default function DomainDetail() {
  const router = useRouter();
  const { id } = router.query;
  const domainKey = typeof id === 'string' ? `/api/domains/${id}/` : null;
  const insightsKey = typeof id === 'string' ? `/api/domains/${id}/insights/` : null;

  const { data: domain } = useSWR<Domain>(domainKey);
  const {
    data: insights,
    error: insightsError,
    timedOut: insightsTimedOut,
    retry: retryInsights,
  } = useEnrichment<DomainInsights>(insightsKey);

  const hasValue = insights?.authority_score != null;
  const isRefreshing = insights?.status === 'refreshing';

  return (
    <Layout>
      <Link
        href="/domains"
        className="inline-flex items-center text-sm text-gray-600 hover:text-gray-900 mb-4"
      >
        <span className="mr-1">←</span> Back to Domains
      </Link>
      {!domain ? (
        <div className="space-y-3">
          <Skeleton className="h-8 w-64" />
          <Skeleton className="h-4 w-40" />
        </div>
      ) : (
        <div className="space-y-6">
          <div>
            <h2 className="text-2xl font-semibold">{domain.host}</h2>
            <div className="text-sm text-gray-500">{domain.page_count} pages tracked</div>
          </div>

          <section className="bg-white rounded-md shadow-sm border border-gray-200 p-6">
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-lg font-semibold">Domain Insights</h3>
              {isRefreshing && <RefreshingPill />}
            </div>

            {insightsError ? (
              <div className="text-red-600 text-sm">{insightsError.message}</div>
            ) : insightsTimedOut && !hasValue ? (
              <div className="text-sm text-gray-600">
                We couldn't fetch the Domain Authority score yet.{' '}
                <button
                  type="button"
                  onClick={retryInsights}
                  className="text-blue-600 hover:underline"
                >
                  Try again
                </button>
              </div>
            ) : !hasValue ? (
              <div>
                <Skeleton className="h-12 w-24 mb-2" />
                <Skeleton className="h-3 w-40 mb-1" />
                <Skeleton className="h-3 w-32" />
              </div>
            ) : (
              <div>
                <div className="text-4xl font-semibold">{insights!.authority_score}</div>
                <div className="text-xs text-gray-500 mt-1">Domain Authority Score</div>
                <div className="text-xs text-gray-400 mt-2">
                  Last updated:{' '}
                  {insights!.fetched_at
                    ? new Date(insights!.fetched_at).toLocaleString()
                    : '—'}
                </div>
              </div>
            )}
          </section>
        </div>
      )}
    </Layout>
  );
}
