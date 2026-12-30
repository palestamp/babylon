"""The admin: what it has, who gets in, and people and connected apps. API tokens and the worker's pages are tested in
their apps."""

import re
from datetime import timedelta
from typing import Any
from unittest import mock

from django.contrib import admin
from django.contrib.admin.models import LogEntry
from django.contrib.auth import authenticate
from django.contrib.auth.hashers import check_password
from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.safestring import mark_safe
from oauth2_provider.models import AccessToken, RefreshToken, get_application_model, get_grant_model
from oauth2_provider.oauth2_validators import OAuth2Validator

from library.models import ApiToken
from webapp.access import APP_PERMISSIONS, can_open, opened_by
from webapp.admin_panel.people import PersonAdmin
from webapp.admin_panel.site import SECTIONS, PanelSite
from webapp.admin_panel.tags import labelled
from webapp.harness import MCP_URL, QueryBudgetCase
from webapp.mcp_server.clients import LOGIN_KEPT, live_logins, logins, state

INDEX = reverse("admin:index")
PEOPLE = reverse("admin:auth_user_changelist")
ADD_PERSON = reverse("admin:auth_user_add")
CLIENTS = reverse("admin:oauth2_provider_application_changelist")
ADD_CLIENT = reverse("admin:oauth2_provider_application_add")
LISTS = [reverse(f"admin:{label.lower().replace('.', '_')}_changelist") for label in SECTIONS]
PASSWORD = "correct horse battery"


def person_url(user: User) -> str:
    return reverse("admin:auth_user_change", args=[user.pk])


def connect(client: Any, user: User, name: str) -> tuple[AccessToken, RefreshToken]:
    """`user` logged in through `client`."""
    access = AccessToken.objects.create(
        user=user,
        application=client,
        token=f"access-{name}",
        expires=timezone.now() + timedelta(hours=1),
        scope="library:read",
    )
    return access, RefreshToken.objects.create(
        user=user, application=client, token=f"refresh-{name}", access_token=access
    )


def make_client(name: str = "Claude") -> Any:
    return get_application_model().objects.create(
        name=name,
        client_type="confidential",
        authorization_grant_type="authorization-code",
        redirect_uris="https://claude.ai/api/mcp/auth_callback",
    )


