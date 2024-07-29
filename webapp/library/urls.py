from django.urls import path

from . import views

urlpatterns = [
    path("", views.book_list, name="book_list"),
    path(
        "books/<int:book_id>/update-price",
        views.book_update_price,
        name="book_update_price",
    ),
    path(
        "books/<int:book_id>/price-updates/<int:price_update_id>",
        views.PriceUpdateView.as_view(),
        name="price_update_detail",
    ),
    path(
        "books/<int:book_id>/price-updates/new",
        views.PriceUpdateModifyView.as_view(),
        name="price_update_new",
    ),
    path(
        "books/<int:book_id>/delete",
        views.BookDeleteView.as_view(),
        name="book_delete",
    ),
    path(
        "books/<int:book_id>/edit",
        views.book_edit,
        name="book_edit",
    ),
    path(
        "books/<int:book_id>/",
        views.book_detail,
        name="book_detail",
    ),
    path(
        "books/new",
        views.book_new,
        name="book_new",
    ),
]
