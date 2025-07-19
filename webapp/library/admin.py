from django.contrib import admin

from .models import Book, PriceUpdate, Review


class PriceUpdateInline(admin.TabularInline):
    model = PriceUpdate


class ReviewInline(admin.TabularInline):
    model = Review


class BookAdmin(admin.ModelAdmin):
    model = Book
    inlines = [
        PriceUpdateInline,
        ReviewInline,
    ]


class PriceUpdateAdmin(admin.ModelAdmin):
    model = PriceUpdate


admin.site.register(Book, BookAdmin)
admin.site.register(PriceUpdate, PriceUpdateAdmin)