class PanelCase(TestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_superuser("owner", password=PASSWORD)
        self.client.force_login(self.owner)

    def mcp_status(self, token: str) -> int:
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        return self.client.post(
            MCP_URL, body, content_type="application/json", headers={"Authorization": f"Bearer {token}"}
        ).status_code


class SiteTests(PanelCase):
    def test_only_the_sections_are_registered(self) -> None:
        """A package that registers models of its own has to be given a section or unregistered."""
        self.assertEqual({model._meta.label for model in admin.site._registry}, set(SECTIONS))

    def test_every_page_opens_for_an_owner_and_has_the_tabs(self) -> None:
        for url in [INDEX, *LISTS, ADD_PERSON, ADD_CLIENT, person_url(self.owner), reverse("admin:password_change")]:
            with self.subTest(url=url):
                page = self.client.get(url)
                self.assertContains(page, 'aria-label="Sections"')
                for target in LISTS:
                    self.assertContains(page, f'href="{target}"')

    def test_a_list_labels_every_cell_but_the_tick_box_and_the_name(self) -> None:
        page = self.client.get(reverse("admin:auth_user_changelist"))
        self.assertContains(page, '<th role="rowheader" class="field-username">')
        self.assertContains(page, '<td role="cell" data-label="Can log in" class="field-can_log_in">')

        text = "<td>a &amp; b</td>"
        cells = labelled(
            [mark_safe("<td><input></td>"), mark_safe("<td>name</td>"), mark_safe(text), "<b>"],
            [{"class_attrib": ' class="action-checkbox-column"', "text": ""}, {"text": "x"}, {"text": 'q"'}],
        )
        self.assertEqual(
            list(cells),
            [
                '<td role="cell"><input></td>',
                '<td role="cell">name</td>',
                '<td role="cell" data-label="Q&quot;">a &amp; b</td>',
            ],
        )

    def test_nobody_else_gets_in(self) -> None:
        staff = User.objects.create_user("staff", is_staff=True)
        staff.user_permissions.set(Permission.objects.all())
        self.client.force_login(staff)
        for url in [INDEX, *LISTS, ADD_PERSON]:
            with self.subTest(url=url):
                self.assertRedirects(
                    self.client.get(url), f"{reverse('admin:login')}?next={url}", fetch_redirect_response=False
                )

    def test_the_overview_says_what_needs_a_look(self) -> None:
        self.assertContains(self.client.get(INDEX), "The worker has never run")

    def test_home_links_to_it_for_owners_only(self) -> None:
        self.assertContains(self.client.get(reverse("home")), f'href="{INDEX}"')
        self.client.force_login(User.objects.create_user("guest"))
        self.assertNotContains(self.client.get(reverse("home")), f'href="{INDEX}"')


class PeopleTests(PanelCase):
    def save(self, user: User, **fields: Any) -> Any:
        data = {"username": user.username, "email": "", "is_active": "on", **fields}
        return self.client.post(person_url(user), {name: value for name, value in data.items() if value is not None})

    def test_add_a_person_with_a_role(self) -> None:
        role = Group.objects.get(name="Training tenant")
        self.assertContains(self.client.get(ADD_PERSON), "open training")  # what the role allows

        response = self.client.post(
            ADD_PERSON,
            {
                "username": "ann",
                "email": "ann@example.com",
                "password1": PASSWORD,
                "password2": PASSWORD,
                "groups": [role.pk],
            },
        )

        self.assertEqual(response.status_code, 302)
        ann = authenticate(username="ann", password=PASSWORD)
        assert ann is not None
        self.assertEqual([app for app in ("library", "planner", "training") if can_open(ann, app)], ["training"])
        self.assertContains(self.client.get(PEOPLE), "Training tenant")

    def test_roles_and_the_planner_permission_are_changed_in_the_form(self) -> None:
        ann = User.objects.create_user("ann")
        role = Group.objects.get(name="Library visitor")
        planner = Permission.objects.get(codename="open_planner")

        self.save(ann, groups=[role.pk], user_permissions=[planner.pk])

        ann = User.objects.get(pk=ann.pk)
        self.assertEqual(
            [app for app in ("library", "planner", "training") if can_open(ann, app)], ["library", "planner"]
        )

    def test_an_owner_can_open_the_admin_and_a_former_one_cannot(self) -> None:
        ann = User.objects.create_user("ann")
        for owner in ("on", None):
            with self.subTest(owner=owner):
                self.save(ann, is_superuser=owner)
                ann.refresh_from_db()
                self.assertEqual((ann.is_superuser, ann.is_staff), (owner == "on", owner == "on"))

    def test_you_cannot_lock_yourself_out(self) -> None:
        for fields in ({"is_active": None, "is_superuser": "on"}, {"is_superuser": None}):
            with self.subTest(fields=fields):
                self.assertContains(self.save(self.owner, **fields), "This is you")
        delete = reverse("admin:auth_user_delete", args=[self.owner.pk])
        self.assertEqual(self.client.post(delete, {"post": "yes"}).status_code, 403)

        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_active and self.owner.is_superuser)

    def test_deleting_somebody_says_what_goes_with_them(self) -> None:
        ann = User.objects.create_user("ann")
        delete = reverse("admin:auth_user_delete", args=[ann.pk])
        self.assertContains(self.client.get(delete), "reviews, reads, lists")

        self.client.post(delete, {"post": "yes"})

        self.assertFalse(User.objects.filter(pk=ann.pk).exists())

    def test_a_password_is_set_for_somebody_else(self) -> None:
        ann = User.objects.create_user("ann")
        url = reverse("admin:auth_user_password_change", args=[ann.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"password1": PASSWORD, "password2": PASSWORD, "usable_password": "true"})
        self.assertIsNotNone(authenticate(username="ann", password=PASSWORD))


