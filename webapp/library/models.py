import builtins
import datetime as dt
import hashlib
import io
import logging
import secrets
import typing as t
import uuid
from collections.abc import Collection

import numpy as np
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Avg, Case, CharField, Count, Exists, F, FloatField, Max, OuterRef, Subquery, When
from django.db.models.expressions import RawSQL
from django.db.models.fetch_modes import FetchMode
from django.db.models.functions import Coalesce, Length, Lower, Substr
from django.db.models.lookups import Exact
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django_lexorank.models import RankedModel
from PIL import Image

from .ownership import owned_q, purchased_q, sold_q
from .services.book_search import BookSearch

logger = logging.getLogger(__name__)


THUMBNAIL_BOX = (200, 200)
IMAGE_BLOB_FIELDS = ("original_image_blob", "thumbnail_image_blob")


def defer_cover_blobs(prefix: str) -> list[str]:
    """`defer()` arguments for the image blobs reached through `prefix` (e.g. "book__book_image")."""
    return [f"{prefix}__{f}" for f in IMAGE_BLOB_FIELDS]


class OwnedQuerySet[M: models.Model](models.QuerySet[M]):
    """Rows that belong to a person: each model names the lookup to its owner in `OWNER`."""

    def of(self, user: t.Any) -> t.Self:
        """`user`'s rows (a user or a user's pk); none for None (see `library.access.reader`)."""
        owner: str = getattr(self.model, "OWNER")  # noqa: B009 - each owned model's, unknown to the type here
        if user is None:  # no rows, as a condition (unlike none(), it works inside a subquery)
            return self.filter(**{f"{owner}__isnull": True})
        return self.filter(**{owner: user})


class SearchBookQuerySet(models.QuerySet["Book"]):
    search_service = BookSearch()

    # with_stats() and search() return t.Any: they add annotations (avg_rating,
    # search_snippet, ...) that SearchBookQuerySet can't declare, and typing the
    # result as SearchBookQuerySet would make mypy reject reading them.
    def with_stats(self, reader: int | None) -> t.Any:
        """Annotate avg_rating and latest_read (from `reader`'s reviews: a user's pk, see
        `library.access.reader`; None has none), and works_count (once)."""
        if "avg_rating" in self.query.annotations:
            return self
        # Correlated subqueries so the reviews and works joins cannot multiply
        # each other's rows.
        reviews = Review.objects.of(reader).filter(book=OuterRef("pk")).order_by().values("book")
        works = Work.objects.filter(book=OuterRef("pk")).order_by().values("book")
        return self.annotate(
            avg_rating=Subquery(
                reviews.annotate(v=Avg("rating")).values("v"),
                output_field=FloatField(),
            ),
            latest_read=Subquery(
                reviews.annotate(v=Max("date_read")).values("v"),
                output_field=models.DateField(),
            ),
            image_updated_at=Subquery(
                ImageData.objects.filter(book=OuterRef("pk")).values("updated_at")[:1],
                output_field=models.DateTimeField(),
            ),
            works_count=Coalesce(
                Subquery(
                    works.annotate(v=Count("pk")).values("v"),
                    output_field=models.IntegerField(),
                ),
                0,
            ),
        )

    def with_cover(self) -> SearchBookQuerySet:
        """Join the cover's ImageData row without its blobs.

        `thumbnail_url` / `cover_url` only need `updated_at`; without this each
        book costs an extra query that loads both full images. Touching a blob, or
        another relation that wasn't joined, raises instead of loading it.
        """
        listed = self.select_related("book_image").defer(*defer_cover_blobs("book_image"))
        return listed.fetch_mode(models.FETCH_RAISE)

    def purchased(self) -> SearchBookQuerySet:
        return self.filter(purchased_q())

    def owned(self) -> SearchBookQuerySet:
        return self.filter(owned_q())

    def sold(self) -> SearchBookQuerySet:
        return self.filter(sold_q())

    def search(self, q: str | None, reader: int | None) -> t.Any:
        """Books matching the search `q`; its reading terms (#read, #5s, @list, ...) are `reader`'s
        (a user's pk, see `library.access.reader`; None has no reading)."""
        from .services.semantic_search import semantic_matches  # noqa: PLC0415 - it imports this module

        semantic = semantic_matches(self.search_service.semantic_terms(q))
        query, order_by = self.search_service.query(q, semantic, reader)

        queryset = self.with_stats(reader).filter(query)

        # A book's meaning score is its best one over the #about terms that rank (not the negated ones)
        semantic_scores: dict[int, float] = {}
        for text in self.search_service.semantic_ranking_terms(q):
            for pk, score in semantic[text].items():
                semantic_scores[pk] = max(score, semantic_scores.get(pk, score))
        if semantic_scores:
            queryset = queryset.annotate(semantic_score=self.search_service.lookup_sql(semantic_scores, FloatField()))

        match = self.search_service.text_match(q)
        if match:
            ranks = self.search_service.fts_ranks(match)
            queryset = queryset.annotate(search_rank=self.search_service.lookup_sql(ranks, FloatField()))

        # every order ends in the pk, so that equal books keep their places from page to page
        field = order_by.removeprefix("-")  # relevance and random are no columns, and have no direction
        if field == "relevance" and not match and not semantic_scores:
            field = "random"  # nothing to rank by
        slug = self.search_service.ordering_list(q)
        if field == "list" and (slug is None or reader is None):
            field = "random"  # no list to follow

        if field == "list":
            places = ListAssignment.objects.filter(book=OuterRef("pk"), list__slug=slug, list__user_id=reader)
            place = Subquery(places.values("rank")[:1])
            ordered = place.desc(nulls_last=True) if order_by[0] == "-" else place.asc(nulls_last=True)
            return queryset.order_by(ordered, "pk")

        if field == "progress":
            reads = WorkRead.objects.of(reader).filter(work__book=OuterRef("pk")).order_by().values("work__book")
            last = Subquery(reads.annotate(v=Max("date_read")).values("v"), output_field=models.DateField())
            ordered = last.desc(nulls_last=True) if order_by[0] == "-" else last.asc(nulls_last=True)
            return queryset.order_by(ordered, "pk")

        if field == "relevance":
            # Closest in meaning first, then the better text match (bm25 is lower-is-better);
            # books matched only through a filter have neither score
            ranking = []
            if semantic_scores:
                ranking.append(F("semantic_score").desc(nulls_last=True))
            if match:
                ranking.append(F("search_rank").asc(nulls_last=True))
            return queryset.order_by(*ranking, "title", "pk")

        if field == "random":
            # generate random number based on today's date and book id
            # This should produce stable random sorting that changes daily
            day = "(CAST(strftime('%%s', 'now', 'start of day') AS INTEGER) / 86400)"
            shuffled = RawSQL(f'((("library_book"."id" + {day}) * 2654435761) %% 4294967296)', ())
            return queryset.order_by(shuffled, "pk")
        if field == "title":
            ob = Case(
                When(title__iregex=r"^[Tt][Hh][Ee] ", then=Substr("title", 5)),
                When(title__iregex=r"^[Aa] ", then=Substr("title", 3)),
                When(title__iregex=r"^[Aa][Nn] ", then=Substr("title", 4)),
                default="title",
                output_field=CharField(),
            )
            return queryset.order_by(ob.desc() if order_by[0] == "-" else ob.asc(), "pk")

        return queryset.order_by(order_by, "pk")


