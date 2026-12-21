"""What a dictionary account may do. Opening the dictionary at all is `dictionary.open_dictionary` (`webapp/access.py`);
the words are shared by everyone and only change by `import_dictionary`, and what a person saves or looked up is their
own. The "Dictionary user" group (migration `0002_roles`) opens it and may ask Google for a translation the open
sources lack, which is stored for everyone:

- "Dictionary user" searches, saves words and asks Google Translate (when a key is configured).

A superuser (the owner) has every permission."""

OPEN_DICTIONARY = "dictionary.open_dictionary"
ADD_MACHINE_TRANSLATION = "dictionary.add_machinetranslation"  # ask Google for a missing translation

USER_GROUP = "Dictionary user"
GROUPS = {USER_GROUP: ("open_dictionary", "add_machinetranslation")}
