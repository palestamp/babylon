from django.urls import path

from . import views

urlpatterns = [
    path("", views.book_list, name="book_list"),
    path("<int:book_id>/", views.book_detail, name="book_detail"),
    path("new", views.book_new, name="book_new"),
    path("new_from_isbn", views.book_new_from_isbn, name="book_new_from_isbn"),
    path(
        "<int:book_id>/update-price", views.book_update_price, name="book_update_price"
    ),
]