class Book(models.Model):  # type: ignore[django-manager-missing]  # RankedModel hides ListAssignment from the plugin
    isbn = models.CharField(max_length=20, null=True, blank=True)
    title = models.CharField(max_length=500, null=True, blank=True)
    description = models.TextField(null=True)
    author = models.CharField(max_length=200, null=True, blank=True)
    publisher = models.CharField(max_length=200, null=True, blank=True)
    publish_year = models.IntegerField(null=True, blank=True)
    first_publish_year = models.IntegerField(null=True, blank=True)
    language_code = models.CharField(
        max_length=2,
        null=True,
        blank=True,
        validators=[RegexValidator(r"^[a-z]{2}$", "Use a two-letter lowercase ISO 639-1 code.")],
    )
    number_of_pages = models.PositiveIntegerField(null=True, blank=True)
    goodreads_id = models.CharField(max_length=32, null=True, blank=True)
    image_link = models.CharField(max_length=1000, null=True, blank=True)
    image_border_color = models.CharField(max_length=6, null=True, blank=True)

    purchase_date = models.DateField(null=True)
    purchase_price = models.PositiveIntegerField(null=True)
    sale_date = models.DateField(null=True, blank=True)
    sale_price = models.PositiveIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = SearchBookQuerySet.as_manager()

    class Meta:
        # who may open the library app at all (`webapp/access.py`) and the owner's extras (`library/access.py`),
        # next to the default add/change/delete_book; superusers have every permission
        permissions = [
            ("open_library", "Can open the library"),
            ("view_library_stats", "Can see the library's cost and count stats"),
            ("use_library_api", "Can use the library's GraphQL API"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(language_code__isnull=True)
                    | models.Q(language_code="")
                    | (models.Q(language_code=Lower("language_code")) & models.Q(Exact(Length("language_code"), 2)))
                ),
                name="book_language_code_two_lowercase",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title} by {self.author}"

    @classmethod
    def from_kwargs(cls, **kwargs: t.Any) -> t.Self:
        valid_fields = {f.name for f in cls._meta.fields}
        out = {k: v for k, v in kwargs.items() if k in valid_fields}
        return cls(**out)

    def update_from_kwargs(self, **kwargs: t.Any) -> None:
        """Set the given fields on this instance without saving.

        Like from_kwargs, keys that aren't model fields are ignored. The
        primary key is never touched, so a stray `id` can't redirect a save.
        """
        editable = {f.name for f in self._meta.concrete_fields if not f.primary_key}
        for name, value in kwargs.items():
            if name in editable:
                setattr(self, name, value)

    @property
    def thumbnail_url(self) -> str:
        return self._image_url("library:book_thumbnail")

    @property
    def cover_url(self) -> str:
        return self._image_url("library:book_cover")

    def _image_updated_at(self) -> dt.datetime | None:
        """When the stored image was last replaced, or None without one.

        Uses the `image_updated_at` annotation (see `with_stats`) when there
        is one, so listing books never loads the image row's blobs.
        """
        if "image_updated_at" in self.__dict__:
            updated_at: dt.datetime | None = self.__dict__["image_updated_at"]
            return updated_at
        if hasattr(self, "book_image"):
            return self.book_image.updated_at
        return None

    def _image_url(self, name: str) -> str:
        updated_at = self._image_updated_at()
        if updated_at is None:
            return self.image_link_failover
        # ?v= changes whenever the image is replaced, so browsers can cache
        # the response forever and still pick up a new cover.
        return f"{reverse(name, args=(self.pk,))}?v={int(updated_at.timestamp())}"

    @property
    def image_link_failover(self) -> str:
        if self.image_link:
            return self.image_link
        return f"https://pictures.abebooks.com/isbn/{self.isbn}-nl-300.jpg"

    def has_purchase_info(self) -> bool:
        return bool(self.purchase_date and self.purchase_price)

    def is_owned(self) -> bool:
        return self.purchase_date is not None and self.sale_date is None

    def is_sold(self) -> bool:
        return self.sale_date is not None


