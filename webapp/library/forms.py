import json
import logging
import typing as t
from decimal import Decimal
from uuid import uuid4

from django import forms
from django.core.validators import MinValueValidator
from django.utils import timezone

from webapp.forms import BootstrapFormMixin, DateInput

from .models import Book, Review, Work
from .services import isbn
from .services.ai import ai_enabled

logger = logging.getLogger(__name__)


class EurosField(forms.DecimalField):
    """An amount typed in euros and kept in whole cents, the unit of the database, GraphQL and the stats."""

    def __init__(self, **kwargs: t.Any) -> None:
        super().__init__(min_value=0, max_digits=8, decimal_places=2, **kwargs)

    def prepare_value(self, value: t.Any) -> t.Any:
        # what is saved (cents) is shown as euros; what was typed is shown as it was
        return f"{Decimal(value) / 100:.2f}" if isinstance(value, int) else value

    def clean(self, value: t.Any) -> int | None:
        euros = super().clean(value)
        return None if euros is None else int(euros * 100)

    def has_changed(self, initial: t.Any, data: t.Any) -> bool:
        return super().has_changed(self.to_python(self.prepare_value(initial)), data)


class BookForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]  # ModelForm isn't subscriptable at runtime
    purchase_price = EurosField(label="Purchase price (€)", required=False)
    sale_price = EurosField(label="Sale price (€)", required=False)

    section_id_fields = {
        "isbn",
        "goodreads_id",
    }

    section_optional_fields = {
        "title",
        "description",
        "author",
        "publisher",
        "publish_year",
        "first_publish_year",
        "language_code",
        "number_of_pages",
        "image_link",
    }

    section_purchase_fields = {
        "purchase_date",
        "purchase_price",
    }

    section_sale_fields = {
        "sale_date",
        "sale_price",
    }

    class Meta:
        model = Book
        fields = [
            "isbn",
            "title",
            "description",
            "author",
            "publisher",
            "publish_year",
            "first_publish_year",
            "language_code",
            "number_of_pages",
            "goodreads_id",
            "image_link",
            "purchase_date",
            "purchase_price",
            "sale_date",
            "sale_price",
        ]
        labels = {"isbn": "ISBN"}
        widgets = {
            "purchase_date": DateInput,
            "sale_date": DateInput,
        }
        field_classes = {"image_link": forms.URLField}

    def __init__(self, *args: t.Any, **kwargs: t.Any) -> None:
        super().__init__(*args, **kwargs)
        # The model allows these to be NULL but doesn't mark them blank.
        for name in ("description", "purchase_date"):
            self.fields[name].required = False
        # Blank text is stored as "", not NULL, as before.
        for field in self.fields.values():
            if isinstance(field, forms.CharField):
                field.empty_value = ""
        self.fields["number_of_pages"].widget.attrs["min"] = 1
        self.fields["number_of_pages"].validators.append(MinValueValidator(1))

    def clean_isbn(self) -> str:
        return isbn.clean(str(self.cleaned_data.get("isbn") or ""))

    def clean(self) -> dict[str, t.Any]:
        cleaned = super().clean() or {}
        sale_date = cleaned.get("sale_date")
        sale_price = cleaned.get("sale_price")
        purchase_date = cleaned.get("purchase_date")

        if sale_date is None and sale_price is None:
            return cleaned
        if sale_date is None or sale_price is None:
            raise forms.ValidationError("Sale date and sale price must be set together.")
        if purchase_date is None:
            raise forms.ValidationError("A book must be purchased before it can be sold.")
        if sale_date < purchase_date:
            raise forms.ValidationError("Sale date cannot be before the purchase date.")
        return cleaned


class BookEditForm(BookForm):
    """Editing a book: it remembers which version of the book it was opened on, and what it showed then."""

    revision = forms.CharField(required=False, widget=forms.HiddenInput)
    original = forms.CharField(required=False, widget=forms.HiddenInput)

    @classmethod
    def opened(cls, book: Book) -> BookEditForm:
        shown = cls(instance=book)
        return cls(
            instance=book,
            initial={"revision": book.updated_at.isoformat(), "original": json.dumps(shown.shown_values())},
        )

    def shown_values(self) -> dict[str, str]:
        """Every field of the book as the page writes it."""
        values = {}
        for name in BookForm.base_fields:
            bound = self[name]
            written = bound.field.widget.format_value(bound.value())
            if isinstance(written, list):  # a select's
                written = written[0] if written else ""
            values[name] = _text(written)
        return values

    @classmethod
    def reconciled(cls, book: Book, posted: t.Mapping[str, str]) -> tuple[BookEditForm, dict[str, str]]:
        """A form to choose from, after `book` changed under the `posted` one: your own edits stay, every other
        field shows what is saved now. The second value is what is saved, for the fields where your draft differs."""
        saved = cls(instance=book).shown_values()
        try:
            original = dict(json.loads(posted.get("original", "")))
        except ValueError, TypeError:
            original = {}  # unknown: what differs counts as yours, so that nothing you typed is lost
        data, differing = {}, {}
        for name, now in saved.items():
            mine = _text(posted.get(name))
            edited = mine != original.get(name)
            data[name] = mine if edited else now
            if edited and mine != now:
                differing[name] = now
        data |= {"revision": book.updated_at.isoformat(), "original": json.dumps(saved)}
        return cls(data, instance=book), differing


