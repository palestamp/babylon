"""Views, one module per area; `library.urls` uses the names re-exported here."""

from .books import (
    book_delete,
    book_edit,
    book_get,
    book_list,
    book_new,
    book_recommendations,
    book_suggestions,
    generate_recommendations,
)
from .images import serve_cover, serve_thumbnail
from .lists import (
    book_add_to_list,
    book_remove_from_list,
    list_add_books,
    list_book_search,
    list_create,
    list_delete,
    list_detail,
    list_index,
    list_move_book,
    list_remove_book,
    list_rename,
)
from .reviews import review_save
from .stats import library_cost_graph
from .tasks import task_detail, task_retry, task_status
from .works import (
    work_add,
    work_delete,
    work_toggle_read,
    work_update_date_read,
    work_update_pages,
    works_import,
    works_lookup,
    works_manage,
    works_scan,
)

__all__ = [
    "book_add_to_list",
    "book_delete",
    "book_edit",
    "book_get",
    "book_list",
    "book_new",
    "book_suggestions",
    "book_recommendations",
    "book_remove_from_list",
    "generate_recommendations",
    "library_cost_graph",
    "list_add_books",
    "list_book_search",
    "list_create",
    "list_delete",
    "list_detail",
    "list_index",
    "list_move_book",
    "list_remove_book",
    "list_rename",
    "task_detail",
    "task_retry",
    "task_status",
    "review_save",
    "serve_cover",
    "serve_thumbnail",
    "work_add",
    "work_delete",
    "work_toggle_read",
    "work_update_date_read",
    "work_update_pages",
    "works_import",
    "works_lookup",
    "works_manage",
    "works_scan",
]
