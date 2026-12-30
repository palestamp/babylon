"""A build that lost a source, or most of itself, leaves the dictionary as it was."""

import gzip
import json
import tempfile
from io import StringIO
from pathlib import Path

from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.test import TestCase

from lexicon.models import Entry, Example, SavedWord
from lexicon.services import words

from ..dictionaries import DUTCH
from .sources import DATABASE, MOLEX, write_molex, write_sources
from .sources import DUTCH as DUTCH_LINES


class ImportCheckTests(TestCase):
    databases = {"default", DATABASE}

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.sources = write_sources(self.folder)

    def build(self, *args: str) -> str:
        out = StringIO()
        call_command("import_lexicon", "dutch", "--sources", str(self.folder), "--offline", *args, stdout=out)
        return out.getvalue()

    def kept(self) -> tuple[int, int]:
        return Entry.objects.using(DATABASE).count(), Example.objects.using(DATABASE).count()

    def write_lines(self, path: Path, lines: list[str]) -> None:
        with gzip.open(path, "wt", encoding="utf-8") as f:
            f.write("".join(f"{line}\n" for line in lines))

    def assert_rejected(self, said: str) -> None:
        before = self.kept()
        with self.assertRaisesMessage(CommandError, said):
            self.build()
        self.assertEqual(self.kept(), before)
        with_example = Example.objects.using(DATABASE).raw(
            "SELECT e.* FROM lexicon_example e JOIN lexicon_example_fts f ON f.rowid = e.id"
            " WHERE lexicon_example_fts MATCH 'huis'"
        )
        self.assertTrue(list(with_example))

    def test_an_empty_source_is_refused_on_a_first_build_too(self) -> None:
        self.write_lines(self.sources.english, [])

        with self.assertRaisesMessage(CommandError, "nothing was read for: the English Wiktionary"):
            self.build()
        self.assertEqual(self.kept(), (0, 0))

    def test_an_empty_source_keeps_the_old_dictionary(self) -> None:
        self.build()
        self.write_lines(self.sources.dutch, [])

        self.assert_rejected("the Dutch Wiktionary")

    def test_a_damaged_file_is_named(self) -> None:
        self.build()
        self.sources.russian.write_bytes(b"not gzip")

        self.assert_rejected(f"{self.sources.russian.name} can't be read")

    def test_json_without_spaces_reads_the_same(self) -> None:
        self.build()
        before = self.kept()
        self.write_lines(self.sources.dutch, [json.dumps(item, separators=(",", ":")) for item in DUTCH_LINES])

        self.build()

        self.assertEqual(self.kept(), before)

    def test_a_far_smaller_build_needs_saying_and_keeps_what_people_wrote(self) -> None:
        self.build()
        user = User.objects.create_superuser("reader", password="p")
        SavedWord.objects.create(user=user, dictionary="dutch", lemma="lopen", pos="verb", note="mine")
        words.record_lookup(DUTCH, user, "lopen", "verb")
        words.record_lookup(DUTCH, user, "huis", "noun")
        with gzip.open(self.sources.english, "rt", encoding="utf-8") as f:
            lines = [line.rstrip("\n") for line in f if json.loads(line)["word"] == "huis"]
        self.write_lines(self.sources.english, lines)

        self.assert_rejected("--allow-shrink")
        self.build("--allow-shrink")

        self.assertEqual(SavedWord.objects.get().note, "mine")
        kept = {entry.lemma for entry in Entry.objects.using(DATABASE).all()}
        self.assertEqual([one.lemma for one in words.recent(DUTCH, user)], [w for w in ("huis", "lopen") if w in kept])

    def test_a_build_without_molex_warns(self) -> None:
        write_molex(self.folder / "molex.zip", MOLEX)
        self.build()
        (self.folder / "molex.zip").unlink()

        self.assertIn("warning:", self.build("--allow-shrink"))
