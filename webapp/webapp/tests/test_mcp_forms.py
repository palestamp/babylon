"""MCP tool arguments as forms: binding a call, the fields a tool adds, and the input schema read off the form."""

import typing as t

from django import forms
from django.contrib.auth.models import User
from django.test import TestCase

from webapp.mcp_server.forms import IdField, IdListField, RowsField, ToolArguments, bind, schema
from webapp.mcp_server.registry import ToolError


class RowForm(forms.Form):
    kind = forms.ChoiceField(choices=[("a", "A"), ("b", "B")])
    size = forms.IntegerField(min_value=1, max_value=9)


def _others(user: t.Any) -> t.Any:
    """The accounts a caller may name: here everybody but themselves, to show the scope is the caller's."""
    return User.objects.exclude(pk=user.pk)


class Arguments(ToolArguments, forms.Form):
    partial = ("title",)
    defaults: t.ClassVar[dict[str, t.Any]] = {"colour": "red"}
    one_of = ("title", "rows")

    person = IdField("u", "person", _others)
    title = forms.CharField(max_length=5, help_text="Short.")
    colour = forms.ChoiceField(choices=[("red", "Red"), ("blue", "Blue")])
    tags = forms.MultipleChoiceField(choices=[("x", "X"), ("y", "Y")], required=False)
    loud = forms.BooleanField(required=False)
    friends = IdListField("u", required=False)
    rows = RowsField(RowForm, max_rows=4, repeat="count", max_repeat=3, defaults={"kind": "a"}, required=False)


class BindTests(TestCase):
    def setUp(self) -> None:
        self.me = User.objects.create_user("me")
        self.other = User.objects.create_user("other")

    def bind(self, **args: t.Any) -> dict[str, t.Any]:
        return bind(Arguments, {"person": f"u{self.other.pk}", **args}, self.me)

    def refused(self, **args: t.Any) -> str:
        with self.assertRaises(ToolError) as caught:
            self.bind(**args)
        return str(caught.exception)

    def test_what_a_call_leaves_out_is_none_or_its_default(self) -> None:
        data = self.bind(title="Hi")

        self.assertEqual(data["person"], self.other)
        self.assertEqual((data["title"], data["colour"]), ("Hi", "red"))
        self.assertEqual((data["tags"], data["loud"], data["rows"]), (None, None, None))
        self.assertEqual(self.bind(title="Hi", tags=[], loud=False)["tags"], [])

    def test_ids_are_read_and_found_only_in_the_callers_scope(self) -> None:
        self.assertEqual(self.bind(person=str(self.other.pk), title="Hi")["person"], self.other)
        self.assertIn('Expected an id like "u12", not "me"', self.refused(person="me", title="Hi"))
        self.assertIn(f"You have no person u{self.me.pk}", self.refused(person=f"u{self.me.pk}", title="Hi"))

    def test_a_list_of_ids_is_read_as_numbers(self) -> None:
        self.assertEqual(self.bind(friends=["u3", 4], title="Hi")["friends"], [3, 4])
        for wrong in ("u3", ["me"], [None]):
            self.assertIn('"friends": Give a list of ids like "u12"', self.refused(friends=wrong, title="Hi"))

    def test_a_partial_field_is_required_only_when_given(self) -> None:
        self.assertIn('"title": This field is required.', self.refused(title="  ", loud=True))
        self.assertIn('"title": Ensure this value has at most 5', self.refused(title="Too long"))

    def test_one_of_names_what_is_missing_unless_one_already_failed(self) -> None:
        self.assertEqual(self.refused(loud=True), 'Give "title" or "rows".')
        self.assertNotIn("Give", self.refused(rows=[{"size": 0}]))

    def test_rows_are_checked_by_their_form_and_repeated(self) -> None:
        rows = self.bind(rows=[{"size": 2, "count": 2}, {"kind": "b", "size": 3}])["rows"]

        self.assertEqual(rows, [{"kind": "a", "size": 2}] * 2 + [{"kind": "b", "size": 3}])
        self.assertIn(
            'Row 2: "size": Ensure this value is less than or equal to 9',
            self.refused(rows=[{"size": 1}, {"size": 10}]),
        )
        self.assertIn('"count" is from 1 to 3', self.refused(rows=[{"size": 1, "count": 4}]))
        self.assertIn("At most 4 rows", self.refused(rows=[{"size": 1, "count": 3}] * 2))
        self.assertIn("Give a list of objects", self.refused(rows=[]))


class SchemaTests(TestCase):
    def test_the_schema_is_read_off_the_form(self) -> None:
        spec = schema(Arguments)
        properties = spec["properties"]

        self.assertEqual(spec["required"], ["person"])  # title is partial, colour has a default
        self.assertEqual(properties["person"], {"type": "string", "description": "The person, e.g. u12."})
        self.assertEqual(properties["title"], {"type": "string", "maxLength": 5, "description": "Short."})
        self.assertEqual(properties["colour"], {"type": "string", "enum": ["red", "blue"], "default": "red"})
        self.assertEqual(properties["tags"], {"type": "array", "items": {"type": "string", "enum": ["x", "y"]}})
        self.assertEqual(properties["loud"], {"type": "boolean"})
        self.assertEqual(properties["friends"], {"type": "array", "items": {"type": "string"}})
        rows = properties["rows"]
        self.assertEqual((rows["type"], rows["minItems"], rows["maxItems"]), ("array", 1, 4))
        self.assertEqual(
            rows["items"],
            {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["a", "b"]},
                    "size": {"type": "integer", "minimum": 1, "maximum": 9},
                    "count": {"type": "integer", "minimum": 1, "maximum": 3},
                },
                "required": ["size"],  # kind has a default
            },
        )