class EffectiveAccessTests(PanelCase):
    def test_the_list_says_what_each_account_opens_and_why(self) -> None:
        planner = User.objects.create_user("planner")
        planner.groups.set([Group.objects.get(name="Planner user")])
        planner.user_permissions.add(Permission.objects.get(codename="open_planner"))
        planner.groups.add(Group.objects.get(name="Herodotus user"))
        User.objects.create_user("nobody")
        User.objects.create_user("off", is_active=False, is_superuser=True)

        page = self.client.get(PEOPLE)

        self.assertContains(page, "Planner (Planner user, direct), Herodotus (Herodotus user)")
        self.assertContains(page, "everything (owner)")
        self.assertContains(page, "nothing (switched off)")
        for app in APP_PERMISSIONS:
            with self.subTest(app):
                found = dict(opened_by(User.objects.get(pk=planner.pk)))
                self.assertEqual(app in found, can_open(User.objects.get(pk=planner.pk), app))

    def test_a_grant_from_outside_the_apps_survives_a_save(self) -> None:
        ann = User.objects.create_user("ann")
        outside = Permission.objects.get(codename="view_group")
        ann.user_permissions.add(outside)

        self.assertContains(self.client.get(person_url(ann)), f'value="{outside.pk}" selected')
        data = {"username": "ann", "is_active": "on", "user_permissions": [outside.pk]}
        self.assertEqual(self.client.post(person_url(ann), data).status_code, 302)

        self.assertEqual(list(ann.user_permissions.all()), [outside])


class LastOwnerTests(PanelCase):
    """There is always an owner who can log in."""

    def password_url(self, user: User) -> str:
        return reverse("admin:auth_user_password_change", args=[user.pk])

    def disable(self, user: User) -> Any:
        return self.client.post(self.password_url(user), {"usable_password": "false", "unset-password": ""})

    def test_you_cannot_turn_your_own_password_off(self) -> None:
        User.objects.create_superuser("second", password=PASSWORD)

        self.assertContains(self.disable(self.owner), "This is you")

        self.assertIsNotNone(authenticate(username="owner", password=PASSWORD))

    def test_somebody_elses_password_can_be_turned_off(self) -> None:
        ann = User.objects.create_user("ann", password=PASSWORD)

        self.assertEqual(self.disable(ann).status_code, 302)

        self.assertIsNone(authenticate(username="ann", password=PASSWORD))
        self.assertContains(self.client.get(INDEX), "1 can log in, 1 as owner")

    def test_an_owner_without_a_password_cannot_take_the_last_usable_one_away(self) -> None:
        other = User.objects.create_superuser("other", password=PASSWORD)
        self.owner.set_unusable_password()
        self.owner.save()
        self.client.force_login(self.owner)
        url, delete = person_url(other), reverse("admin:auth_user_delete", args=[other.pk])

        for data in ({"username": "other", "is_active": "on"}, {"username": "other", "is_superuser": "on"}):
            self.assertContains(self.client.post(url, data), "No other owner could log in")
        self.assertContains(self.disable(other), "No other owner could log in")
        self.assertEqual(self.client.post(delete, {"post": "yes"}).status_code, 403)
        self.assertIsNotNone(authenticate(username="other", password=PASSWORD))

    def test_two_owners_cannot_demote_each_other(self) -> None:
        other = User.objects.create_superuser("other", password=PASSWORD)
        User.objects.filter(pk=self.owner.pk).update(is_superuser=False)  # the other got there first

        door = mock.patch.object(PanelSite, "has_permission", return_value=True)  # this request had passed it
        with door, mock.patch.object(PersonAdmin, "has_change_permission", return_value=True):
            response = self.client.post(person_url(other), {"username": "other", "is_active": "on"})

        self.assertContains(response, "No other owner could log in")
        self.assertTrue(User.objects.get(pk=other.pk).is_superuser)


def state_now(login: RefreshToken) -> str:
    return state(logins().get(pk=login.pk))


