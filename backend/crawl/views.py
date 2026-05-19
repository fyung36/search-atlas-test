import csv

from django.core.cache import cache
from django.db.models import Count, Max, Q, Sum
from django.http import FileResponse, Http404, JsonResponse
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_control
from django.views.decorators.http import last_modified
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from .enrichment import read_or_enqueue
from .filters import PageFilter
from .models import Domain, ExportJob, Page
from .serializers import (
    DomainDetailSerializer,
    DomainListSerializer,
    ExportJobSerializer,
    PageDetailSerializer,
    PageListSerializer,
)
from .tasks import (
    build_export,
    refresh_domain_authority,
    refresh_domain_backlinks,
    refresh_page_seo_score,
)

# Whitelist of filter keys accepted by the export endpoint. Mirrors PageFilter
# so exports operate on the same filtered view the user sees in /pages.
EXPORT_FILTER_KEYS = {'domain', 'host', 'http_status', 'language', 'search'}


def _domains_last_modified(request, *args, **kwargs):
    """Cheap freshness probe for conditional GET on the Domains list."""
    return Domain.objects.aggregate(m=Max('last_seen_at'))['m']


class DomainViewSet(viewsets.ReadOnlyModelViewSet):
    # Annotate a live page count so the API never serves stale denormalized
    # values from Domain.page_count. The pages.domain_id FK is indexed, so
    # this adds one cheap aggregate to each query.
    queryset = Domain.objects.annotate(live_page_count=Count('pages')).order_by('host')

    def get_serializer_class(self):
        if self.action == 'list':
            return DomainListSerializer
        return DomainDetailSerializer

    @method_decorator(cache_control(private=True, max_age=30))
    @method_decorator(last_modified(_domains_last_modified))
    def list(self, request, *args, **kwargs):
        # Conditional GET short-circuits when no domain has been re-crawled
        # since the client's last fetch, returning 304 with no body.
        return super().list(request, *args, **kwargs)

    @action(detail=True, methods=['get'])
    def insights(self, request, pk=None):
        domain = self.get_object()
        snap = read_or_enqueue(
            value=domain.authority_score,
            fetched_at=domain.authority_fetched_at,
            dedup_key=f'authority:{domain.id}',
            enqueue=lambda: refresh_domain_authority.delay(domain.id),
        )
        return Response({
            'domain': domain.host,
            'authority_score': snap.value,
            'fetched_at': snap.fetched_at,
            'status': snap.status,
        })

    @action(detail=True, methods=['get'])
    def backlinks(self, request, pk=None):
        domain = self.get_object()
        snap = read_or_enqueue(
            value=domain.backlink_count,
            fetched_at=domain.backlinks_fetched_at,
            dedup_key=f'backlinks:{domain.id}',
            enqueue=lambda: refresh_domain_backlinks.delay(domain.id),
        )
        return Response({
            'domain': domain.host,
            'backlink_count': snap.value,
            'fetched_at': snap.fetched_at,
            'status': snap.status,
        })


class PageViewSet(viewsets.ReadOnlyModelViewSet):
    # prefetch_related on `links` collapses what would otherwise be one
    # PageLink query per row in the list response (the N+1 documented in
    # serializers.py).
    queryset = (
        Page.objects.select_related('domain')
        .prefetch_related('links')
        .order_by('-fetched_at')
    )
    filter_backends = [DjangoFilterBackend]
    filterset_class = PageFilter

    def get_serializer_class(self):
        if self.action == 'list':
            return PageListSerializer
        return PageDetailSerializer

    @action(detail=True, methods=['get'], url_path='seo-score')
    def seo_score(self, request, pk=None):
        page = self.get_object()
        snap = read_or_enqueue(
            value=page.seo_score,
            fetched_at=page.seo_fetched_at,
            dedup_key=f'seo:{page.id}',
            enqueue=lambda: refresh_page_seo_score.delay(page.id),
        )
        return Response({
            'page': page.url,
            'seo_score': snap.value,
            'fetched_at': snap.fetched_at,
            'status': snap.status,
        })


class ExportJobViewSet(viewsets.ModelViewSet):
    queryset = ExportJob.objects.all()
    serializer_class = ExportJobSerializer
    http_method_names = ['get', 'post', 'head', 'options']

    def create(self, request, *args, **kwargs):
        """Create an ExportJob and enqueue it. Returns 202 with the job payload.

        The CSV is materialized by `build_export` out-of-band so the request
        returns immediately even for million-row exports.
        """
        raw_filters = request.data.get('filter_params') or {}
        if not isinstance(raw_filters, dict):
            return Response(
                {'filter_params': 'must be an object'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Drop unknown keys and empty strings rather than 4xx-ing — the frontend
        # sends only present filters, but defense-in-depth keeps arbitrary kwargs
        # out of the ORM.
        filter_params = {
            k: v for k, v in raw_filters.items()
            if k in EXPORT_FILTER_KEYS and v not in (None, '')
        }

        job = ExportJob.objects.create(filter_params=filter_params, format='csv')
        build_export.delay(job.id)

        serializer = self.get_serializer(job)
        return Response(serializer.data, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['get'])
    def download(self, request, pk=None):
        job = self.get_object()
        if job.status != 'completed' or not job.file_path:
            return Response({'detail': 'export not ready'}, status=status.HTTP_409_CONFLICT)
        try:
            # Per-job filename keeps repeat downloads from overwriting each
            # other in the user's Downloads folder.
            stamp = (job.completed_at or job.created_at).strftime('%Y%m%d-%H%M%S')
            filename = f'crawl-pages-{job.id}-{stamp}.csv'
            return FileResponse(
                open(job.file_path, 'rb'),
                as_attachment=True,
                filename=filename,
            )
        except FileNotFoundError:
            raise Http404('export file missing')


STATS_CACHE_KEY = 'stats:v1'
STATS_CACHE_TTL = 60  # seconds — matches the dashboard refreshInterval


@cache_control(private=True, max_age=30)
def stats_view(request):
    """Dashboard KPIs computed in SQL, then cached in Redis.

    Stats are global — every user sees the same numbers — so a single cache
    entry serves all concurrent dashboard tabs. With N tabs polling every 60s
    and a 60s TTL, the DB does ~1 aggregate per minute regardless of N.
    """
    cached = cache.get(STATS_CACHE_KEY)
    if cached is not None:
        return JsonResponse(cached)

    page_stats = Page.objects.aggregate(
        total=Count('id'),
        pages_2xx=Count('id', filter=Q(http_status__gte=200, http_status__lt=300)),
        pages_4xx=Count('id', filter=Q(http_status__gte=400, http_status__lt=500)),
        pages_5xx=Count('id', filter=Q(http_status__gte=500, http_status__lt=600)),
    )
    body = {
        'total_domains': Domain.objects.count(),
        'total_pages': page_stats['total'],
        'pages_2xx': page_stats['pages_2xx'],
        'pages_4xx': page_stats['pages_4xx'],
        'pages_5xx': page_stats['pages_5xx'],
        'total_backlinks': Domain.objects.aggregate(s=Sum('backlink_count'))['s'] or 0,
    }
    cache.set(STATS_CACHE_KEY, body, timeout=STATS_CACHE_TTL)
    return JsonResponse(body)
