import logging
import typing as t

from django import forms
from django.core.validators import MinValueValidator

from .models import Book, Review, Work
from .services.ai import ai_enabled

logger = logging.getLogger(__name__)


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs: t.Any) -> None:
        kwargs["format"] = "%Y-%m-%d"
        super().__init__(**kwargs)


class BootstrapFormMixin:
    """Give every widget its Bootstrap 4 class once, instead of per field."""

    fields: dict[str, forms.Field]

    def __init__(self, *args: t.Any, **kwargs: t.Any) -> None:
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.HiddenInput):
                continue
            css = "form-check-input" if isinstance(widget, forms.CheckboxInput) else "form-control form-control-sm"
            widget.attrs["class"] = f"{widget.attrs.get('class', '')} {css}".strip()


class BookForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]  # ModelForm isn't subscriptable at runtime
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
        for name in ("description", "purchase_date", "purchase_price"):
            self.fields[name].required = False
        # Blank text is stored as "", not NULL, as before.
        for field in self.fields.values():
            if isinstance(field, forms.CharField):
                field.empty_value = ""
        self.fields["number_of_pages"].widget.attrs["min"] = 1
        self.fields["number_of_pages"].validators.append(MinValueValidator(1))

    def clean_isbn(self) -> str:
        return str(self.cleaned_data.get("isbn") or "").replace("-", "").strip()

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


class NewBookForm(BookForm):
    section_form_options = {"collect_missing_attributes", "improve_description", "collect_works"}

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

    notification_channel_id = forms.CharField(
        required=False,
        widget=forms.HiddenInput(),
    )

    def can_collect_missing_attributes(self) -> bool:
        return bool(
            self.cleaned_data["collect_missing_attributes"]
            and (self.cleaned_data["isbn"] or self.cleaned_data["goodreads_id"])
        )

    def can_improve_description(self) -> bool:
        return bool(self.cleaned_data["improve_description"])

    def __init__(self, *args: t.Any, **kwargs: t.Any) -> None:
        super().__init__(*args, **kwargs)
        if not ai_enabled():
            field = self.fields["improve_description"]
            field.initial = False
            field.disabled = True
            field.label = "Improve description (needs OPENAI_API_KEY)"

    def can_collect_works(self) -> bool:
        return bool(self.cleaned_data["collect_works"])


class ReviewForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]
    class Meta:
        model = Review
        fields = ["date_read", "rating", "review"]
        widgets = {
            "date_read": DateInput,
            "rating": forms.NumberInput(attrs={"min": "1", "max": "5"}),
            "review": forms.Textarea(attrs={"rows": "3"}),
        }


class WorkForm(BootstrapFormMixin, forms.ModelForm):  # type: ignore[type-arg]
    class Meta:
        model = Work
        fields = ["title", "number_of_pages", "read"]
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": "Enter work title..."}),
            "number_of_pages": forms.NumberInput(attrs={"placeholder": "Pages", "min": 1}),
        }

    def __init__(self, *args: t.Any, **kwargs: t.Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["number_of_pages"].validators.append(MinValueValidator(1))


class ListForm(BootstrapFormMixin, forms.Form):
    name = forms.CharField(
        max_length=500,
        widget=forms.TextInput(attrs={"placeholder": "list name"}),
    )

    def clean_name(self) -> str:
        return str(self.cleaned_data["name"]).strip()
