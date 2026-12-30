"""Deleting a book or a work, which takes with it what people recorded about it."""

from django.db import transaction

from ..models import Book, ListAssignment, Review, Work, WorkRead

# one sentence whatever stands in the way: it says nothing about who, what or how much
REFUSAL = "This can't be deleted: someone else's reading history or lists depend on it."


class OthersDepend(Exception):
    """Someone other than the person deleting has reading data on it."""


def delete_book(book: Book, user_id: int) -> None:
    with transaction.atomic():  # SQLite's transactions are IMMEDIATE: nothing is added between the check and the delete
        if (
            Review.objects.filter(book=book).exclude(user_id=user_id).exists()
            or ListAssignment.objects.filter(book=book).exclude(list__user_id=user_id).exists()
            or WorkRead.objects.filter(work__book=book).exclude(user_id=user_id).exists()
        ):
            raise OthersDepend
        book.delete()


def delete_work(work: Work, user_id: int) -> None:
    with transaction.atomic():
        if WorkRead.objects.filter(work=work).exclude(user_id=user_id).exists():
            raise OthersDepend
        work.delete()
