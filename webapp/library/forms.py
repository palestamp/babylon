import logging

from django import forms

logger = logging.getLogger(__name__)


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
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

    def clean_isbn(self):
        return self.cleaned_data.get("isbn", "").replace("-", "").strip()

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


class NewBookForm(BookForm):
    section_form_options = {"collect_missing_attributes", "trigger_price_update"}

    collect_missing_attributes = forms.BooleanField(
        initial=True,
        required=False,
        widget=forms.CheckboxInput(
            attrs={
                "class": "form-check-input",
            }
        ),
    )

    trigger_price_update = forms.BooleanField(
        initial=True,
        required=False,
        widget=forms.CheckboxInput(
            attrs={
                "class": "form-check-input",
            }
        ),
    )

    def can_collect_missing_attributes(self):
        return self.cleaned_data["collect_missing_attributes"] and (
            self.cleaned_data["isbn"] or self.cleaned_data["goodreads_id"]
        )

    def can_trigger_price_update(self):
        return self.cleaned_data["trigger_price_update"] and self.cleaned_data["isbn"]


class NewPriceUpdateForm(forms.Form):
    min_total_price = forms.IntegerField(
        min_value=0,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    avg_total_price = forms.IntegerField(
        min_value=0,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )


class ReviewForm(forms.Form):
    date_read = forms.DateField(
        required=True,
        widget=DateInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

    rating = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=5,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control form-control-sm",
                "min": "1",
                "max": "5",
            }
        ),
    )

    review = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-control form-control-sm",
                "rows": "3",
            }
        ),
    )
