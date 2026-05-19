from rest_framework import serializers

from .models import Domain, Page, PageLink, ExportJob


class PageLinkSerializer(serializers.ModelSerializer):
    class Meta:
        model = PageLink
        fields = ['id', 'to_url', 'anchor_text', 'link_type', 'position']


# Live page count from the annotated queryset; falls back to the denormalized
# column for cases where the serializer is used outside the viewset.
class _LivePageCountMixin(serializers.ModelSerializer):
    page_count = serializers.SerializerMethodField()

    def get_page_count(self, obj):
        annotated = getattr(obj, 'live_page_count', None)
        return annotated if annotated is not None else obj.page_count


class DomainListSerializer(_LivePageCountMixin):
    class Meta:
        model = Domain
        fields = [
            'id', 'host', 'registered_domain', 'tld',
            'first_seen_at', 'last_seen_at', 'page_count',
        ]


class DomainDetailSerializer(_LivePageCountMixin):
    class Meta:
        model = Domain
        fields = [
            'id', 'host', 'registered_domain', 'tld',
            'first_seen_at', 'last_seen_at', 'page_count',
            'authority_score', 'authority_fetched_at',
            'backlink_count', 'backlinks_fetched_at',
        ]


class PageListSerializer(serializers.ModelSerializer):
    links = PageLinkSerializer(many=True, read_only=True)
    host = serializers.CharField(source='domain.host', read_only=True)

    class Meta:
        model = Page
        fields = [
            'id', 'domain', 'host', 'url', 'http_status', 'content_type',
            'fetched_at', 'title', 'language', 'links',
        ]


class PageDetailSerializer(serializers.ModelSerializer):
    links = PageLinkSerializer(many=True, read_only=True)
    host = serializers.CharField(source='domain.host', read_only=True)

    class Meta:
        model = Page
        fields = [
            'id', 'domain', 'host', 'url', 'http_status', 'content_type',
            'content_length', 'fetched_at', 'title', 'description',
            'meta_keywords', 'language', 'seo_score', 'seo_fetched_at', 'links',
        ]


class ExportJobSerializer(serializers.ModelSerializer):
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = ExportJob
        fields = [
            'id', 'filter_params', 'format', 'status', 'row_count',
            'created_at', 'completed_at', 'error', 'download_url',
        ]
        read_only_fields = ['status', 'row_count', 'completed_at', 'error', 'download_url']

    def get_download_url(self, obj):
        if obj.status == 'completed' and obj.file_path:
            return f'/api/exports/{obj.id}/download/'
        return None
