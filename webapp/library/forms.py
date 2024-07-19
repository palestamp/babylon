from django import forms

from .models import Book


class BookForm(forms.Form):
    isbn = forms.CharField(
        label="isbn",
        max_length=13,
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )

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
        min_value=1,
        widget=forms.NumberInput(
            attrs={
                "class": "form-control form-control-sm",
            }
        ),
    )
    first_publish_year = forms.IntegerField(
        required=False,
        min_value=1,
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
