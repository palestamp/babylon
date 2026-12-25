"""MCP tool arguments as Django forms, so a tool checks its arguments with the same forms (and fields) as the pages,
and its JSON input schema is read off the form instead of being written a second time.

A tool's arguments are a form that mixes in `ToolArguments`, usually on top of a page's form:

    class UpdateWorkoutArguments(ToolArguments, WorkoutForm):
        partial = ("name", "note")
        workout = IdField("wo", "workout", lambda user: Workout.objects.of(user))
        position = forms.IntegerField(min_value=1, required=False, help_text="...")

`bind(Arguments, args, user)` gives the cleaned arguments or a `ToolError` that says what is wrong, field by field,
and `schema(Arguments)` the tool's `inputSchema`. An argument the call leaves out is None in the cleaned data
(unless `defaults` gives it a value), so "not given" and "given empty" stay apart; a field in `partial` is required
only when given (a change of one field of several), and `one_of` names arguments of which a call gives at least
one.
"""

import typing as t
from collections.abc import Callable

from django import forms
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.db.models import Model, QuerySet

from .registry import Args, ToolError


class IdField(forms.Field):
    """A row by its tool id ("wo12", or the bare number), looked up only among `scope(user)`: what the caller may
    see. Another person's row is not found, like one that doesn't exist."""

    def __init__(self, prefix: str, what: str, scope: Callable[[t.Any], QuerySet[t.Any]], **kwargs: t.Any) -> None:
        kwargs.setdefault("help_text", f"The {what}, e.g. {prefix}12.")
        super().__init__(**kwargs)
        self.prefix, self.what, self.scope = prefix, what, scope
        self.queryset: QuerySet[t.Any] | None = None  # set for the caller by `ToolArguments`

    def to_python(self, value: t.Any) -> Model | None:
        if value in self.empty_values:
            return None
        text = str(value).strip().lower() if isinstance(value, (str, int)) and not isinstance(value, bool) else ""
        number = text.removeprefix(self.prefix)
        if not number.isdigit():
            raise ValidationError(f'Expected an id like "{self.prefix}12", not "{value}".', code="invalid")
        assert self.queryset is not None, "bound through ToolArguments"
        found: Model | None = self.queryset.filter(pk=int(number)).first()
        if found is None:
            raise ValidationError(f"You have no {self.what} {self.prefix}{number}.", code="invalid_choice")
        return found


class IdListField(forms.Field):
    """A list of tool ids, cleaned to their numbers; whether the rows exist is for whoever uses them to say."""

    def __init__(self, prefix: str, **kwargs: t.Any) -> None:
        super().__init__(**kwargs)
        self.prefix = prefix

    def to_python(self, value: t.Any) -> list[int]:
        if value is None:
            return []
        ids = (
            [str(item).strip().lower().removeprefix(self.prefix) for item in value] if isinstance(value, list) else [""]
        )
        if not all(number.isdecimal() for number in ids):
            raise ValidationError(f'Give a list of ids like "{self.prefix}12".', code="invalid")
        return [int(number) for number in ids]


class RowsField(forms.Field):
    """A list of objects, each checked by `form` (a page's row form); `repeat` names an extra key that repeats a row
    (1 to `max_repeat` times), and `defaults` fill keys a row leaves out. Cleans to the rows' cleaned data."""

    def __init__(
        self,
        form: type[forms.BaseForm],
        *,
        max_rows: int,
        repeat: str | None = None,
        max_repeat: int = 1,
        defaults: Args | None = None,
        **kwargs: t.Any,
    ) -> None:
        super().__init__(**kwargs)
        self.form, self.max_rows, self.repeat, self.max_repeat = form, max_rows, repeat, max_repeat
        self.defaults = defaults or {}
        self.user: t.Any = None  # the caller, set by `ToolArguments`: whose rows an `IdField` of a row may name

    def to_python(self, value: t.Any) -> list[dict[str, t.Any]] | None:
        if value is None:
            return None
        if not isinstance(value, list) or not value or not all(isinstance(row, dict) for row in value):
            raise ValidationError("Give a list of objects, at least one.", code="invalid")
        rows: list[dict[str, t.Any]] = []
        for number, row in enumerate(value, start=1):
            form = self.form({**self.defaults, **row})
            _scope(form, self.user)
            if not form.is_valid():
                raise ValidationError(f"Row {number}: {_problems(form)}", code="invalid")
            times = row.get(self.repeat, 1) if self.repeat else 1
            if isinstance(times, bool) or not isinstance(times, int) or not 1 <= times <= self.max_repeat:
                raise ValidationError(f'Row {number}: "{self.repeat}" is from 1 to {self.max_repeat}.', code="invalid")
            rows += [form.cleaned_data] * times
        if len(rows) > self.max_rows:
            raise ValidationError(f"At most {self.max_rows} rows.", code="max_rows")
        return rows


