from django.db import transaction

from library.forms import BookEditForm
from library.models import Book
from library.services.book_embedder import embedded_values, refresh_embedding
from library.services.book_images import refresh_cover


class StaleBook(Exception):
    """The book was saved by someone else since the form was opened."""


def update_book(form: BookEditForm, *, image_link_before: str, embedded_before: tuple[object, ...]) -> Book:
    """Save a valid edit form, then refresh the cover and embedding if their inputs changed. A form made from an
    older version of the book saves nothing (`StaleBook`).

    The "before" values must be read before the form is validated: a ModelForm
    writes the cleaned data onto its instance during `is_valid()`.
    """
    with transaction.atomic():
        saved = Book.objects.values_list("updated_at", flat=True).get(pk=form.instance.pk)
        if form.cleaned_data["revision"] != saved.isoformat():
            raise StaleBook
        book: Book = form.save()
    if book.image_link_failover != image_link_before:
        refresh_cover(book)
    if embedded_values(book) != embedded_before:
        refresh_embedding(book)
    return book
