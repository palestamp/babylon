from django.contrib import admin

from .models import Book, PriceRange

# Register your models here.

admin.site.register(Book)
admin.site.register(PriceRange)
