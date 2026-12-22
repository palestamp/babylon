# Lexicon

Dictionaries, one per language, and the words a person saves from them. So far Dutch: Dutch ⇄ English and Russian in one search box, the article (de/het) of every noun, every verb conjugated. Personal, non-commercial use (it shapes the sources' licences). The app was `dutch` until `migrations/0003_from_dutch`.

## Dictionaries (`dictionaries.py`)

- The registry: `slug` (the URL segment and its database alias), `language`, `translations`, `searched`, `placeholder`. A new one needs a `DATABASES` entry, `migrate --database <slug>` in `docker/entrypoint.sh` and `scripts/dev-reset.sh`, an importer and `templates/lexicon/credits/<slug>.html`.
- All share the same word tables, one SQLite file each. Services and views take the `Dictionary` and query words with `.using(dictionary.slug)`; the router (`routers.py`) only decides migrations and relations (`hints={"words": True}` for SQL meant for the word databases).

## Pages

- `/lexicon/` opens the dictionary used last (session). Header tabs: one per dictionary, then "saved".
- Search (`/lexicon/<dictionary>/?q=`): Cyrillic is Russian; anything else is looked up as the dictionary's language (the lemma or any inflected form: `liep` → lopen) and as English at once; nothing found → words starting with it. Typing swaps `#lexicon-results` by HTMX (`HX-Target`), pushing the URL. "Looked up lately" (`Lookup`, the latest 100 per person and dictionary) holds only words opened from the results: their links carry `?from=search`, which the word page records. Searching alone records nothing (typing searches half-words).
- A word (`…/w/<lemma>/<pos>/`; the lemma may hold a slash, so the `save`, `note` and `translate` routes come first in `urls.py`): article, plural, diminutive, verb class, perfect auxiliary, English and Russian meanings, examples, the conjugation (`services/conjugation.py`, Dutch only), adjective forms.
- Saving: the save button swaps itself and brings the note field (`partials/keep.html`); forgetting a word with a note asks first. A volume is one dictionary's saved words (`…/saved/`, switched at the top; Anki will be built on them).
- The planner's look, mobile-first, its own `static/lexicon/css/lexicon.css`; the article is the one colour (de ink-blue, het the accent). The conjugation table scrolls inside its box on a phone.

## Where rows live

- Words (`Entry`, `Gloss`, `Form`, `Example`, `Term`): the dictionary's database (`dutch.sqlite3`, `DUTCH_DATABASE_PATH`), replaced whole by the import, never backed up.
- People's rows (`SavedWord`, `Lookup`) and `MachineTranslation` live in the main database, carry `dictionary`, and name a word by `lemma` + `pos` (unique, stable across imports); no foreign key crosses. A saved word the import dropped stays listed and can be forgotten.
- Tests touching words use `databases = {"default", DATABASE}` (`tests/sources.DutchCase` builds a tiny dictionary from real-format fixtures through the real importer); query budgets count both connections.

## Import (`importer/`, `manage.py import_lexicon <dictionary> [--refresh|--offline] [--molex zip] [--sources dir]`)

- `base.py` is what every build shares (batched writes, meanings from several sources, search terms, rank); `download.py` fetches into `LEXICON_SOURCES_DIR` (`.part` then rename), before the build's single transaction.
- Dutch (`dutch.py`, its docstring has the order; ~500 MB of downloads, ~1 min, ~700 MB RAM with Molex): English Wiktionary's Dutch entries (kaikki.org; the backbone), GiGaNT-Molex (article wins; adds only nouns Wiktionary lacks, ~139k compounds, for their article), Dutch Wiktionary (auxiliary, compounds, simple forms), Russian Wiktionary + WikDict (Russian meanings, best source first, weak ones only to fill a gap; `Term`s for en/ru search), the frequency list (`rank`).
- GiGaNT-Molex: INT licence (non-commercial, login-gated): the owner downloads it by hand (`GiGaNT-Molex_2.0.zip`, found by name in the sources folder, or `--molex`); never commit it, never put it in the image. The release nests `Data/molex_<date>.tsv.zip`; columns: lemma id, lemma, lemma POS with gender, form id, form, form tag (`molex.py`, `MolexFormatError` otherwise). Molex lists word forms and abbreviations as nouns (`heb`, `ME`): `DutchBuilder.molex_only` keeps them out.
- kaikki marks per-language files deprecated: if the English edition's Dutch file goes, filter the full raw dump on `lang_code` "nl".
- Known noise: WikDict/reverse Russian for rarer meanings (`zaal` → "седло"); the auxiliary comes from Dutch Wiktionary's pages reconciled with meaning tags (`wiktionary.auxiliaries`); unknown → no perfect shown, never guessed. A verb without a table gets `conjugation.generate` (regular weak pattern, labelled).
- Keys (`normalize.key`) fold case, accents, ё and Russian stress, never the breve (й).

## Google Translate (`services/google.py`)

Off without `GOOGLE_TRANSLATE_API_KEY` (set in the runtipi-appstore repo). Offered only for a word with no meaning in English or Russian (never the dictionary's own language); stored in `MachineTranslation` for everyone; shown with Google's attribution link as its terms require.

## Access and roles

Needs `lexicon.open_lexicon` (on `SavedWord.Meta`). Role "Lexicon user" (`migrations/0002_roles`, `access.py`): `open_lexicon` + `add_machinetranslation` (ask Google). Each person sees only their own saved words and lookups.
