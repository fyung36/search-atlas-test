"""Celery tasks."""
import csv
import os
from datetime import datetime

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .models import Domain, ExportJob, Page
from .providers import (
    fetch_backlink_count,
    fetch_domain_authority,
    fetch_page_seo_score,
)


@shared_task
def refresh_domain_authority(domain_id: int) -> None:
    """Fetch Domain Authority from the upstream provider and persist it.

    Runs out-of-band so the API endpoint can return cached values immediately.
    """
    if not Domain.objects.filter(pk=domain_id).exists():
        return
    host = Domain.objects.values_list('host', flat=True).get(pk=domain_id)
    score = fetch_domain_authority(host)
    Domain.objects.filter(pk=domain_id).update(
        authority_score=score,
        authority_fetched_at=timezone.now(),
    )


@shared_task
def refresh_domain_backlinks(domain_id: int) -> None:
    """Fetch backlink count from the upstream provider and persist it."""
    if not Domain.objects.filter(pk=domain_id).exists():
        return
    host = Domain.objects.values_list('host', flat=True).get(pk=domain_id)
    count = fetch_backlink_count(host)
    Domain.objects.filter(pk=domain_id).update(
        backlink_count=count,
        backlinks_fetched_at=timezone.now(),
    )


@shared_task
def refresh_page_seo_score(page_id: int) -> None:
    """Fetch page-level SEO score from the upstream provider and persist it."""
    if not Page.objects.filter(pk=page_id).exists():
        return
    url = Page.objects.values_list('url', flat=True).get(pk=page_id)
    score = fetch_page_seo_score(url)
    Page.objects.filter(pk=page_id).update(
        seo_score=score,
        seo_fetched_at=timezone.now(),
    )


CSV_HEADER = ['url', 'host', 'http_status', 'title', 'language', 'fetched_at']


def _filtered_pages_queryset(params: dict):
    """Build the Page queryset for an export. Mirrors PageFilter so the export
    matches exactly what the user sees in /api/pages/."""
    qs = Page.objects.select_related('domain').all()
    if 'domain' in params:
        qs = qs.filter(domain_id=params['domain'])
    if 'host' in params:
        qs = qs.filter(domain__host__icontains=params['host'])
    if 'http_status' in params:
        qs = qs.filter(http_status=params['http_status'])
    if 'language' in params:
        qs = qs.filter(language=params['language'])
    if 'search' in params:
        search = params['search']
        qs = qs.filter(title__icontains=search) | qs.filter(url__icontains=search)
    return qs


@shared_task
def build_export(export_job_id: int) -> None:
    """Materialize an ExportJob's CSV on disk.

    Failure path persists the reason to job.error so the UI can surface it —
    silent "did nothing" failures are the worst customer experience.
    """
    job = ExportJob.objects.get(pk=export_job_id)
    job.status = 'running'
    job.save(update_fields=['status'])

    try:
        os.makedirs(settings.EXPORTS_ROOT, exist_ok=True)
        path = os.path.join(settings.EXPORTS_ROOT, f'export_{job.id}.csv')

        qs = _filtered_pages_queryset(job.filter_params or {})
        row_count = 0
        with open(path, 'w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(CSV_HEADER)
            # chunk_size keeps memory bounded on multi-million row exports.
            for page in qs.iterator(chunk_size=2000):
                writer.writerow([
                    page.url, page.domain.host, page.http_status,
                    page.title, page.language or '', page.fetched_at.isoformat(),
                ])
                row_count += 1

        job.status = 'completed'
        job.file_path = path
        job.row_count = row_count
        job.completed_at = timezone.now()
        job.save(update_fields=['status', 'file_path', 'row_count', 'completed_at'])
    except Exception as exc:
        job.status = 'failed'
        job.error = {'type': type(exc).__name__, 'message': str(exc)}
        job.completed_at = timezone.now()
        job.save(update_fields=['status', 'error', 'completed_at'])
        raise