def sniff_image_content_type(blob: bytes) -> str:
    """MIME type of the image bytes, defaulting to JPEG if unrecognised."""
    try:
        with Image.open(io.BytesIO(blob)) as img:
            return Image.MIME.get(img.format or "", "image/jpeg")
    except Exception:
        return "image/jpeg"


class ImageData(models.Model):
    book = models.OneToOneField(
        Book,
        primary_key=True,
        related_name="book_image",
        on_delete=models.CASCADE,
    )

    original_image_blob = models.BinaryField()
    thumbnail_image_blob = models.BinaryField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args: t.Any, **kwargs: t.Any) -> None:
        self.generate_thumbnail()
        super().save(*args, **kwargs)

    def generate_thumbnail(self) -> None:
        source = Image.open(io.BytesIO(self.original_image_blob))
        source.thumbnail(THUMBNAIL_BOX)
        rgba = source.convert("RGBA")

        background = Image.new("RGBA", rgba.size, (255, 255, 255))

        alpha_composite = Image.alpha_composite(background, rgba)
        img = alpha_composite.convert("RGB")

        thumb_io = io.BytesIO()
        img.save(thumb_io, format="JPEG")
        self.thumbnail_image_blob = thumb_io.getvalue()


class Review(models.Model):
    """One person's read of a book (each sees only their own: `.objects.of(user)`)."""

    OWNER = "user"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews")
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="reviews")
    date_read = models.DateField()
    rating = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    review = models.TextField(null=True, blank=True)
    # the opened form that logged it, so that the form posted twice logs one read (NULL: not from the form, or older)
    submission = models.CharField(max_length=32, null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = OwnedQuerySet.as_manager()

    class Meta:
        ordering = ["-date_read", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["user", "book", "submission"], name="review_once_per_submission")
        ]
        # keeping one's own reviews, work reads and lists, and seeing one's reading stats (`library/access.py`)
        permissions = [("keep_reading", "Can keep their own reviews, reads and lists")]
        indexes = [
            models.Index(fields=["book", "-date_read"]),
            models.Index(fields=["date_read"]),
        ]

    def __str__(self) -> str:
        return f"{self.book.title} - {self.date_read}"


