"""Form pieces shared by every app: a date widget and the Bootstrap classes."""

import typing as t

from django import forms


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
