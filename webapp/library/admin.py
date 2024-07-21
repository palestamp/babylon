from django.contrib import admin

from .models import Book, PriceUpdate, Price


class PriceInline(admin.TabularInline):
    model = Price


class PriceUpdateInline(admin.TabularInline):
    model = PriceUpdate
    inlines = [
        PriceInline,
    ]


class BookAdmin(admin.ModelAdmin):
    model = Book
    inlines = [
        PriceUpdateInline,
    ]


class PriceUpdateAdmin(admin.ModelAdmin):
    model = PriceUpdate
    inlines = [
        PriceInline,
    ]


admin.site.register(Book, BookAdmin)
admin.site.register(PriceUpdate, PriceUpdateAdmin)
