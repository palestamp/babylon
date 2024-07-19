from django.forms import ModelForm

from .models import Book


class BookForm(ModelForm):
    class Meta:
        model = Book
        fields = "__all__"


class ISBNForm(ModelForm):
    class Meta:
        model = Book
        fields = ["isbn"]