class WorkQuerySet(models.QuerySet["Work"]):
    def with_reads(self, reader: int | None) -> WorkQuerySet:
        """Annotate `read` and `date_read`: whether and when `reader` (a user's pk, see `library.access.reader`;
        None has read nothing) read each work."""
        reads = WorkRead.objects.of(reader).filter(work=OuterRef("pk"))
        return self.annotate(
            read=Exists(reads), date_read=Subquery(reads.values("date_read")[:1], output_field=models.DateField())
        )


class Work(models.Model):
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="works")
    title = models.CharField(max_length=500, null=False, blank=False)
    number_of_pages = models.PositiveIntegerField(null=True, blank=True)
    # Order within the book (table-of-contents order); ties fall back to id.
    position = models.PositiveIntegerField(default=0)

    objects = WorkQuerySet.as_manager()

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.title}"


class WorkRead(models.Model):
    """One person read a work inside a book (each sees only their own); the date is optional."""

    OWNER = "user"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="work_reads")
    work = models.ForeignKey(Work, on_delete=models.CASCADE, related_name="reads")
    date_read = models.DateField(null=True, blank=True)

    objects = OwnedQuerySet.as_manager()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "work"], name="library_one_read_per_work_and_user")]

    def __str__(self) -> str:
        return f"{self.work} read by {self.user_id}"


def unit_vector_bytes(values: t.Iterable[float]) -> bytes:
    """Float32 bytes of `values` scaled to unit length (a zero vector stays zero)."""
    vector = np.asarray(list(values), dtype=np.float32)
    norm = float(np.linalg.norm(vector))
    if norm > 0:
        vector = vector / norm
    return vector.astype(np.float32).tobytes()


class BookEmbedding(models.Model):
    book = models.OneToOneField(Book, on_delete=models.CASCADE, related_name="embedding")
    # Unit-length float32 array, so cosine similarity is a plain dot product
    vector = models.BinaryField(default=b"")
    model_version = models.CharField(max_length=50)  # Track embedding model used
    # Hash of the embedded text: unchanged text needs no new embedding
    input_hash = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["book"]),
            models.Index(fields=["model_version"]),
        ]

    def __str__(self) -> str:
        return f"Embedding for {self.book.title}"

    def set_vector(self, values: t.Iterable[float]) -> None:
        self.vector = unit_vector_bytes(values)

    @property
    def embedding_vector(self) -> np.ndarray:
        return np.frombuffer(bytes(self.vector), dtype=np.float32)


class BookRecommendation(models.Model):
    class Type(models.TextChoices):
        SEMANTIC = "semantic", "Semantic"
        AUTHOR = "author", "Author"
        GENRE = "genre", "Genre"

    source_book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="generated_recommendations")
    recommended_book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="recommendations")
    similarity_score = models.FloatField()
    recommendation_type = models.CharField(max_length=50, choices=Type.choices, default=Type.SEMANTIC)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ["source_book", "recommended_book"]
        indexes = [
            models.Index(fields=["source_book", "-similarity_score"]),
            models.Index(fields=["recommended_book"]),
        ]

    def __str__(self) -> str:
        return f"{self.source_book.title} -> {self.recommended_book.title} ({self.similarity_score:.3f})"


def new_progress_id() -> str:
    return uuid.uuid4().hex


class TaskProgress(models.Model):
    """A background task somebody started and watches: whose it is and what it has said so far
    (see services/task_progress.py). Its status is that of its Django task result."""

    id = models.CharField(primary_key=True, max_length=32, default=new_progress_id, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="task_progress")
    result_id = models.CharField(max_length=64)  # of the latest attempt: an earlier one writes nothing
    book = models.ForeignKey("Book", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    messages = models.JSONField(default=list)
    error = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class List(models.Model):  # type: ignore[django-manager-missing]  # RankedModel hides ListAssignment from the plugin
    """One person's list of books (each sees only their own: `.objects.of(user)`); the slug is unique per person."""

    OWNER = "user"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="book_lists")
    name = models.CharField(max_length=500, null=False, blank=False)
    slug = models.SlugField(max_length=500, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    books = models.ManyToManyField(Book, through="ListAssignment")

    objects = OwnedQuerySet.as_manager()

    ranked_assignments: builtins.list[ListAssignment]  # set by graphql.types for a query's lists
    # Set by services.lists.lists_with_covers (`book_count` and `cover_assignments` come from the plugin)
    covers: list[Book]

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["user", "slug"], name="library_list_slug_per_user")]

    def __str__(self) -> str:
        return self.name

    def save(self, *args: t.Any, **kwargs: t.Any) -> None:
        self.slug = self._unique_slug()
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = {*kwargs["update_fields"], "slug"}
        super().save(*args, **kwargs)

    def _unique_slug(self) -> str:
        base = slugify(self.name) or "list"
        candidate, n = base, 1
        others = List.objects.filter(user_id=self.user_id).exclude(pk=self.pk)
        while others.filter(slug=candidate).exists():
            n += 1
            candidate = f"{base}-{n}"
        return candidate

    def ordered_assignments(self) -> models.QuerySet[ListAssignment]:
        reviews = Review.objects.filter(book=OuterRef("book"), user_id=self.user_id).order_by().values("book")
        qs: models.QuerySet[ListAssignment] = (
            self.assignments.select_related("book", "book__book_image")
            .defer(*defer_cover_blobs("book__book_image"))
            .annotate(
                avg_rating=Subquery(reviews.annotate(v=Avg("rating")).values("v"), output_field=FloatField()),
                latest_read=Subquery(reviews.annotate(v=Max("date_read")).values("v"), output_field=models.DateField()),
            )
            .order_by("rank")
        )
        return qs


