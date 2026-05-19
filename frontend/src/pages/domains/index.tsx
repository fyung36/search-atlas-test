import useSWR from 'swr';
import Link from 'next/link';
import { useRouter } from 'next/router';
import Layout from '@/components/Layout';
import DataTable from '@/components/DataTable';
import { Skeleton } from '@/components/Skeleton';
import type { Paginated, Domain } from '@/types/api';

const PAGE_SIZE = 50;

export default function DomainsList() {
  const router = useRouter();
  const page = Math.max(1, Number(router.query.page) || 1);

  const { data, error, isLoading } = useSWR<Paginated<Domain>>(
    `/api/domains/?page=${page}`,
    {
      // Avoids the empty-flash on Prev/Next while the new page is in flight.
      keepPreviousData: true,
      revalidateOnFocus: false,
    },
  );

  const setPage = (next: number) => {
    router.push(
      { pathname: router.pathname, query: { ...router.query, page: next } },
      undefined,
      { shallow: true },
    );
  };

  const totalPages = data ? Math.max(1, Math.ceil(data.count / PAGE_SIZE)) : 1;

  return (
    <Layout>
      <h2 className="text-xl font-semibold mb-4">Domains</h2>
      {error && <div className="text-red-600">{error.message}</div>}

      {isLoading && !data ? (
        <div className="space-y-2">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="h-10" />
          ))}
        </div>
      ) : data ? (
        <>
          <DataTable
            rowKey={(d) => d.id}
            rows={data.results}
            columns={[
              {
                key: 'host',
                header: 'Host',
                render: (d) => (
                  // prefetch={false} prevents Next.js from fetching the JS bundle
                  // for every row on viewport entry — at 50 rows that's a noticeable
                  // network storm and CPU cost.
                  <Link
                    href={`/domains/${d.id}`}
                    prefetch={false}
                    className="text-blue-600 hover:underline"
                  >
                    {d.host}
                  </Link>
                ),
              },
              { key: 'tld', header: 'TLD', render: (d) => d.tld },
              { key: 'pages', header: 'Pages tracked', render: (d) => d.page_count },
              {
                key: 'first',
                header: 'First seen',
                render: (d) => new Date(d.first_seen_at).toLocaleDateString(),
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
