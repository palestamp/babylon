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
        "books/<int:book_id>/edit",
        views.book_edit,
        name="book_edit",
    ),
    path(
        "books/<int:book_id>",
        views.BookView.as_view(),
        name="book_detail",
    ),
    path(
        "books/new",
        views.book_new,
        name="book_new",
    ),
    path(
        "books/<int:book_id>/thumbnail",
        views.serve_thumbnail,
        name="book_thumbnail",
    ),
    path(
        "books/<int:book_id>/cover",
        views.serve_cover,
        name="book_cover",
    ),
    path(
        "groups",
        views.groupings_detail,
        name="groupings_detail",
    ),
    path(
        "stats",
        views.library_stats,
        name="library_stats",
    ),
]