def _scope(form: forms.BaseForm, user: t.Any) -> None:
    """Let a form's ids name only the rows this caller may see (also in the rows of a `RowsField`)."""
    for field in form.fields.values():
        if isinstance(field, IdField):
            field.queryset = field.scope(user)
        elif isinstance(field, RowsField):
            field.user = user


class ToolArguments(forms.BaseForm):
    """Mix in first, on a `forms.Form` or a page's form: the form bound to a call's arguments, for `user`."""

    partial: t.ClassVar[tuple[str, ...]] = ()
    defaults: t.ClassVar[Args] = {}
    one_of: t.ClassVar[tuple[str, ...]] = ()  # a call must give at least one of these (a change of what?)

    def __init__(self, args: Args, user: t.Any) -> None:
        given = {key: value for key, value in args.items() if value is not None}
        super().__init__(data={**self.defaults, **given})
        self.user = user
        self.given = frozenset(given)
        for name, field in self.fields.items():
            if name in self.partial:
                field.required = False
        _scope(self, user)

    def clean(self) -> dict[str, t.Any]:
        cleaned = super().clean() or {}
        for name, field in self.fields.items():
            if name not in self.data:
                cleaned.pop(name, None)  # left out: None to the tool, and no model field set from it
            elif (
                name in self.partial and _fields(type(self))[name].required and cleaned.get(name) in field.empty_values
            ):
                self.add_error(name, ValidationError(field.error_messages["required"], code="required"))
        given = [name for name in self.one_of if cleaned.get(name) not in (None, False) or name in self.errors]
        if self.one_of and not given:
            raise ValidationError("Give " + " or ".join(f'"{name}"' for name in self.one_of) + ".", code="one_of")
        return cleaned


def _problems(form: forms.BaseForm) -> str:
    return " ".join(
        str(message) if field == NON_FIELD_ERRORS else f'"{field}": {message}'
        for field, messages in form.errors.items()
        for message in messages
    )


def bind(arguments: type[ToolArguments], args: Args, user: t.Any) -> dict[str, t.Any]:
    """The call's arguments cleaned by `arguments`, or a ToolError saying what is wrong with each."""
    form = arguments(args, user)
    if not form.is_valid():
        raise ToolError(_problems(form))
    return {name: form.cleaned_data.get(name) for name in form.fields}


def _fields(form: type[forms.BaseForm]) -> dict[str, forms.Field]:
    """A form class's fields (`base_fields`, which Django's metaclass sets and the stubs don't declare)."""
    return t.cast(dict[str, forms.Field], vars(form)["base_fields"])


def _choices(field: forms.ChoiceField) -> list[str]:
    return [str(value) for value, _ in t.cast(list[tuple[object, object]], field.choices) if value != ""]


def _property(field: forms.Field, default: object = None) -> dict[str, t.Any]:
    spec: dict[str, t.Any]
    if isinstance(field, RowsField):
        items = _object(field.form)
        if field.repeat:
            items["properties"][field.repeat] = {"type": "integer", "minimum": 1, "maximum": field.max_repeat}
        items["required"] = [name for name in items["required"] if name not in field.defaults]
        spec = {"type": "array", "minItems": 1, "maxItems": field.max_rows, "items": items}
    elif isinstance(field, IdField):
        spec = {"type": "string"}
    elif isinstance(field, IdListField):
        spec = {"type": "array", "items": {"type": "string"}}
    elif isinstance(field, forms.MultipleChoiceField):
        spec = {"type": "array", "items": {"type": "string", "enum": _choices(field)}}
    elif isinstance(field, forms.ChoiceField):
        spec = {"type": "string", "enum": _choices(field)}
    elif isinstance(field, forms.BooleanField):
        spec = {"type": "boolean"}
    elif isinstance(field, forms.IntegerField):
        spec = {"type": "integer"}
        if field.min_value is not None:
            spec["minimum"] = field.min_value
        if field.max_value is not None:
            spec["maximum"] = field.max_value
    else:
        spec = {"type": "string"}
        if isinstance(field, forms.CharField) and field.max_length:
            spec["maxLength"] = field.max_length
    if field.help_text:
        spec["description"] = str(field.help_text)
    if default is not None:
        spec["default"] = default
    return spec


def _object(
    form: type[forms.BaseForm], partial: tuple[str, ...] = (), defaults: Args | None = None
) -> dict[str, t.Any]:
    defaults = defaults or {}
    fields = _fields(form)
    return {
        "type": "object",
        "properties": {name: _property(field, defaults.get(name)) for name, field in fields.items()},
        "required": [
            name for name, field in fields.items() if field.required and name not in partial and name not in defaults
        ],
    }


def schema(arguments: type[ToolArguments]) -> dict[str, t.Any]:
    """The tool's JSON input schema, read off its arguments form: types, limits, choices, help texts, required."""
    return _object(arguments, arguments.partial, arguments.defaults)
