"""`#about:` search: query embedding, the embedding index and ranking (OpenAI faked, offline)."""

import json
from datetime import date
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from openai import OpenAIError

from library.models import Book, BookEmbedding
from library.services.book_embedder import BookEmbedder
from library.services.book_search import BookSearch
from library.services.semantic_search import clear_index_cache, embedding_index, semantic_hits, semantic_matches
from library.tests.factories import make_book, owner
from library.tests.test_openai_services import FakeOpenAITestCase, _embedding_response

QUERY = "ocean voyage"
ABOUT = f'#about:"{QUERY}"'


def embed_book(book, vector, model_version=None):
    embedding = BookEmbedding(book=book, model_version=model_version or settings.AI_EMBEDDING_MODEL)
    embedding.set_vector(vector)
    embedding.save()
    return embedding


class SemanticTestCase(FakeOpenAITestCase):
    def setUp(self):
        super().setUp()
        clear_index_cache()
        self.addCleanup(clear_index_cache)
        self.ask([1.0, 0.0, 0.0])
        # sea is the query itself, ship is close to it, cooking is unrelated
        self.sea = make_book("Sea", purchase_date=date(2020, 1, 1))
        self.ship = make_book("Ship")
        self.cooking = make_book("Cooking")
        embed_book(self.sea, [1.0, 0.0, 0.0])
        embed_book(self.ship, [0.9, 0.436, 0.0])
        embed_book(self.cooking, [0.0, 0.0, 1.0])

    def ask(self, vector):
        """What the faked OpenAI answers as the query's embedding."""
        self.openai.embeddings.create.return_value = _embedding_response(vector)

    def titles(self, query):
        return [book.title for book in Book.objects.search(query, owner().pk)]


class SemanticHitsTests(SemanticTestCase):
    def test_closest_books_best_first_within_the_margin(self):
        hits = semantic_hits(QUERY)
        self.assertEqual(list(hits), [self.sea.pk, self.ship.pk])  # cooking is far below the best score
        self.assertAlmostEqual(hits[self.sea.pk], 1.0, places=5)
        self.assertAlmostEqual(hits[self.ship.pk], 0.9, places=2)

    @override_settings(AI_SEARCH_LIMIT=1)
    def test_limit(self):
        self.assertEqual(list(semantic_hits(QUERY)), [self.sea.pk])

    @override_settings(AI_SEARCH_MARGIN=2.0)
    def test_wide_margin_keeps_everything_up_to_the_limit(self):
        self.assertEqual(list(semantic_hits(QUERY)), [self.sea.pk, self.ship.pk, self.cooking.pk])

    def test_blank_text_makes_no_request(self):
        self.assertEqual(semantic_hits("  "), {})
        self.openai.embeddings.create.assert_not_called()

    def test_embeddings_of_another_model_are_ignored(self):
        BookEmbedding.objects.filter(book=self.sea).update(model_version="old-model")
        self.assertEqual(list(semantic_hits(QUERY)), [self.ship.pk])

    def test_embeddings_of_another_size_are_ignored(self):
        BookEmbedding.objects.filter(book=self.cooking).delete()
        embed_book(self.cooking, [1.0, 0.0, 0.0, 0.0])
        self.assertNotIn(self.cooking.pk, embedding_index().ids)

    def test_no_embeddings_no_hits(self):
        BookEmbedding.objects.all().delete()
        self.assertEqual(semantic_hits(QUERY), {})

    def test_query_embedding_is_reused(self):
        semantic_hits(QUERY)
        semantic_hits(QUERY)
        self.assertEqual(self.openai.embeddings.create.call_count, 1)
        semantic_hits("another voyage")
        self.assertEqual(self.openai.embeddings.create.call_count, 2)

    def test_index_follows_embedding_changes(self):
        self.assertEqual(len(embedding_index().ids), 3)
        extra = make_book("Extra")
        embed_book(extra, [1.0, 0.0, 0.0])
        self.assertIn(extra.pk, semantic_hits(QUERY))  # added: reloaded
        BookEmbedding.objects.filter(book=self.sea).update(vector=b"")
        embedding = BookEmbedding.objects.get(book=self.ship)
        embedding.set_vector([0.0, 1.0, 0.0])
        embedding.save()  # rewritten: reloaded
        self.assertEqual(list(semantic_hits(QUERY)), [extra.pk])

    def test_embedding_a_book_again_reaches_a_loaded_index(self):
        embedding_index()
        with patch("library.services.book_embedder.embed", return_value=[[1.0, 0.0, 0.0]]):
            BookEmbedder().generate_embedding(self.cooking)  # as many rows as before
        self.assertIn(self.cooking.pk, semantic_hits(QUERY))

    def test_the_index_is_loaded_once_while_nothing_changes(self):
        self.assertIs(embedding_index(), embedding_index())


