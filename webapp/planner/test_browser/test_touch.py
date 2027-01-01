"""The week under a finger: a swipe scrolls it, also from a block, and only a hold lifts a block to drag it."""

from datetime import datetime, time, timedelta
from typing import Any

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from planner.models import Series, Skip
from planner.test_browser.test_planner import zone_at
from webapp.harness import VIEWPORTS, BrowserTestCase, browser_test

LONGER_THAN_THE_HOLD = 600  # ms


@override_settings(TIME_ZONE=zone_at(13))
@browser_test
class TestTouch(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        browser = self.page.context.browser
        assert browser is not None
        context = browser.new_context(has_touch=True, viewport=VIEWPORTS["mobile"])
        self.addCleanup(context.close)
        context.add_cookies(self.page.context.cookies())  # type: ignore[arg-type]  # what one gives, the other takes
        self.phone = context.new_page()
        self.phone.on("pageerror", lambda e: self.js_errors.append(str(e)))
        self.fingers = context.new_cdp_session(self.phone)  # (Playwright's touchscreen only taps)

        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday()) + timedelta(days=7)
        self.start = timezone.make_aware(datetime.combine(monday + timedelta(days=1), time(10)))
        self.dentist = Series.objects.create(
            title="Dentist", kind=Series.Kind.SINGLE, start=self.start, duration_minutes=60
        )
        self.phone.goto(self.url(reverse("planner:week") + f"?start={monday.isoformat()}"))
        self.block = self.phone.locator(".week-event", has_text="Dentist")
        self.block.scroll_into_view_if_needed()
        self.hour = self._box(self.phone.locator(".week-col").first)["height"] / 18
        # each change is a post to the server: a drop that saves nothing sends none
        self.posts: list[str] = []
        self.phone.on("request", lambda r: self.posts.append(r.url) if r.method == "POST" else None)

    def _box(self, locator: Any) -> Any:
        box = locator.bounding_box()
        assert box is not None
        return box

    def _touch(self, kind: str, *points: tuple[float, float]) -> None:
        self.fingers.send(
            "Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": x, "y": y} for x, y in points]}
        )

    def _press(self, from_bottom: float | None = None) -> None:
        """Put a finger on the block: near its top, or so far from its bottom."""
        box = self._box(self.block)
        self.x = box["x"] + box["width"] / 2
        self.y = box["y"] + (12 if from_bottom is None else box["height"] - from_bottom)
        self._touch("touchStart", (self.x, self.y))

    def _slide(self, dx: float, dy: float, steps: int = 10) -> None:
        x, y = self.x, self.y
        for step in range(1, steps + 1):
            self.x, self.y = x + dx * step / steps, y + dy * step / steps
            self._touch("touchMove", (self.x, self.y))
            self.phone.wait_for_timeout(16)

    def _hold(self) -> None:
        self.phone.wait_for_timeout(LONGER_THAN_THE_HOLD)
        expect(self.phone.locator(".week-event.held")).to_have_count(1)

    def _release(self) -> None:
        self._touch("touchEnd")
        expect(self.phone.locator(".week-event.held")).to_have_count(0)

    def _scrolled(self) -> tuple[float, float]:
        left, top = self.phone.evaluate("[document.querySelector('.week-wrap').scrollLeft, window.scrollY]")
        return left, top

    def _assert_untouched(self) -> None:
        self.phone.wait_for_timeout(300)  # time for a post or a dialog that shouldn't come
        self.assertEqual(self.posts, [])
        self.assertFalse(Skip.objects.exists())
        expect(self.phone.locator(".week-modal:visible")).to_have_count(0)
        self.assertEqual(self.block.evaluate("b => b.style.transform"), "")
        self.assert_no_js_errors()

    def test_a_swipe_from_a_block_scrolls_the_week_and_moves_nothing(self) -> None:
        for by, from_bottom in (((-100, 0), None), ((0, -100), None), ((-100, 0), 3)):  # (3: its edge)
            with self.subTest(by=by, from_bottom=from_bottom):
                left, top = self._scrolled()
                self._press(from_bottom)
                self._slide(*by)
                expect(self.phone.locator(".week-event:is(.held, .dragging, .resizing)")).to_have_count(0)
                self._release()

                self._assert_untouched()
                now_left, now_top = self._scrolled()
                self.assertGreater(now_left - left if by[0] else now_top - top, 50)

    def test_a_tap_opens_the_dialog(self) -> None:
        self._press()
        self._release()

        expect(self.phone.locator(".week-modal:visible")).to_contain_text("Dentist")
        self.assertEqual(self.posts, [])

    def test_a_held_block_is_dragged_and_the_week_stays(self) -> None:
        before = self._scrolled()
        self._press()
        self._slide(3, 3, steps=2)  # a finger is never quite still
        self._hold()
        self._slide(0, 2 * self.hour)
        self.assertEqual(self._scrolled(), before)
        self._release()

        expect(self.phone.locator(".week-event.pinned", has_text="Dentist")).to_contain_text("12:00")
        self.assertEqual(Skip.objects.get(series=self.dentist).moved_to, self.start + timedelta(hours=2))
        expect(self.phone.locator(".week-modal:visible")).to_have_count(0)
        self.assert_no_js_errors()

    def test_a_held_edge_changes_the_length(self) -> None:
        self._press(from_bottom=3)
        self._hold()
        self._slide(0, self.hour)
        self._release()

        expect(self.block).to_have_attribute("data-minutes", "120")
        skip = Skip.objects.get(series=self.dentist)
        self.assertEqual((skip.duration_minutes, skip.moved_to), (120, skip.original_start))
        self.assert_no_js_errors()

    def test_a_block_let_go_where_it_was_saves_nothing(self) -> None:
        self._press()
        self._hold()
        self._release()
        self._assert_untouched()

        self._press()
        self._hold()
        self._slide(0, self.hour)
        self._slide(0, -self.hour)
        self._release()
        self._assert_untouched()

    def test_a_held_block_is_dragged_into_the_week_before(self) -> None:
        monday = timezone.localdate(self.start) - timedelta(days=8)
        self._press()
        self._hold()
        column = self._box(self.phone.locator(".week-col").first)
        self._slide(column["x"] - 10 - self.x, 0)  # beside the days
        expect(self.phone.locator(f".week-col[data-date='{monday.isoformat()}']")).to_have_count(1)
        self._slide(column["x"] + 60 - self.x, 0)  # (the block that was touched is no longer in the grid)
        self._release()

        expect(self.phone.locator(".week-col").first.locator(".week-event.pinned")).to_contain_text("Dentist")
        self.assertEqual(Skip.objects.get(series=self.dentist).moved_to, self.start - timedelta(days=8))
        self.assert_no_js_errors()

    def test_a_second_finger_does_not_take_over_a_drag(self) -> None:
        self._press()
        self._hold()
        self._slide(0, self.hour)
        self._touch("touchStart", (self.x, self.y), (self.x, self.y + 200))
        self._touch("touchMove", (self.x, self.y), (self.x, self.y + 260))
        self._touch("touchMove", (self.x, self.y))  # one point fewer: that finger is lifted
        expect(self.phone.locator(".week-event.held")).to_have_count(1)
        self._release()

        expect(self.phone.locator(".week-event.pinned", has_text="Dentist")).to_contain_text("11:00")
        self.assert_no_js_errors()

    def test_a_priority_is_dragged_after_a_hold_and_a_swipe_leaves_it(self) -> None:
        Series.objects.create(title="French", kind=Series.Kind.CHAIN, priority=self.dentist.priority)
        self.phone.goto(self.url(reverse("planner:series_list") + "?view=priorities"))
        rows, french = self.phone.locator(".planner-level"), self.phone.locator(".planner-chip", has_text="French")
        for hold, count in ((0, 1), (LONGER_THAN_THE_HOLD, 2)):
            with self.subTest(hold=hold):
                box, top = self._box(french), self._box(self.phone.locator(".planner-gap").first)
                x, y = box["x"] + 20, box["y"] + box["height"] / 2
                point = {"x": x, "y": y}
                self.fingers.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]})
                self.phone.wait_for_timeout(hold)
                for to in (y - 15, top["y"] + 6):
                    point = {"x": x, "y": to}
                    self.fingers.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [point]})
                self.fingers.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
                expect(rows).to_have_count(count)
        expect(rows.first).to_contain_text("French")
        self.assert_no_js_errors()