class ConnectionTests(PanelCase):
    """What the pages say of a login, and ending one person's."""

    def setUp(self) -> None:
        super().setUp()
        self.ann = User.objects.create_user("ann")
        self.ann.user_permissions.add(Permission.objects.get(codename="open_library"))
        self.app = make_client()

    def test_a_login_ends_when_the_provider_refuses_it(self) -> None:
        access, login = connect(self.app, self.ann, "a")
        now = timezone.now()
        RefreshToken.objects.update(created=now - LOGIN_KEPT - timedelta(minutes=30))  # (not what counts)
        second = timedelta(seconds=1)
        for expires, expected in (
            (now - LOGIN_KEPT + second, "works"),
            (now - LOGIN_KEPT, "expired"),
            (now - LOGIN_KEPT - second, "expired"),
        ):
            with self.subTest(expires=expires), mock.patch("django.utils.timezone.now", return_value=now):
                AccessToken.objects.filter(pk=access.pk).update(expires=expires)
                works = expected == "works"
                self.assertEqual(state_now(login), expected)
                self.assertEqual(live_logins().exists(), works)
                accepted = OAuth2Validator().validate_refresh_token("refresh-a", self.app, mock.Mock())
                self.assertEqual(accepted, works)

    def test_an_orphan_and_a_switched_off_person_are_listed_but_not_in_use(self) -> None:
        access, orphan = connect(self.app, self.ann, "a")
        access.delete()
        bob = User.objects.create_user("bob", is_active=False)
        connect(self.app, bob, "b")

        self.assertEqual(state_now(orphan), "broken: it can't be refreshed")
        self.assertFalse(OAuth2Validator().validate_refresh_token("refresh-a", self.app, mock.Mock()))
        self.assertContains(self.client.get(INDEX), "1 set up, 0 in use")
        page = self.client.get(CLIENTS)
        self.assertContains(page, ">ann</a>: broken: it can&#x27;t be refreshed")
        self.assertContains(page, ">bob</a>: off: the person can&#x27;t log in")

        data = {"action": "disconnect", "_selected_action": [self.app.pk]}
        self.assertContains(self.client.post(CLIENTS, data, follow=True), "Disconnected Claude: 2 people.")
        self.assertFalse(logins().exists())

    def test_each_person_is_listed_once_with_their_longest_login(self) -> None:
        connect(self.app, self.owner, "o")
        connect(self.app, self.ann, "new")
        old, _ = connect(self.app, self.ann, "old")
        AccessToken.objects.filter(pk=old.pk).update(expires=timezone.now() - LOGIN_KEPT)

        page = self.client.get(CLIENTS)

        self.assertContains(page, ">ann</a>: works", count=1)
        self.assertContains(page, ">owner</a>: works", count=1)
        self.assertNotContains(page, "expired")

    def test_a_person_s_page_says_what_each_login_reaches(self) -> None:
        self.assertContains(self.client.get(person_url(self.ann)), "none")
        access, _ = connect(self.app, self.ann, "a")
        AccessToken.objects.filter(pk=access.pk).update(scope="planner:read library:read")
        self.grant(self.ann, make_client("Half way"))

        page = self.client.get(person_url(self.ann))

        self.assertContains(page, "allowed: library:read, planner:read")
        self.assertContains(page, "works now: library:read<")
        self.assertContains(page, "A login not finished yet", count=1)
        self.assertNotContains(page, "access-a")
        self.ann.user_permissions.clear()
        self.assertContains(self.client.get(person_url(self.ann)), "works now: nothing")

    def test_one_person_is_disconnected_from_one_app_once_confirmed(self) -> None:
        other = make_client("Other")
        connect(self.app, self.ann, "ann")
        connect(self.app, self.owner, "owner")
        connect(other, self.ann, "other")
        self.grant(self.ann, self.app)
        kept = [self.grant(self.owner, self.app), self.grant(self.ann, other)]
        tokens = ("access-ann", "access-owner", "access-other")
        url = reverse("admin:auth_user_disconnect", args=[self.ann.pk, self.app.pk])
        self.assertContains(self.client.get(person_url(self.ann)), f'href="{url}"')

        self.assertContains(self.client.get(url), "Disconnect ann from Claude?")
        self.assertEqual([self.mcp_status(token) for token in tokens], [200, 200, 200])

        page = self.client.post(url, follow=True)

        self.assertRedirects(page, person_url(self.ann))
        self.assertContains(page, "Disconnected ann from Claude.")
        self.assertEqual([self.mcp_status(token) for token in tokens], [401, 200, 200])
        self.assertEqual(set(get_grant_model().objects.all()), set(kept))
        self.assertEqual(LogEntry.objects.filter(change_message__startswith="Disconnected").count(), 2)

    def test_only_owners_disconnect(self) -> None:
        connect(self.app, self.owner, "a")
        url = reverse("admin:auth_user_disconnect", args=[self.owner.pk, self.app.pk])
        self.client.force_login(self.ann)
        self.assertRedirects(
            self.client.post(url), f"{reverse('admin:login')}?next={url}", fetch_redirect_response=False
        )
        self.assertEqual(self.mcp_status("access-a"), 200)

        self.client.force_login(self.owner)
        for args in ([self.owner.pk, 999], [999, self.app.pk]):
            self.assertEqual(self.client.post(reverse("admin:auth_user_disconnect", args=args)).status_code, 404)

    def grant(self, user: User, client: Any) -> Any:
        """A login half way through."""
        return get_grant_model().objects.create(
            user=user,
            application=client,
            code=f"code-{user.pk}-{client.pk}",
            expires=timezone.now() + timedelta(minutes=1),
            redirect_uri="https://claude.ai/api/mcp/auth_callback",
        )


