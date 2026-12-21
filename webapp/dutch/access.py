"""What a dictionary account may do. Opening the dictionary at all is `dutch.open_dutch` (`webapp/access.py`);
the words are shared by everyone and only change by `import_dutch`, and what a person saves or looked up is their
own. The "Dutch user" group (migration `0002_roles`) opens it and may ask Google for a translation the open
sources lack, which is stored for everyone:

- "Dutch user" searches, saves words and asks Google Translate (when a key is configured).

A superuser (the owner) has every permission."""

OPEN_DUTCH = "dutch.open_dutch"
ADD_MACHINE_TRANSLATION = "dutch.add_machinetranslation"  # ask Google for a missing translation

USER_GROUP = "Dutch user"
GROUPS = {USER_GROUP: ("open_dutch", "add_machinetranslation")}
