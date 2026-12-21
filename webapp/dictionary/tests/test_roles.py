"""The dictionary user: opens the dictionary and may ask Google; without the permission it stays closed."""

from django.contrib.auth.models import Group, User
from django.urls import reverse

from dictionary.access import GROUPS, USER_GROUP

from .sources import DictionaryCase


class RoleTests(DictionaryCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"

    def test_the_group_holds_exactly_its_permissions(self) -> None:
        group = Group.objects.get(name=USER_GROUP)
        self.assertEqual(
            set(group.permissions.values_list("content_type__app_label", "codename")),
            {("dictionary", codename) for codename in GROUPS[USER_GROUP]},
        )

    def test_a_dictionary_user_opens_it(self) -> None:
        user = User.objects.create_user("learner", password="pw")
        user.groups.add(Group.objects.get(name=USER_GROUP))
        self.client.force_login(user)
        for url in (
            reverse("dictionary:home"),
            reverse("dictionary:saved"),
            reverse("dictionary:word", args=["huis", "noun"]),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        self.assertContains(self.client.get(reverse("home")), reverse("dictionary:home"))

    def test_without_the_permission_it_is_closed(self) -> None:
        self.client.force_login(User.objects.create_user("stranger", password="pw"))
        self.assertEqual(self.client.get(reverse("dictionary:home")).status_code, 403)
        self.assertEqual(self.client.post(reverse("dictionary:save", args=["huis", "noun"])).status_code, 403)
        self.assertNotContains(self.client.get(reverse("home")), reverse("dictionary:home"))
