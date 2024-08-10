from django.contrib import admin

from .models import Book, PriceUpdate


class PriceUpdateInline(admin.TabularInline):
    model = PriceUpdate


class BookAdmin(admin.ModelAdmin):
    model = Book
    inlines = [
        PriceUpdateInline,
    ]


class PriceUpdateAdmin(admin.ModelAdmin):
    model = PriceUpdate


admin.site.register(Book, BookAdmin)
admin.site.register(PriceUpdate, PriceUpdateAdmin)
