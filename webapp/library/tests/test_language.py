from unittest.mock import Mock

from django.test import TestCase


class LanguageCodeMigrationTests(TestCase):
    def test_stray_values_are_normalised(self):
        from importlib import import_module

        # The CheckConstraint rejects such rows now, so feed the migration a stub.
        rows = [
            Mock(pk=i, language_code=code) for i, code in enumerate(["RU", "ру", "Dutch; Flemish", "Portuguese", "en"])
        ]
        updated: dict[int, str | None] = {}
        book_model = Mock()
        book_model.objects.exclude.return_value.exclude.return_value = rows
        book_model.objects.filter.side_effect = lambda pk: Mock(
            update=lambda language_code: updated.__setitem__(pk, language_code)
        )
        apps = Mock(get_model=Mock(return_value=book_model))
        import_module("library.migrations.0027_normalize_language_codes").normalize_language_codes(apps, None)
        self.assertEqual(updated, {0: "ru", 1: "ru", 2: "nl", 3: "pt"})


class LanguageConstraintTests(TestCase):
    def test_db_rejects_raw_language_values(self):
        from django.db import IntegrityError, transaction

        from library.models import Book

        for bad in ["EN", "eng", "e"]:
            with self.subTest(bad=bad), self.assertRaises(IntegrityError), transaction.atomic():
                Book(title="B", author="A", language_code=bad).save()
        for ok in [None, "", "en"]:
            Book(title="B", author="A", language_code=ok).save()

    def test_model_validation_rejects_non_iso_codes(self):
        from django.core.exceptions import ValidationError

        from library.models import Book

        for bad in ["EN", "/l", "eng"]:
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                Book._meta.get_field("language_code").clean(bad, None)


class ToLanguageCodeTests(TestCase):
    def test_names_and_codes(self):
        from library.populate.models import to_language_code

        cases = {
            "Armenian": "hy",
            "Bengali": "bn",
            "Slovenian": "sl",
            "Belarusian": "be",
            "/languages/fre": "fr",
            "German": "de",
            "Dutch": "nl",
            "English": "en",
            "Russian": "ru",
            "/languages/eng": "en",
            "/languages/rus": "ru",
            "rus": "ru",
            "EN": "en",
            " fr ": "fr",
            "Klingon": None,
            "": None,
            None: None,
            "Renglish": None,
            "/languages/xxx": None,
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(to_language_code(raw), expected)

    def test_unknown_is_logged(self):
        from library.populate.models import to_language_code

        with self.assertLogs("library.populate.models", "WARNING"):
            to_language_code("Klingon")