def _text(value: object) -> str:
    return "" if value is None else str(value).replace("\r\n", "\n").strip()


class NewBookForm(BookForm):
    section_form_options = {"collect_missing_attributes", "improve_description", "collect_works", "another_copy"}

    collect_missing_attributes = forms.BooleanField(
        initial=True,
        required=False,
    )

    improve_description = forms.BooleanField(
        initial=True,
        required=False,
    )

    collect_works = forms.BooleanField(
        initial=False,
        required=False,
    )

    another_copy = forms.BooleanField(label="Add even if it seems to be here already", required=False)

    # one per opened form: the same form posted twice is one submission
    submission = forms.CharField(required=False, max_length=32, widget=forms.HiddenInput)

    def clean(self) -> dict[str, t.Any]:
        cleaned = super().clean()
        looked_up = cleaned.get("collect_missing_attributes") and (cleaned.get("isbn") or cleaned.get("goodreads_id"))
        if not looked_up and not cleaned.get("title") and "title" not in self.errors:
            raise forms.ValidationError("Enter a title, or an ISBN or Goodreads id to look it up by.")
        return cleaned

    def folded_has_errors(self) -> bool:
        """Whether a field the page keeps folded away has an error."""
        return any(name in self.errors for name in self.section_optional_fields - {"title"})

    def focus_first_error(self) -> None:
        for field in self.visible_fields():
            if field.errors:
                field.field.widget.attrs["autofocus"] = True
                return
        if self.errors:
            self.fields["title"].widget.attrs["autofocus"] = True

    def can_collect_missing_attributes(self) -> bool:
        return bool(
            self.cleaned_data["collect_missing_attributes"]
            and (self.cleaned_data["isbn"] or self.cleaned_data["goodreads_id"])
        )

    def can_improve_description(self) -> bool:
        return bool(self.cleaned_data["improve_description"])

    def __init__(self, *args: t.Any, **kwargs: t.Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["submission"].initial = uuid4().hex
        if not ai_enabled():
            field = self.fields["improve_description"]
            field.initial = False
            field.disabled = True
            field.label = "Improve description (needs OPENAI_API_KEY)"

    def can_collect_works(self) -> bool:
        return bool(self.cleaned_data["collect_works"])


class ReviewForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]
    """One read of a book, a date alone being enough."""

    class Meta:
        model = Review
        fields = ["date_read", "rating", "review"]
        labels = {"date_read": "Finished on", "rating": "Rating, 1 to 5 (optional)", "review": "Notes (optional)"}
        widgets = {
            "date_read": DateInput,
            "rating": forms.NumberInput(attrs={"min": "1", "max": "5"}),
            "review": forms.Textarea(attrs={"rows": "3"}),
        }


class NewReviewForm(ReviewForm):
    # one per opened form: the same form posted twice is one read
    submission = forms.CharField(required=False, max_length=32, widget=forms.HiddenInput)

    def __init__(self, *args: t.Any, **kwargs: t.Any) -> None:
        super().__init__(*args, **kwargs)
        self.initial.setdefault("submission", uuid4().hex)
        if not self.initial.get("date_read"):
            self.initial["date_read"] = timezone.localdate()


class WorkForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]
    # read by whoever adds it (a `WorkRead`, kept only for someone who keeps reading)
    read = forms.BooleanField(required=False)

    class Meta:
        model = Work
        fields = ["title", "number_of_pages"]
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": "Enter work title...", "aria-label": "Title of the work"}),
            "number_of_pages": forms.NumberInput(
                attrs={"placeholder": "Pages", "aria-label": "Its number of pages", "min": 1}
            ),
        }

    def __init__(self, *args: t.Any, **kwargs: t.Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["number_of_pages"].validators.append(MinValueValidator(1))


class ListForm(BootstrapFormMixin, forms.Form):
    name = forms.CharField(
        max_length=500,
        widget=forms.TextInput(attrs={"placeholder": "list name", "aria-label": "Name of the list"}),
    )

    def clean_name(self) -> str:
        return str(self.cleaned_data["name"]).strip()
