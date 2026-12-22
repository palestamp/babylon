# Dutch

A dictionary: Dutch ⇄ English and Russian in one search box, the article (de/het) of every noun, every verb conjugated. Personal, non-commercial use (it shapes the sources' licences).

## Pages

- Search (`/dutch/?q=`): Cyrillic is Russian; anything else is looked up as Dutch (the lemma or any inflected form: `liep` → lopen) and as English at once; nothing found → words starting with it. Typing swaps `#dutch-results` by HTMX (`HX-Target`), pushing the URL. "Looked up lately" (`Lookup`, the latest 100 per person) holds only words opened from the results: their links carry `?from=search`, which the word page records. Searching alone records nothing (typing searches half-words).
- A word (`/dutch/w/<lemma>/<pos>/`): article, plural, diminutive, verb class, perfect auxiliary, English and Russian meanings, examples, the conjugation (`services/conjugation.py`), adjective forms; save / forget (HTMX swaps `partials/save.html`). Saved words: `/dutch/saved/` (Anki will be built on them).
- The planner's look, mobile-first, its own `static/dutch/css/dutch.css`; the article is the one colour (de ink-blue, het the accent). The conjugation table scrolls inside its box on a phone.

## Two databases (`routers.py`)

- The lexicon (`Entry`, `Gloss`, `Form`, `Example`, `Term`) lives in `DATABASES["dutch"]` (`DUTCH_DATABASE_PATH`), migrated with `migrate --database dutch` (the entrypoint and `dev-reset.sh` do), replaced whole by `import_dutch`, never backed up. Query it with `.using(DATABASE)`.
- People's rows (`SavedWord`, `Lookup`) and `MachineTranslation` live in the main database and name a word by `lemma` + `pos` (unique, stable across imports); no foreign key crosses. Tests touching words use `databases = {"default", DATABASE}` (`tests/sources.DutchCase` builds a tiny dictionary from real-format fixtures through the real importer); query budgets count both connections.

## Import (`importer/`, `manage.py import_dutch [--refresh|--offline] [--molex zip]`)

- Downloads (`download.py`, ~500 MB into `DUTCH_SOURCES_DIR`, `.part` then rename) happen before the build's single transaction; the build (~1 min, ~700 MB RAM with Molex) reads, in order (`build.py` docstring): English Wiktionary's Dutch entries (kaikki.org; the backbone), GiGaNT-Molex (article wins; adds only nouns Wiktionary lacks, ~139k compounds, for their article), Dutch Wiktionary (auxiliary, compounds, simple forms), Russian Wiktionary + WikDict (Russian meanings, best source first, weak ones only to fill a gap; `Term`s for en/ru search), the frequency list (`rank`).
- GiGaNT-Molex: INT licence (non-commercial, login-gated): the owner downloads it by hand (`GiGaNT-Molex_2.0.zip`, found by name in the sources folder, or `--molex`); never commit it, never put it in the image. The release nests `Data/molex_<date>.tsv.zip`; columns: lemma id, lemma, lemma POS with gender, form id, form, form tag (`molex.py`, `MolexFormatError` otherwise). Molex lists word forms and abbreviations as nouns (`heb`, `ME`): `Builder.molex_only` keeps them out.
- kaikki marks per-language files deprecated: if the English edition's Dutch file goes, filter the full raw dump on `lang_code` "nl".
- Known noise: WikDict/reverse Russian for rarer meanings (`zaal` → "седло"); the auxiliary comes from Dutch Wiktionary's pages reconciled with meaning tags (`wiktionary.auxiliaries`); unknown → no perfect shown, never guessed. A verb without a table gets `conjugation.generate` (regular weak pattern, labelled).
- Keys (`normalize.key`) fold case, accents, ё and Russian stress, never the breve (й).

## Google Translate (`services/google.py`)

Off without `GOOGLE_TRANSLATE_API_KEY` (a new env var for the runtipi-appstore repo). Offered only for a word with no English or Russian; stored in `MachineTranslation` for everyone; shown with Google's attribution link as its terms require.

## Access and roles

Needs `dutch.open_dutch` (on `SavedWord.Meta`). Role "Dutch user" (`migrations/0002_roles`, `access.py`): `open_dutch` + `add_machinetranslation` (ask Google). Each person sees only their own saved words and lookups.
