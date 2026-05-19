import useSWR from 'swr';
import Layout from '@/components/Layout';
import DataTable from '@/components/DataTable';
import { API_URL } from '@/utils/config';
import type { Paginated, ExportJob } from '@/types/api';

const STATUS_CLASSES: Record<ExportJob['status'], string> = {
  pending: 'bg-gray-100 text-gray-700',
  running: 'bg-blue-100 text-blue-800',
  completed: 'bg-green-100 text-green-800',
  failed: 'bg-red-100 text-red-800',
};

export default function ExportsList() {
  const { data, isLoading } = useSWR<Paginated<ExportJob>>('/api/exports/', {
    // Only poll while a job is still in flight. 3s gives near-realtime feel
    // without re-fetching the entire paginated list every 2s just to learn
    // one row changed. (For truly scale-y job lists this should be replaced
    // with per-job detail polling + mutate() — overkill here.)
    refreshInterval: (latest) => {
      const inFlight = latest?.results?.some(
        (j) => j.status === 'pending' || j.status === 'running',
      );
      return inFlight ? 3000 : 0;
    },
    revalidateOnFocus: false,
  });

  return (
    <Layout>
      <h2 className="text-xl font-semibold mb-4">Exports</h2>
      <p className="text-sm text-gray-600 mb-4">
        Exports are triggered from the Pages view. This page lists exports for re-download or review.
      </p>
      {isLoading && !data && <div className="text-gray-500">Loading…</div>}
      {data && data.results.length === 0 && (
        <div className="text-gray-500">No exports yet.</div>
      )}
      {data && data.results.length > 0 && (
        <DataTable
          rowKey={(j) => j.id}
          rows={data.results}
          columns={[
            { key: 'id', header: 'ID', render: (j) => j.id },
            {
              key: 'status',
              header: 'Status',
              render: (j) => (
                <span className={`text-xs px-2 py-1 rounded-full ${STATUS_CLASSES[j.status]}`}>
                  {j.status}
                </span>
              ),
            },
            { key: 'rows', header: 'Rows', render: (j) => j.row_count?.toLocaleString() ?? '—' },
            {
              key: 'created',
              header: 'Created',
              render: (j) => new Date(j.created_at).toLocaleString(),
            },
            {
              key: 'detail',
              header: '',
              render: (j) => {
                if (j.status === 'completed' && j.download_url) {
                  return (
                    <a className="text-blue-600 hover:underline" href={`${API_URL}${j.download_url}`}>
                      Download
                    </a>
                  );
                }
                if (j.status === 'failed') {
                  const msg =
                    j.error && typeof j.error === 'object' && 'message' in j.error
                      ? String((j.error as { message: unknown }).message)
                      : 'failed';
                  return <span className="text-xs text-red-600">{msg}</span>;
                }
                return null;
              },
            },
          ]}
        />
      )}
    </Layout>
  );
}