class SemanticMatchesTests(SemanticTestCase):
    @override_settings(OPENAI_API_KEY="")
    def test_without_a_key_nothing_matches_and_nothing_is_requested(self):
        self.assertEqual(semantic_matches([QUERY]), {QUERY: {}})
        self.openai.embeddings.create.assert_not_called()

    def test_a_failed_request_matches_nothing(self):
        self.openai.embeddings.create.side_effect = OpenAIError("boom")
        self.assertEqual(semantic_matches([QUERY]), {QUERY: {}})

    def test_no_texts_no_work(self):
        self.assertEqual(semantic_matches([]), {})
        self.openai.embeddings.create.assert_not_called()


class AboutSearchTests(SemanticTestCase):
    def test_ranks_by_meaning_and_leaves_out_the_unrelated(self):
        self.assertEqual(self.titles(ABOUT), ["Sea", "Ship"])

    def test_combines_with_filters(self):
        self.assertEqual(self.titles(f"{ABOUT} #own"), ["Sea"])
        self.assertEqual(self.titles(f"{ABOUT} ~#own"), ["Ship"])

    def test_negated_about_excludes_the_close_books(self):
        self.assertEqual(self.titles(f"~{ABOUT}"), ["Cooking"])

    def test_negated_about_is_looked_up_to_exclude_but_does_not_rank(self):
        self.assertEqual(self.titles(f"~{ABOUT}"), ["Cooking"])
        self.assertEqual(self.openai.embeddings.create.call_count, 1)
        self.assertEqual(self.titles(f"~{ABOUT} #own"), [])
        self.assertEqual(BookSearch().semantic_ranking_terms(f"~{ABOUT}"), [])
        self.assertEqual(BookSearch().semantic_ranking_terms(f"#own {ABOUT}"), [QUERY])

    def test_plain_words_rank_after_meaning(self):
        # both books match the words; the closer one in meaning leads even though "Ship" matches the title better
        self.ship.description = "A voyage across the ocean"
        self.ship.save()
        self.sea.description = "voyage"
        self.sea.save()
        self.assertEqual(self.titles(f"{ABOUT} voyage"), ["Sea", "Ship"])

    def test_explicit_sort_wins(self):
        self.assertEqual(self.titles(f"{ABOUT} #by:title #desc"), ["Ship", "Sea"])

    def test_two_about_terms_use_the_better_score(self):
        self.ask([0.0, 0.0, 1.0])
        self.assertEqual(self.titles(f'{ABOUT} | #about:"cakes"'), ["Cooking"])

    def test_about_without_text_filters_nothing(self):
        self.assertEqual(sorted(self.titles("#about:")), ["Cooking", "Sea", "Ship"])

    def test_the_words_of_about_are_not_text_searched(self):
        self.ask([0.0, 0.0, 1.0])
        BookEmbedding.objects.all().delete()
        self.assertEqual(self.titles(ABOUT), [])

    @override_settings(OPENAI_API_KEY="")
    def test_without_a_key_nothing_matches(self):
        self.assertEqual(self.titles(ABOUT), [])
        self.openai.embeddings.create.assert_not_called()

    def test_a_search_without_about_makes_no_request(self):
        self.titles("sea #own")
        self.openai.embeddings.create.assert_not_called()


class AboutViewTests(SemanticTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def search(self, query):
        return self.client.get(reverse("library:book_list"), {"search": query})

    def test_lists_the_books_by_meaning(self):
        response = self.search(ABOUT)
        self.assertEqual([b.title for b in response.context["page"]], ["Sea", "Ship"])

    @override_settings(OPENAI_API_KEY="")
    def test_says_why_nothing_matches_without_a_key(self):
        self.assertContains(self.search(ABOUT), "OPENAI_API_KEY")

    def test_hints_at_embeddings_when_nothing_matches(self):
        BookEmbedding.objects.all().delete()
        self.assertContains(self.search(ABOUT), "generate_embeddings")

    def test_plain_search_has_no_semantic_notice(self):
        response = self.search("nothing-like-this")
        self.assertNotContains(response, "OPENAI_API_KEY")
        self.assertNotContains(response, "generate_embeddings")

    def test_help_mentions_about(self):
        self.assertContains(self.client.get(reverse("library:book_list")), "#about:")


class AboutGraphQLTests(SemanticTestCase):
    def test_books_search_accepts_about(self):
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        response = self.client.post(
            reverse("library:graphql"),
            json.dumps({"query": "query($s: String) { books(search: $s) { title } }", "variables": {"s": ABOUT}}),
            content_type="application/json",
        )
        self.assertEqual([b["title"] for b in response.json()["data"]["books"]], ["Sea", "Ship"])
