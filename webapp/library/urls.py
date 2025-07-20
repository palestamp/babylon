from django.urls import path

from . import views

app_name = "library"
urlpatterns = [
    path("", views.book_list, name="book_list"),
    path(
        "books/<int:book_id>/reviews/add",
        views.review_add,
        name="review_add",
    ),
    path(
        "books/<int:book_id>/reviews/<int:review_id>/edit",
        views.review_edit,
        name="review_edit",
    ),
    path(
        "books/<int:book_id>",
        views.book_get,
        name="book_detail",
    ),
    path(
        "books/<int:book_id>/edit",
        views.book_edit,
        name="book_edit",
    ),
    path(
        "books/<int:book_id>/delete",
        views.book_delete,
        name="book_delete",
    ),
    path(
        "books/add",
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
        "cost-graph/",
        views.library_cost_graph,
        name="library_cost_graph",
    ),
    path(
        "books/<int:book_id>/recommendations",
        views.book_recommendations,
        name="book_recommendations",
    ),
    path(
        "books/<int:book_id>/recommendations/generate",
        views.generate_recommendations,
        name="generate_recommendations",
    ),
]
