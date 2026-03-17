from django import forms


class ActivityForm(forms.Form):
    name = forms.CharField(
        max_length=256,
        widget=forms.TextInput(attrs={"class": "form-control form-control-sm"}),
    )
