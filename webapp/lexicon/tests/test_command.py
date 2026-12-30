"""`import_lexicon`: downloads what is missing (never inside the build's transaction), then builds."""

import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase, override_settings

from lexicon.importer import download, dutch
from lexicon.models import Entry

from . import english_sources
from .sources import DATABASE, MOLEX, write_molex, write_sources


class CommandTests(TestCase):
    databases = {"default", DATABASE}

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_command(self, *args: str) -> str:
        out = StringIO()
        call_command("import_lexicon", "dutch", "--sources", str(self.folder), *args, stdout=out)
        return out.getvalue()

    def test_offline_from_the_files_there(self) -> None:
        write_sources(self.folder)
        out = self.run_command("--offline")
        self.assertIn("no GiGaNT-Molex zip", out)
        self.assertIn("dictionary built:", out)
        self.assertTrue(Entry.objects.using(DATABASE).filter(lemma="huis").exists())

    def test_a_molex_zip_in_the_folder_is_used(self) -> None:
        write_sources(self.folder)
        write_molex(self.folder / "GiGaNT-Molex_2.0.zip", MOLEX)
        self.assertIn("GiGaNT-Molex (GiGaNT-Molex_2.0.zip)", self.run_command("--offline"))
        self.assertEqual(Entry.objects.using(DATABASE).get(lemma="belastingtarief").article, "het")

    def test_missing_sources_are_named(self) -> None:
        with self.assertRaisesMessage(CommandError, "missing sources"):
            self.run_command("--offline")

    def test_a_molex_path_that_isnt_there(self) -> None:
        write_sources(self.folder)
        with self.assertRaisesMessage(CommandError, "no such file"):
            self.run_command("--offline", "--molex", str(self.folder / "nope.zip"))

    def test_a_broken_molex_is_reported(self) -> None:
        write_sources(self.folder)
        write_molex(self.folder / "molex.zip", [("x",)])
        with self.assertRaisesMessage(CommandError, "GiGaNT-Molex: no lemma read"):
            self.run_command("--offline", "--molex", str(self.folder / "molex.zip"))

    def test_the_old_dutch_sources_folder_is_renamed(self) -> None:
        old = self.folder / "dutch-sources"
        old.mkdir()
        write_sources(old)
        new = self.folder / "lexicon-sources"
        with override_settings(LEXICON_SOURCES_DIR=str(new)):
            out = StringIO()
            call_command("import_lexicon", "dutch", "--offline", stdout=out)
        self.assertIn("renamed", out.getvalue())
        self.assertFalse(old.exists())
        self.assertTrue((new / "frequency-nl.txt").exists())

    def test_an_unknown_dictionary_is_refused(self) -> None:
        with self.assertRaisesMessage(CommandError, "invalid choice"):
            call_command("import_lexicon", "klingon")

    def test_it_downloads_what_is_missing(self) -> None:
        write_sources(self.folder)
        self.folder.joinpath("frequency-nl.txt").unlink()
        fetched: list[str] = []

        def fetch(url: str, target: Path) -> None:
            fetched.append(url)
            target.write_text("huis 1\n", encoding="utf-8")

        with mock.patch.object(download, "fetch", side_effect=fetch):
            self.run_command()
        self.assertEqual(fetched, [dutch.FREQUENCY])


class EnglishCommandTests(TestCase):
    databases = {"default", english_sources.DATABASE}

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        english_sources.write_sources(self.folder)

    def run_command(self, *args: str) -> str:
        out = StringIO()
        call_command("import_lexicon", "english", "--sources", str(self.folder), "--offline", *args, stdout=out)
        return out.getvalue()

    def test_offline_from_the_files_there(self) -> None:
        self.assertIn("dictionary built:", self.run_command())
        self.assertTrue(Entry.objects.using(english_sources.DATABASE).filter(lemma="trull").exists())

    def test_molex_is_dutchs(self) -> None:
        with self.assertRaisesMessage(CommandError, "--molex is for the Dutch dictionary"):
            self.run_command("--molex", str(self.folder / "molex.zip"))


class DownloadTests(SimpleTestCase):
    def test_the_newest_wikdict_release(self) -> None:
        listing = '<a href="2_2026-06/">2_2026-06/</a> <a href="2_2026-11/">2_2026-11/</a> <a href="2/">2/</a>'
        with mock.patch("webapp.http_client.get", return_value=mock.Mock(text=listing)):
            self.assertEqual(download.latest_wikdict(), download.WIKDICT + "2_2026-11/")

    def test_no_wikdict_release(self) -> None:
        with (
            mock.patch("webapp.http_client.get", return_value=mock.Mock(text="nothing")),
            self.assertRaises(RuntimeError),
        ):
            download.latest_wikdict()

    def test_a_download_lands_whole_or_not_at_all(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "file.gz"
            response = mock.Mock(iter_content=mock.Mock(return_value=[b"ab", b"cd"]))
            with mock.patch("webapp.http_client.get", return_value=response) as get:
                download.fetch("https://example.org/file.gz", target)
            self.assertEqual(target.read_bytes(), b"abcd")
            self.assertFalse(Path(folder, "file.gz.part").exists())
            self.assertTrue(get.call_args.kwargs["stream"])

    def test_refresh_downloads_everything_again(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            sources = dutch.DutchSources(Path(folder))
            write_sources(Path(folder))
            with (
                mock.patch.object(download, "latest_wikdict", return_value="https://w/2_2026-11/"),
                mock.patch.object(download, "fetch") as fetch,
            ):
                download.download(sources, refresh=True, say=lambda _: None)
            self.assertEqual(fetch.call_count, 8)
            self.assertIn(
                mock.call("https://w/2_2026-11/nl-ru.sqlite3", sources.wikdict("nl-ru")), fetch.call_args_list
            )
            urls = [call.args[0] for call in fetch.call_args_list]
            # the real files (a rename once turned `kaikki.org-dictionary-Dutch` into a 404)
            self.assertEqual(
                urls[:4],
                [
                    "https://kaikki.org/dictionary/Dutch/kaikki.org-dictionary-Dutch.jsonl.gz",
                    "https://kaikki.org/dictionary/downloads/nl/nl-extract.jsonl.gz",
                    "https://kaikki.org/dictionary/downloads/ru/ru-extract.jsonl.gz",
                    "https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/nl/nl_50k.txt",
                ],
            )
