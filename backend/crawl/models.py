from django.db import models


class Domain(models.Model):
    host = models.CharField(max_length=255, unique=True, db_index=True)
    registered_domain = models.CharField(max_length=255, db_index=True)
    tld = models.CharField(max_length=63, db_index=True)
    first_seen_at = models.DateTimeField(db_index=True)
    last_seen_at = models.DateTimeField(db_index=True)
    page_count = models.IntegerField(default=0, db_index=True)

    authority_score = models.IntegerField(null=True, blank=True)
    authority_fetched_at = models.DateTimeField(null=True, blank=True, db_index=True)
    backlink_count = models.IntegerField(null=True, blank=True, db_index=True)
    backlinks_fetched_at = models.DateTimeField(null=True, blank=True, db_index=True)

    last_refresh_enqueued_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        indexes = [
            # Optimize domain list ordering and filtering
            models.Index(fields=['host', 'last_seen_at']),
            # Optimize authority/backlink refresh queries
            models.Index(fields=['authority_fetched_at', 'authority_score']),
            models.Index(fields=['backlinks_fetched_at', 'backlink_count']),
            # Optimize refresh enqueue operations
            models.Index(fields=['last_refresh_enqueued_at']),
        ]

    def __str__(self):
        return self.host


class Page(models.Model):
    domain = models.ForeignKey(Domain, on_delete=models.CASCADE, related_name='pages', db_index=True)
    url = models.CharField(max_length=2048, db_index=True)
    http_status = models.IntegerField(db_index=True)
    content_type = models.CharField(max_length=255, blank=True, default='', db_index=True)
    content_length = models.BigIntegerField(null=True, blank=True)
    fetched_at = models.DateTimeField(db_index=True)
    title = models.CharField(max_length=1024, blank=True, default='')
    description = models.TextField(blank=True, default='')
    meta_keywords = models.TextField(blank=True, default='')
    language = models.CharField(max_length=16, null=True, blank=True, db_index=True)

    seo_score = models.IntegerField(null=True, blank=True)
    seo_fetched_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_refresh_enqueued_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        indexes = [
            # Optimize page list ordering by fetched_at desc
            models.Index(fields=['domain', '-fetched_at']),
            # Optimize stats_view aggregate queries on http_status
            models.Index(fields=['http_status']),
            # Optimize domain__host icontains filter + ordering
            models.Index(fields=['domain_id', 'http_status', 'language']),
            # Optimize search filters (title icontains)
            models.Index(fields=['-fetched_at', 'http_status']),
            # Optimize SEO refresh operations
            models.Index(fields=['seo_fetched_at', 'seo_score']),
            # Optimize refresh enqueue operations
            models.Index(fields=['last_refresh_enqueued_at']),
        ]

    def __str__(self):
        return self.url


class PageLink(models.Model):
    LINK_TYPES = [
        ('a', 'Anchor'),
        ('img', 'Image'),
        ('script', 'Script'),
        ('link', 'Link element'),
        ('iframe', 'IFrame'),
    ]
    from_page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name='links', db_index=True)
    to_url = models.CharField(max_length=2048, db_index=True)
    anchor_text = models.CharField(max_length=1024, null=True, blank=True)
    link_type = models.CharField(max_length=16, choices=LINK_TYPES, default='a', db_index=True)
    position = models.IntegerField(default=0)

    class Meta:
        indexes = [
            # Optimize link queries per page (prefetch_related)
            models.Index(fields=['from_page', 'link_type', 'position']),
        ]

    def __str__(self):
        return f'{self.from_page_id} -> {self.to_url}'


class StatsSnapshot(models.Model):
    computed_at = models.DateTimeField(db_index=True)
    total_domains = models.IntegerField()
    total_pages = models.IntegerField()
    total_backlinks = models.IntegerField()
    pages_2xx = models.IntegerField(default=0)
    pages_4xx = models.IntegerField(default=0)
    pages_5xx = models.IntegerField(default=0)

    class Meta:
        ordering = ['-computed_at']


class ExportJob(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('running', 'Running'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
    ]
    filter_params = models.JSONField(default=dict)
    format = models.CharField(max_length=16, default='csv')
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default='pending', db_index=True)
    file_path = models.CharField(max_length=1024, null=True, blank=True)
    row_count = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    error = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            # Optimize job status filtering and ordering
            models.Index(fields=['status', '-created_at']),
            # Optimize completed job queries
            models.Index(fields=['completed_at', 'status']),
        ]
