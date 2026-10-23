import logging
import typing as t

from django import forms
from django.core.validators import RegexValidator

from .models import Review
from .services.ai import ai_enabled

logger = logging.getLogger(__name__)


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs: t.Any) -> None:
        kwargs["format"] = "%Y-%m-%d"
        super().__init__(**kwargs)


class BookForm(forms.Form):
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

    isbn = forms.CharField(
        label="ISBN",
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    def clean_isbn(self) -> str:
        return str(self.cleaned_data.get("isbn", "")).replace("-", "").strip()

    title = forms.CharField(
        max_length=500,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    description = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    author = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    publisher = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    publish_year = forms.IntegerField(
        required=False,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    first_publish_year = forms.IntegerField(
        required=False,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    language_code = forms.CharField(
        max_length=2,
        required=False,
        validators=[RegexValidator(r"^[a-z]{2}$", "Use a two-letter lowercase ISO 639-1 code.")],
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    number_of_pages = forms.IntegerField(
        required=False,
        min_value=1,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    goodreads_id = forms.CharField(
        max_length=32,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    image_link = forms.URLField(
        max_length=1000,
        required=False,
        widget=forms.URLInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    purchase_date = forms.DateField(
        required=False,
        widget=DateInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    purchase_price = forms.IntegerField(
        required=False,
        min_value=0,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    sale_date = forms.DateField(
        required=False,
        widget=DateInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    sale_price = forms.IntegerField(
        required=False,
        min_value=0,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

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
        widget=forms.CheckboxInput(
            attrs={
                "class": "form-check-input",
            }
        ),
    )
    
    improve_description = forms.BooleanField(
        initial=True,
        required=False,
        widget=forms.CheckboxInput(
            attrs={
                "class": "form-check-input",
            }
        ),
    )

    collect_works = forms.BooleanField(
        initial=False,
        required=False,
        widget=forms.CheckboxInput(
            attrs={
                "class": "form-check-input",
            }
        ),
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


class ReviewForm(forms.ModelForm):  # type: ignore[type-arg]  # ModelForm isn't subscriptable at runtime
    class Meta:
        model = Review
        fields = ["date_read", "rating", "review"]
        widgets = {
            "date_read": DateInput(attrs={"class": "form-control form-control-sm"}),
            "rating": forms.NumberInput(
                attrs={"class": "form-control form-control-sm", "min": "1", "max": "5"}
            ),
            "review": forms.Textarea(
                attrs={"class": "form-control form-control-sm", "rows": "3"}
            ),
        }


class WorkForm(forms.Form):
    title = forms.CharField(
        max_length=500,
        required=True,
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
                "placeholder": "Enter work title...",
            }
        ),
    )

    number_of_pages = forms.IntegerField(
        required=False,
        min_value=1,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control form-control-sm",
                "placeholder": "Pages",
            }
        ),
    )

    read = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(
            attrs={
                "class": "form-check-input",
            }
        ),
    )


class ListForm(forms.Form):
    name = forms.CharField(
        max_length=500,
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
                "placeholder": "list name",
            }
        ),
    )

    def clean_name(self) -> str:
        return str(self.cleaned_data["name"]).strip()
