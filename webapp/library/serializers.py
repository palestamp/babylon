from rest_framework import serializers
from .models import Book, List, Review, Work


class ReviewSerializer(serializers.ModelSerializer):
    class Meta:
        model = Review
        fields = ['id', 'date_read', 'rating', 'review', 'created_at', 'updated_at']


class WorkSerializer(serializers.ModelSerializer):
    class Meta:
        model = Work
        fields = ['id', 'title', 'read', 'number_of_pages', 'date_read']


class ListSerializer(serializers.ModelSerializer):
    class Meta:
        model = List
        fields = ['id', 'name', 'slug']


class BookSerializer(serializers.ModelSerializer):
    reviews = ReviewSerializer(many=True, read_only=True)
    works = WorkSerializer(many=True, read_only=True)

    # Additional computed fields
    average_rating = serializers.SerializerMethodField()
    is_read = serializers.SerializerMethodField()
    latest_review_date = serializers.SerializerMethodField()
    lists = serializers.SerializerMethodField()
    thumbnail_url = serializers.CharField(read_only=True)
    cover_url = serializers.CharField(read_only=True)
    image_link_failover = serializers.CharField(read_only=True)

    class Meta:
        model = Book
        fields = [
            'id', 'isbn', 'title', 'description', 'author', 'publisher',
            'publish_year', 'first_publish_year', 'language_code', 'number_of_pages',
            'goodreads_id', 'image_link', 'image_border_color', 'purchase_date',
            'purchase_price', 'sale_date', 'sale_price', 'updated_at', 'reviews', 'works',
            'average_rating', 'is_read', 'latest_review_date',
            'lists', 'thumbnail_url', 'cover_url', 'image_link_failover'
        ]

    def get_average_rating(self, obj):
        return obj.average_rating()

    def get_is_read(self, obj):
        return obj.is_read()

    def get_latest_review_date(self, obj):
        return obj.latest_review_date()

    def get_lists(self, obj):
        return ListSerializer(
            [a.list for a in obj.list_assignments.all()], many=True
        ).data