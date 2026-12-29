"""The Lexicon user: opens the dictionaries and may ask Google; without the permission they stay closed."""

from django.contrib.auth.models import Group, User
from django.urls import reverse

from lexicon.access import GROUPS, USER_GROUP

from .sources import DutchCase


class RoleTests(DutchCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"

    def test_the_group_holds_exactly_its_permissions(self) -> None:
        group = Group.objects.get(name=USER_GROUP)
        self.assertEqual(
            set(group.permissions.values_list("content_type__app_label", "codename")),
            {("lexicon", codename) for codename in GROUPS[USER_GROUP]},
        )

    def test_a_lexicon_user_opens_it(self) -> None:
        user = User.objects.create_user("learner", password="pw")
        user.groups.add(Group.objects.get(name=USER_GROUP))
        self.client.force_login(user)
        for url in (
            reverse("lexicon:home", args=["dutch"]),
            reverse("lexicon:saved", args=["dutch"]),
            reverse("lexicon:review", args=["dutch"]),
            reverse("lexicon:stats", args=["dutch"]),
            reverse("lexicon:word", args=["dutch", "huis", "noun"]),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        self.assertContains(self.client.get(reverse("home")), reverse("lexicon:index"))

    def test_without_the_permission_it_is_closed(self) -> None:
        self.client.force_login(User.objects.create_user("stranger", password="pw"))
        self.assertEqual(self.client.get(reverse("lexicon:home", args=["dutch"])).status_code, 403)
        for action in ("save", "note"):
            url = reverse(f"lexicon:{action}", args=["dutch", "huis", "noun"])
            self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(self.client.get(reverse("lexicon:review", args=["dutch"])).status_code, 403)
        self.assertEqual(self.client.get(reverse("lexicon:stats", args=["dutch"])).status_code, 403)
        self.assertEqual(self.client.post(reverse("lexicon:answer", args=["dutch", 1])).status_code, 403)
        self.assertNotContains(self.client.get(reverse("home")), reverse("lexicon:index"))
