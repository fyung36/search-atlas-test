import Link from 'next/link';
import { useRouter } from 'next/router';
import useSWR from 'swr';
import Layout from '@/components/Layout';
import { Skeleton } from '@/components/Skeleton';
import { RefreshingPill } from '@/components/RefreshingPill';
import { useEnrichment } from '@/hooks/useEnrichment';
import type { PageDetail, PageSeoScore } from '@/types/api';

export default function PageDetailView() {
  const router = useRouter();
  const { id } = router.query;
  const detailKey = typeof id === 'string' ? `/api/pages/${id}/` : null;
  const seoKey = typeof id === 'string' ? `/api/pages/${id}/seo-score/` : null;

  const { data: page } = useSWR<PageDetail>(detailKey);
  const { data: seo, error: seoError, timedOut: seoTimedOut, retry: retrySeo } =
    useEnrichment<PageSeoScore>(seoKey);

  const hasSeo = seo?.seo_score != null;
  const isRefreshing = seo?.status === 'refreshing';

  return (
    <Layout>
      <Link
        href="/pages"
        className="inline-flex items-center text-sm text-gray-600 hover:text-gray-900 mb-4"
      >
        <span className="mr-1">←</span> Back to Pages
      </Link>
      {!page ? (
        <div className="space-y-3">
          <Skeleton className="h-8 w-96" />
          <Skeleton className="h-4 w-64" />
        </div>
      ) : (
        <div className="space-y-6">
          <div>
            <h2 className="text-2xl font-semibold">{page.title || page.url}</h2>
            <div className="text-sm text-gray-500 break-all">{page.url}</div>
            <div className="text-xs text-gray-500 mt-1">
              {page.host} · {page.http_status} · {page.language || 'unknown language'}
            </div>
          </div>

          <section className="bg-white rounded-md shadow-sm border border-gray-200 p-6">
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-lg font-semibold">SEO Score</h3>
              {isRefreshing && <RefreshingPill />}
            </div>

            {seoError ? (
              <div className="text-red-600 text-sm">{seoError.message}</div>
            ) : seoTimedOut && !hasSeo ? (
              <div className="text-sm text-gray-600">
                We couldn't fetch the SEO score yet.{' '}
                <button
                  type="button"
                  onClick={retrySeo}
                  className="text-blue-600 hover:underline"
                >
                  Try again
                </button>
              </div>
            ) : !hasSeo ? (
              <div>
                <Skeleton className="h-12 w-24 mb-2" />
                <Skeleton className="h-3 w-40 mb-1" />
                <Skeleton className="h-3 w-32" />
              </div>
            ) : (
              <div>
                <div className="text-4xl font-semibold">{seo!.seo_score}</div>
                <div className="text-xs text-gray-500 mt-1">out of 100</div>
                <div className="text-xs text-gray-400 mt-2">
                  Last updated:{' '}
                  {seo!.fetched_at ? new Date(seo!.fetched_at).toLocaleString() : '—'}
                </div>
              </div>
            )}
          </section>

          {page.description && (
            <section className="bg-white rounded-md shadow-sm border border-gray-200 p-6">
              <h3 className="text-lg font-semibold mb-2">Description</h3>
              <p className="text-sm text-gray-700">{page.description}</p>
            </section>
          )}
        </div>
      )}
    </Layout>
  );
}
