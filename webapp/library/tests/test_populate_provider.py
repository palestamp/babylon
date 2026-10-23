from unittest.mock import MagicMock

from django.test import SimpleTestCase

from library.populate import BookInfoProvider
from library.populate.models import BookInfo, to_language_code


def make_provider(
    openlibrary: BookInfo | None, goodreads: BookInfo | None = None
) -> tuple[BookInfoProvider, MagicMock, MagicMock, MagicMock]:
    """The provider plus its notifier and the mocked Open Library and Goodreads clients."""
    notifier, ol, gr = MagicMock(), MagicMock(), MagicMock()
    ol.get_book_info.return_value = openlibrary
    gr.get_book_info.return_value = goodreads
    provider = BookInfoProvider(notifier)
    provider.openlibrary = ol
    provider.goodreads = gr
    return provider, notifier, ol, gr


class BookInfoMergeTests(SimpleTestCase):
    def test_fills_only_empty_fields(self) -> None:
        a = BookInfo(title="Dune", number_of_pages=None, author="")
        b = BookInfo(title="Other", number_of_pages=412, author="Frank Herbert")
        merged = a.merge_fields_if_none(b)
        self.assertEqual(merged.title, "Dune")
        self.assertEqual(merged.number_of_pages, 412)
        self.assertEqual(merged.author, "Frank Herbert")

    def test_as_dict_has_every_field(self) -> None:
        self.assertEqual(BookInfo(isbn="1").as_dict()["isbn"], "1")
        self.assertIn("image_link", BookInfo().as_dict())


class LanguageCodeTests(SimpleTestCase):
    def test_names_and_codes(self) -> None:
        self.assertEqual(to_language_code("English"), "en")
        self.assertEqual(to_language_code("rus"), "ru")
        self.assertEqual(to_language_code("fr"), "fr")

    def test_unknown_or_empty_is_none(self) -> None:
        self.assertIsNone(to_language_code("Klingon"))
        self.assertIsNone(to_language_code(None))
        self.assertIsNone(to_language_code(""))


class BookInfoProviderTests(SimpleTestCase):
    def test_no_inputs_returns_none_without_lookups(self) -> None:
        provider, notifier, ol, gr = make_provider(None)
        self.assertIsNone(provider.get_book_info(None))
        ol.get_book_info.assert_not_called()
        gr.get_book_info.assert_not_called()
        notifier.write.assert_not_called()

    def test_isbn_only_uses_open_library(self) -> None:
        provider, _, ol, gr = make_provider(BookInfo(title="Dune"))
        info = provider.get_book_info("978")
        assert info is not None
        self.assertEqual(info.title, "Dune")
        gr.get_book_info.assert_not_called()

    def test_goodreads_id_from_open_library_is_followed_and_wins(self) -> None:
        provider, notifier, ol, gr = make_provider(
            BookInfo(title="OL title", goodreads_id="42", number_of_pages=300),
            BookInfo(title="GR title", number_of_pages=None),
        )
        info = provider.get_book_info("978")
        assert info is not None
        gr.get_book_info.assert_called_once_with("42")
        self.assertEqual(info.title, "GR title")
        self.assertEqual(info.number_of_pages, 300)
        self.assertEqual(notifier.write.call_count, 2)

    def test_explicit_goodreads_id_without_isbn(self) -> None:
        provider, _, ol, gr = make_provider(None, BookInfo(title="GR"))
        info = provider.get_book_info(None, goodreads_id=7)
        assert info is not None
        self.assertEqual(info.title, "GR")
        ol.get_book_info.assert_not_called()
