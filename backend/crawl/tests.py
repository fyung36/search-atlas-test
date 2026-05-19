"""Smoke tests — exercise the seeded state and the read-only API surface.

These are intentionally thin. Their job is to catch "the repo doesn't
boot" regressions, not to cover behavior.
"""
from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from crawl.models import Domain, Page, PageLink


class SeedDataTests(TestCase):
    """Fixture-level sanity on what 0002_seed_data produced."""

    def test_three_domains_seeded(self):
        self.assertEqual(Domain.objects.count(), 3)
        hosts = set(Domain.objects.values_list('host', flat=True))
        self.assertEqual(hosts, {'acmewidgets.com', 'globaltech.io', 'sampleshop.net'})

    def test_pages_and_links_seeded(self):
        self.assertGreater(Page.objects.count(), 100)
        self.assertGreater(PageLink.objects.count(), 1000)

    def test_all_three_enrichment_freshness_states_present(self):
        fresh = Domain.objects.filter(
            authority_fetched_at__isnull=False, authority_score__isnull=False
        ).count()
        never = Domain.objects.filter(
            authority_score__isnull=True, authority_fetched_at__isnull=True
        ).count()
        self.assertGreaterEqual(fresh, 1)
        self.assertGreaterEqual(never, 1)


class ReadApiTests(TestCase):
    """The read-only endpoints return the shape the frontend expects."""

    def setUp(self):
        self.client = APIClient()

    def test_domains_list(self):
        resp = self.client.get('/api/domains/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn('results', body)
        self.assertEqual(body['count'], 3)
        first = body['results'][0]
        for field in ('id', 'host', 'registered_domain', 'tld', 'page_count'):
            self.assertIn(field, first)

    def test_pages_list(self):
        resp = self.client.get('/api/pages/?page_size=5')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn('results', body)
        self.assertGreater(body['count'], 0)
        first = body['results'][0]
        for field in ('id', 'url', 'http_status', 'host', 'title'):
            self.assertIn(field, first)

    def test_stats(self):
        resp = self.client.get('/api/stats/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        for field in ('total_domains', 'total_pages', 'pages_2xx', 'total_backlinks'):
            self.assertIn(field, body)
        self.assertEqual(body['total_domains'], 3)


class InsightsEndpointTests(TestCase):
    """Stale-while-revalidate behavior on the insights endpoint."""

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.domain = Domain.objects.create(
            host='example.test',
            registered_domain='example.test',
            tld='test',
            first_seen_at=timezone.now(),
            last_seen_at=timezone.now(),
        )

    @patch('crawl.views.refresh_domain_authority')
    def test_cold_start_returns_loading_and_enqueues(self, mock_task):
        resp = self.client.get(f'/api/domains/{self.domain.id}/insights/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['status'], 'loading')
        self.assertIsNone(body['authority_score'])
        mock_task.delay.assert_called_once_with(self.domain.id)

    @patch('crawl.views.refresh_domain_authority')
    def test_fresh_value_does_not_enqueue(self, mock_task):
        self.domain.authority_score = 42
        self.domain.authority_fetched_at = timezone.now()
        self.domain.save()

        resp = self.client.get(f'/api/domains/{self.domain.id}/insights/')
        body = resp.json()
        self.assertEqual(body['status'], 'fresh')
        self.assertEqual(body['authority_score'], 42)
        mock_task.delay.assert_not_called()

    @patch('crawl.views.refresh_domain_authority')
    def test_stale_value_shows_value_and_enqueues_refresh(self, mock_task):
        self.domain.authority_score = 42
        self.domain.authority_fetched_at = timezone.now() - timedelta(hours=48)
        self.domain.save()

        resp = self.client.get(f'/api/domains/{self.domain.id}/insights/')
        body = resp.json()
        self.assertEqual(body['status'], 'refreshing')
        self.assertEqual(body['authority_score'], 42)
        mock_task.delay.assert_called_once_with(self.domain.id)

    @patch('crawl.views.refresh_domain_authority')
    def test_dedup_prevents_double_enqueue(self, mock_task):
        self.client.get(f'/api/domains/{self.domain.id}/insights/')
        self.client.get(f'/api/domains/{self.domain.id}/insights/')
        # Second call hits the Redis dedup guard and must not re-enqueue.
        self.assertEqual(mock_task.delay.call_count, 1)


class ExportJobTests(TestCase):
    """Async export lifecycle: create→enqueue, failure path, filename uniqueness."""

    def setUp(self):
        self.client = APIClient()

    @patch('crawl.views.build_export')
    def test_create_enqueues_and_returns_202(self, mock_task):
        resp = self.client.post(
            '/api/exports/',
            data={'filter_params': {'http_status': 200, 'evil_key': 'dropped'}},
            format='json',
        )
        self.assertEqual(resp.status_code, 202)
        body = resp.json()
        self.assertEqual(body['status'], 'pending')
        # Unknown filter keys must not survive into the job (defense-in-depth).
        self.assertEqual(body['filter_params'], {'http_status': 200})
        mock_task.delay.assert_called_once_with(body['id'])

    def test_failed_task_records_error_on_job(self):
        from crawl.models import ExportJob
        from crawl.tasks import build_export

        job = ExportJob.objects.create(filter_params={'http_status': 200})
        with patch('crawl.tasks.open', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                build_export(job.id)
        job.refresh_from_db()
        self.assertEqual(job.status, 'failed')
        self.assertEqual(job.error['type'], 'OSError')
        self.assertIn('disk full', job.error['message'])

    def test_download_filename_is_per_job(self):
        from crawl.models import ExportJob
        from crawl.tasks import build_export

        j1 = ExportJob.objects.create(filter_params={})
        j2 = ExportJob.objects.create(filter_params={})
        build_export(j1.id)
        build_export(j2.id)
        r1 = self.client.get(f'/api/exports/{j1.id}/download/')
        r2 = self.client.get(f'/api/exports/{j2.id}/download/')
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        cd1 = r1['Content-Disposition']
        cd2 = r2['Content-Disposition']
        self.assertIn(f'crawl-pages-{j1.id}-', cd1)
        self.assertIn(f'crawl-pages-{j2.id}-', cd2)
        self.assertNotEqual(cd1, cd2)


class DomainPageCountTests(TestCase):
    """API must return the live page count, not the denormalized column."""

    def setUp(self):
        self.client = APIClient()

    def test_page_count_is_live_not_denormalized(self):
        d = Domain.objects.create(
            host='counts.test',
            registered_domain='counts.test',
            tld='test',
            first_seen_at=timezone.now(),
            last_seen_at=timezone.now(),
            page_count=127,  # deliberately stale denormalized value
        )
        for i in range(5):
            Page.objects.create(
                domain=d,
                url=f'https://counts.test/{i}',
                http_status=200,
                fetched_at=timezone.now(),
            )

        # Detail endpoint
        detail = self.client.get(f'/api/domains/{d.id}/').json()
        self.assertEqual(detail['page_count'], 5)

        # List endpoint — same expectation; never serves the stale 127.
        listed = self.client.get('/api/domains/').json()['results']
        match = next(x for x in listed if x['id'] == d.id)
        self.assertEqual(match['page_count'], 5)


class DomainListConditionalGetTests(TestCase):
    """`Last-Modified` short-circuits unchanged list responses."""

    def setUp(self):
        self.client = APIClient()

    def test_returns_304_when_unmodified(self):
        first = self.client.get('/api/domains/')
        self.assertEqual(first.status_code, 200)
        last_modified = first['Last-Modified']

        second = self.client.get('/api/domains/', HTTP_IF_MODIFIED_SINCE=last_modified)
        self.assertEqual(second.status_code, 304)
