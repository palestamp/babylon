"""ISBNs as typed and as matched: an ISBN-10 and its ISBN-13 name the same edition."""

from ..models import Book


def clean(text: str) -> str:
    """Without the hyphens and spaces an ISBN is printed with."""
    return "".join(text.split()).replace("-", "").upper()


def _isbn13(isbn10: str) -> str:
    digits = "978" + isbn10[:9]
    total = sum(int(digit) * (3 if place % 2 else 1) for place, digit in enumerate(digits))
    return digits + str(-total % 10)


def _isbn10(isbn13: str) -> str:
    digits = isbn13[3:12]
    check = -sum(int(digit) * (10 - place) for place, digit in enumerate(digits)) % 11
    return digits + ("X" if check == 10 else str(check))


def spellings(isbn: str) -> list[str]:
    """Every form the same edition's ISBN is stored in."""
    isbn = clean(isbn)
    if len(isbn) == 10 and isbn[:9].isdecimal():
        return [isbn, _isbn13(isbn)]
    if len(isbn) == 13 and isbn.isdecimal() and isbn.startswith("978"):
        return [isbn, _isbn10(isbn)]
    return [isbn] if isbn else []


def books_with(isbn: str | None) -> list[Book]:
    """The books of this edition already in the library, sold ones too."""
    found = spellings(isbn or "")
    return list(Book.objects.filter(isbn__in=found).defer("description").order_by("pk")) if found else []
