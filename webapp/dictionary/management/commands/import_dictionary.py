"""Download the dictionary's sources and rebuild its database (`dictionary/importer/build.py`).

    python manage.py import_dictionary                 # download what is missing, then build
    python manage.py import_dictionary --refresh       # download everything again (Wiktionary changes weekly)
    python manage.py import_dictionary --offline       # build from the files already there
    python manage.py import_dictionary --molex ~/GiGaNT-Molex_2.0.zip

GiGaNT-Molex is used when given, or when a `*Molex*.zip` lies in `DICTIONARY_SOURCES_DIR`; it is downloaded by hand.
The downloads happen before the build's transaction opens, so no transaction is ever held across the network.
"""

from argparse import ArgumentParser
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from dictionary.importer.build import build
from dictionary.importer.download import Sources, download
from dictionary.importer.molex import MolexFormatError


class Command(BaseCommand):
    help = "Download the dictionary's open sources and rebuild the dictionary database."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--refresh", action="store_true", help="download every source again")
        parser.add_argument("--offline", action="store_true", help="download nothing: build from the files there")
        parser.add_argument("--molex", type=Path, help="the GiGaNT-Molex zip (or its .tsv)")
        parser.add_argument("--sources", type=Path, help="the folder of the downloads (default DICTIONARY_SOURCES_DIR)")

    def handle(self, *args: Any, **options: Any) -> None:
        sources = Sources(options["sources"] or Path(settings.DICTIONARY_SOURCES_DIR))
        if not options["offline"]:
            download(sources, refresh=options["refresh"], say=self.say)
        missing = sources.missing()
        if missing:
            raise CommandError("missing sources: " + ", ".join(str(path) for path in missing))
        molex_path = options["molex"] or sources.molex()
        if molex_path and not molex_path.exists():
            raise CommandError(f"no such file: {molex_path}")
        if not molex_path:
            self.say("no GiGaNT-Molex zip: building from Wiktionary and WikDict only")
        try:
            report = build(sources, molex_path=molex_path, say=self.say)
        except MolexFormatError as error:
            raise CommandError(f"GiGaNT-Molex: {error}") from error
        self.stdout.write(self.style.SUCCESS(f"dictionary built: {report}"))

    def say(self, message: str) -> None:
        self.stdout.write(message)