class ClientTests(PanelCase):
    def test_the_secret_of_a_new_app_shows_once(self) -> None:
        uris = "https://claude.ai/api/mcp/auth_callback"
        self.assertContains(self.client.get(ADD_CLIENT), uris)  # filled in

        page = self.client.post(ADD_CLIENT, {"name": "Claude", "redirect_uris": uris})

        client = get_application_model().objects.get()
        shown = re.findall(r"<code>(.+?)</code>", page.content.decode())
        self.assertEqual(shown[0], client.client_id)
        self.assertTrue(check_password(shown[1], client.client_secret))
        self.assertEqual((client.client_type, client.authorization_grant_type), ("confidential", "authorization-code"))
        self.assertNotIn(shown[1], str(page.cookies))

        url = reverse("admin:oauth2_provider_application_change", args=[client.pk])
        self.client.post(url, {"name": "Claude on the web", "redirect_uris": uris})
        client.refresh_from_db()
        self.assertEqual(client.name, "Claude on the web")
        self.assertTrue(check_password(shown[1], client.client_secret))  # editing leaves the secret alone

    def test_names_are_unique_and_addresses_checked(self) -> None:
        make_client()
        page = self.client.post(ADD_CLIENT, {"name": "Claude", "redirect_uris": "javascript:alert(1)"})
        self.assertContains(page, "already an app with this name")
        self.assertContains(page, 'class="errorlist"', count=2)

    def test_disconnecting_ends_the_logins_and_keeps_the_app(self) -> None:
        client, other = make_client(), make_client("Other")
        connect(client, self.owner, "a")
        connect(other, self.owner, "b")
        self.assertContains(self.client.get(CLIENTS), ">owner</a>: works", count=2)

        self.assertEqual(self.mcp_status("access-a"), 200)
        data = {"action": "disconnect", "_selected_action": [client.pk]}
        self.assertContains(self.client.post(CLIENTS, data, follow=True), "Disconnected Claude: 1 person.")

        self.assertEqual((self.mcp_status("access-a"), self.mcp_status("access-b")), (401, 200))
        self.assertFalse(RefreshToken.objects.filter(application=client, revoked=None).exists())
        self.assertTrue(get_application_model().objects.filter(pk=client.pk).exists())


class AdminBudgetTests(QueryBudgetCase):
    made = 0

    def setUp(self) -> None:
        self.owner = User.objects.create_superuser("owner", password="p")
        self.client.force_login(self.owner)
        self.grow(1)

    def grow(self, count: int) -> None:
        for _ in range(count):
            self.made += 1
            user = User.objects.create_user(f"user{self.made}")
            user.groups.set(Group.objects.all())
            ApiToken.issue(user)
            client = make_client(f"app{self.made}")
            connect(client, user, str(self.made))
            connect(client, self.owner, f"owner{self.made}")

    def test_overview(self) -> None:
        self.assert_budget(lambda: self.client.get(INDEX), 22)

    def test_people(self) -> None:
        self.assert_budget(lambda: self.client.get(PEOPLE), 8)

    def test_a_person(self) -> None:
        self.client.get(person_url(self.owner))  # (the first one also looks up the content types)
        self.assert_budget(lambda: self.client.get(person_url(self.owner)), 11)

    def test_connected_apps(self) -> None:
        self.assert_budget(lambda: self.client.get(CLIENTS), 8)

    def test_tokens(self) -> None:
        self.assert_budget(lambda: self.client.get(reverse("admin:library_apitoken_changelist")), 8)