class ListAssignment(RankedModel):
    OWNER = "list__user"

    list = models.ForeignKey(List, on_delete=models.CASCADE, related_name="assignments")
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="list_assignments")
    order_with_respect_to = "list"

    # Set by services.lists.assignments_with_other_lists
    other_lists: builtins.list[List]
    latest_read: dt.date | None  # annotated by List.ordered_assignments

    class Meta(RankedModel.Meta):
        unique_together = ["list", "book"]

    @classmethod
    def from_db(
        cls,
        db: str | None,
        field_names: Collection[str],
        values: Collection[t.Any],
        *,
        fetch_mode: FetchMode | None = None,
    ) -> t.Self:
        """django-lexorank 0.1.4 doesn't take Django 6.1's `fetch_mode`: call it without, then set it."""
        instance: t.Self = super().from_db(db, field_names, values)
        if fetch_mode is not None:
            instance._state.fetch_mode = fetch_mode
        return instance


class ApiToken(models.Model):
    """A key for scripts, to the GraphQL API and the MCP server. Only its SHA-256 hash is stored; the raw key is shown once
    on creation. People tell tokens apart by number and purpose (tokens made before there was one have none)."""

    user = models.ForeignKey("auth.User", on_delete=models.CASCADE, related_name="api_tokens")
    purpose = models.CharField(max_length=100, blank=True, help_text="What uses it, such as “backup script”.")
    key_hash = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    raw_key: str  # only on the instance that `set_new_key` was called on

    def __str__(self) -> str:
        return f"{self.label}, token of {self.user.username}"

    @property
    def label(self) -> str:
        return f"#{self.pk} · {self.purpose}" if self.purpose else f"#{self.pk}"

    @classmethod
    def working(cls) -> models.QuerySet[ApiToken]:
        """The ones `authenticate` accepts."""
        unexpired = models.Q(expires_at=None) | models.Q(expires_at__gt=timezone.now())
        return cls.objects.filter(unexpired, user__is_active=True)

    @classmethod
    def same_purpose(cls, user: t.Any, purpose: str) -> ApiToken | None:
        """A working token `user` already has for `purpose`: there should be one, so that sending a form twice doesn't
        leave a token whose key nobody saw. Ask in the transaction that makes the new one."""
        return cls.working().filter(user=user, purpose__iexact=purpose).first() if purpose else None

    @property
    def is_expired(self) -> bool:
        return self.expires_at is not None and self.expires_at <= timezone.now()

    @staticmethod
    def hash_key(key: str) -> str:
        return hashlib.sha256(key.encode()).hexdigest()

    @classmethod
    def issue(cls, user: t.Any, expires_in_days: int | None = None, purpose: str = "") -> tuple[ApiToken, str]:
        """Create a token for `user` ; returns it with the raw key."""
        token = cls(user=user, purpose=purpose)
        key = token.set_new_key(expires_in_days)
        token.save()
        return token, key

    def set_new_key(self, expires_in_days: int | None = None) -> str:
        """Give an unsaved token its key, and return it: only the hash is saved."""
        self.raw_key = secrets.token_hex(20)
        self.key_hash = self.hash_key(self.raw_key)
        self.expires_at = timezone.now() + dt.timedelta(days=expires_in_days) if expires_in_days else None
        return self.raw_key

    @classmethod
    def authenticate(cls, key: str) -> t.Any | None:
        """The active user owning `key`, or None if unknown, expired or the user is inactive."""
        token = cls.objects.select_related("user").filter(key_hash=cls.hash_key(key)).first()
        if token is None or not token.user.is_active:
            return None
        return None if token.is_expired else token.user
