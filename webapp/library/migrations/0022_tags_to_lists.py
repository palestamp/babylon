"""Convert inline `#tags` in Book.description into Lists.

Tags used on 2+ books become lists (merged by slug into existing lists); every
tag token is then stripped from descriptions. Single-use tags are dropped, so
the reverse is best-effort: it re-prepends `#<slug>` for each list a book is in.
"""
import re
from collections import defaultdict
from collections.abc import Iterable

from django.db import migrations
from django.utils.text import slugify
from django_lexorank.lexorank import LexoRank

TAG_RE = re.compile(r"#[a-zA-Z0-9][a-zA-Z0-9-/]*")
RESERVED = {
    "#1s", "#2s", "#3s", "#4s", "#5s",
    "#read", "#own", "#works", "#en", "#ru", "#asc", "#desc",
}
MIN_BOOKS = 2


def tag_to_name(tag: str) -> str:
    # not str.title(): it turns "19th" into "19Th"
    return " ".join(w[:1].upper() + w[1:] for w in tag.lstrip("#").split("-"))


def strip_tags(text: str) -> str:
    return TAG_RE.sub("", text).lstrip()


def collect_tags(books: Iterable[tuple[int, str | None]]) -> dict[str, set[int]]:
    tags: dict[str, set[int]] = defaultdict(set)
    for book_id, description in books:
        for tag in TAG_RE.findall(description or ""):
            if tag.lower() not in RESERVED:
                tags[tag.lower()].add(book_id)
    return tags


def tags_to_lists(apps, schema_editor):
    Book = apps.get_model("library", "Book")
    List = apps.get_model("library", "List")
    ListAssignment = apps.get_model("library", "ListAssignment")

    books = list(Book.objects.values_list("id", "description"))
    tags = collect_tags(books)

    for tag in sorted(tags):
        book_ids = tags[tag]
        if len(book_ids) < MIN_BOOKS:
            continue
        name = tag_to_name(tag)
        slug = slugify(name)
        if not slug:
            continue
        list_, _ = List.objects.get_or_create(slug=slug, defaults={"name": name})

        member_ids = set(
            ListAssignment.objects.filter(list=list_).values_list("book_id", flat=True)
        )
        last = ListAssignment.objects.filter(list=list_).order_by("-rank").first()
        prev = last.rank if last else None
        count = len(member_ids)
        for book_id in sorted(book_ids - member_ids):
            prev = LexoRank.get_lexorank_in_between(
                previous_rank=prev, next_rank=None, objects_count=count
            )
            ListAssignment.objects.create(list=list_, book_id=book_id, rank=prev)
            count += 1

    changed = []
    for book in Book.objects.exclude(description__isnull=True):
        stripped = strip_tags(book.description)
        if stripped != book.description:
            book.description = stripped
            changed.append(book)
    Book.objects.bulk_update(changed, ["description"], batch_size=100)


def lists_to_tags(apps, schema_editor):
    # Best-effort: single-use tags dropped by the forward migration are gone.
    Book = apps.get_model("library", "Book")
    ListAssignment = apps.get_model("library", "ListAssignment")

    slugs_by_book: dict[int, list[str]] = defaultdict(list)
    for book_id, slug in ListAssignment.objects.order_by("list__slug").values_list(
        "book_id", "list__slug"
    ):
        slugs_by_book[book_id].append(slug)

    changed = []
    for book in Book.objects.filter(id__in=slugs_by_book):
        tags = " ".join(f"#{s}" for s in slugs_by_book[book.id])
        book.description = f"{tags}\n{book.description or ''}"
        changed.append(book)
    Book.objects.bulk_update(changed, ["description"], batch_size=100)


class Migration(migrations.Migration):

    dependencies = [
        ("library", "0021_list_slug"),
    ]

    operations = [
        migrations.RunPython(tags_to_lists, lists_to_tags),
    ]
