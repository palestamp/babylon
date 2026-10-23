from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class FullTextSearchTests(TestCase):
    def setUp(self):
        from library.models import Book

        self.Book = Book

    def book(self, title, author="Someone", description="", **fields):
        b = self.Book(title=title, author=author, description=description, **fields)
        b.save(image_link_changed=False, generate_embedding=False)
        return b

    def titles(self, query):
        return [b.title for b in self.Book.objects.search(query)]

    def test_quoted_phrase_matches_the_words_together(self):
        self.book("The Road")
        self.book("Road to the Sea")
        self.assertEqual(self.titles('"the road"'), ["The Road"])

    def test_ignores_case_in_cyrillic(self):
        self.book("Мастер и Маргарита")
        self.assertEqual(self.titles("МАСТЕР"), ["Мастер и Маргарита"])

    def test_ignores_accents(self):
        self.book("Gödel, Escher, Bach")
        self.book("Pedro Páramo")
        self.assertEqual(self.titles("godel"), ["Gödel, Escher, Bach"])
        self.assertEqual(self.titles("paramo"), ["Pedro Páramo"])

    def test_yo_matches_ye(self):
        self.book("Ёлка")
        self.book("Берёза")
        self.assertEqual(self.titles("елка"), ["Ёлка"])
        self.assertEqual(self.titles("береза"), ["Берёза"])

    def test_plain_words_match_by_prefix_not_inside_words(self):
        self.book("Pratchett Omnibus")
        self.book("Start Here")
        self.assertEqual(self.titles("pratch"), ["Pratchett Omnibus"])
        self.assertEqual(self.titles("art"), [])

    def test_searches_works_lists_publisher_and_isbn(self):
        from library.services import lists

        anthology = self.book("Collected", publisher="Penguin", isbn="9780140449136")
        anthology.works.create(title="Bartleby the Scrivener")
        lists.add_books(lists.create_list("Weird Horror"), [anthology.pk])
        self.book("Other")
        for query in ("scrivener", "horror", "penguin", "978-0-14044-9136", "9780140449136"):
            with self.subTest(query=query):
                self.assertEqual(self.titles(query), ["Collected"])

    def test_index_follows_edits(self):
        from library.models import List
        from library.services import lists

        b = self.book("Old Title", description="about whales")
        work = b.works.create(title="Moby")
        reading = lists.create_list("Sea")
        lists.add_books(reading, [b.pk])

        self.assertEqual(self.titles("moby sea whales old"), ["Old Title"])

        self.Book.objects.filter(pk=b.pk).update(title="New Title")  # bypasses save()
        self.assertEqual(self.titles("old"), [])
        self.assertEqual(self.titles("new"), ["New Title"])

        work.title = "Dick"
        work.save()
        self.assertEqual(self.titles("moby"), [])
        self.assertEqual(self.titles("dick"), ["New Title"])

        List.objects.filter(pk=reading.pk).update(name="Ocean")
        self.assertEqual(self.titles("sea"), [])
        self.assertEqual(self.titles("ocean"), ["New Title"])

        lists.remove_book(reading, b.pk)
        self.assertEqual(self.titles("ocean"), [])

        work.delete()
        self.assertEqual(self.titles("dick"), [])

        b.delete()
        self.assertEqual(self.titles("new"), [])

    def test_best_match_comes_first(self):
        self.book("Whale songs", description="sailors")
        self.book("Sailors", description="a long tale about a whale")
        self.book("Dolphins", author="Whale Watcher")
        self.assertEqual(self.titles("whale"), ["Whale songs", "Dolphins", "Sailors"])

    def test_explicit_sort_overrides_relevance(self):
        self.book("B whale")
        self.book("A", description="whale")
        self.assertEqual(self.titles("whale #by:title"), ["A", "B whale"])

    def test_relevance_sort_without_text_terms_does_not_fail(self):
        self.book("Only")
        self.assertEqual(self.titles("#by:relevance"), ["Only"])

    def test_negated_term_is_not_ranked_or_matched(self):
        self.book("Whales")
        self.book("Whales and sharks")
        self.assertEqual(self.titles("whale ~shark"), ["Whales"])

    def test_odd_input_does_not_raise(self):
        self.book("Plain")
        for query in ('a"b', "-", "*", "'", "NEAR(a b)", "title:x", "a AND", "^x", "x:"):
            with self.subTest(query=query):
                list(self.Book.objects.search(query))

    def test_author_and_title_terms(self):
        self.book("Guards! Guards!", author="Terry Pratchett")
        self.book("Pratchett Studies", author="Someone Else")
        self.assertEqual(self.titles('#author:"Terry Pratchett"'), ["Guards! Guards!"])
        self.assertEqual(self.titles("#title:pratchett"), ["Pratchett Studies"])

    def test_snippet_marks_the_hit_in_the_description(self):
        self.book("Whale", description="Ishmael goes to sea. " * 10 + "A great whale appears.")
        found = self.Book.objects.search("whale").get()
        self.assertIn("\x02whale\x03", found.search_snippet)

    def test_snippet_template_filter_escapes_html_and_strips_markdown(self):
        from library.templatetags.library_extras import search_snippet

        rendered = search_snippet("**Bold** <script>x</script> [a \x02link\x03](http://e.com)")
        self.assertEqual(rendered, "Bold &lt;script&gt;x&lt;/script&gt; a <mark>link</mark>")

    def test_listing_shows_the_matching_part_of_the_description(self):
        from django.contrib.auth import get_user_model

        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        self.book("Whale", description="Intro. " * 40 + "Then a great narwhal appears.")
        page = self.client.get(reverse("library:book_list"), {"search": "narwhal"})
        self.assertContains(page, '<mark>narwhal</mark>')
        self.assertContains(page, 'class="search-snippet"')
        plain = self.client.get(reverse("library:book_list"), {"search": "whale"})
        self.assertNotContains(plain, "search-snippet")
