from django.contrib import admin

from .models import Book, List, ListAssignment, Review


class ReviewInline(admin.TabularInline):
    model = Review


class BookAdmin(admin.ModelAdmin):
    model = Book
    inlines = [
        ReviewInline,
    ]


admin.site.register(Book, BookAdmin)


class ListAssignmentInline(admin.TabularInline):
    model = ListAssignment


class ListAdmin(admin.ModelAdmin):
    model = List
    inlines = [
        ListAssignmentInline,
    ]


admin.site.register(List, ListAdmin)
