from library.forms import BookForm
from library.models import Book
from library.services.book_embedder import embedded_values, refresh_embedding
from library.services.book_images import refresh_cover


def update_book(form: BookForm, *, image_link_before: str, embedded_before: tuple[object, ...]) -> Book:
    """Save a valid edit form, then refresh the cover and embedding if their inputs changed.

    The "before" values must be read before the form is validated: a ModelForm
    writes the cleaned data onto its instance during `is_valid()`.
    """
    book: Book = form.save()
    if book.image_link_failover != image_link_before:
        refresh_cover(book)
    if embedded_values(book) != embedded_before:
        refresh_embedding(book)
    return book
