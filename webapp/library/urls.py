from django.urls import path

from . import views
from .graphql.views import graphql_view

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
        "books/<int:book_id>/reviews/<int:review_id>/delete",
        views.review_delete,
        name="review_delete",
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
    path("books/suggestions", views.book_suggestions, name="book_suggestions"),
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
    path(
        "books/<int:book_id>/works/",
        views.works_manage,
        name="works_manage",
    ),
    path(
        "books/<int:book_id>/works/add",
        views.work_add,
        name="work_add",
    ),
    path(
        "books/<int:book_id>/works/<int:work_id>/delete",
        views.work_delete,
        name="work_delete",
    ),
    path(
        "books/<int:book_id>/works/lookup",
        views.works_lookup,
        name="works_lookup",
    ),
    path(
        "books/<int:book_id>/works/scan",
        views.works_scan,
        name="works_scan",
    ),
    path(
        "books/<int:book_id>/works/import",
        views.works_import,
        name="works_import",
    ),
    path(
        "works/<int:work_id>/pages",
        views.work_update_pages,
        name="work_update_pages",
    ),
    path(
        "works/<int:work_id>/date-read",
        views.work_update_date_read,
        name="work_update_date_read",
    ),
    path(
        "tasks/<str:progress_id>",
        views.task_detail,
        name="task_detail",
    ),
    path("tasks/<str:progress_id>/retry", views.task_retry, name="task_retry"),
    path(
        "tasks/<str:progress_id>/status",
        views.task_status,
        name="task_status",
    ),
    path(
        "works/<int:work_id>/toggle-read",
        views.work_toggle_read,
        name="work_toggle_read",
    ),
    path("api/graphql/", graphql_view, name="graphql"),
    path("lists/", views.list_index, name="list_index"),
    path("lists/new", views.list_create, name="list_create"),
    path("lists/books/add", views.list_add_books, name="list_add_books"),
    path("lists/<int:list_id>", views.list_detail, name="list_detail"),
    path("lists/<int:list_id>/rename", views.list_rename, name="list_rename"),
    path("lists/<int:list_id>/delete", views.list_delete, name="list_delete"),
    path(
        "lists/<int:list_id>/books/add",
        views.list_add_books,
        name="list_add_books",
    ),
    path(
        "lists/<int:list_id>/books/search",
        views.list_book_search,
        name="list_book_search",
    ),
    path(
        "lists/<int:list_id>/books/<int:book_id>/remove",
        views.list_remove_book,
        name="list_remove_book",
    ),
    path(
        "books/<int:book_id>/lists/add",
        views.book_add_to_list,
        name="book_add_to_list",
    ),
    path(
        "books/<int:book_id>/lists/<int:list_id>/remove",
        views.book_remove_from_list,
        name="book_remove_from_list",
    ),
    path(
        "lists/<int:list_id>/books/<int:book_id>/move",
        views.list_move_book,
        name="list_move_book",
    ),
]
