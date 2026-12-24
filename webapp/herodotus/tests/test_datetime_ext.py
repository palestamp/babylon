import datetime as _dt
import typing
import unittest
from datetime import timedelta

from herodotus.datetime_ext import HistoricalDateTime


class HistoricalDateTimeCreationTests(unittest.TestCase):
    """Test HistoricalDateTime creation and validation"""

    def test_creation_valid_dates(self) -> None:
        """Test creating HistoricalDateTime with valid dates"""
        dt = HistoricalDateTime(2023, 12, 25)
        self.assertEqual(dt.y, 2023)
        self.assertEqual(dt.m, 12)
        self.assertEqual(dt.d, 25)
        self.assertEqual(dt.hh, 0)
        self.assertEqual(dt.mm, 0)

    def test_creation_with_time(self) -> None:
        """Test creating HistoricalDateTime with time components"""
        dt = HistoricalDateTime(2023, 12, 25, 14, 30)
        self.assertEqual(dt.y, 2023)
        self.assertEqual(dt.m, 12)
        self.assertEqual(dt.d, 25)
        self.assertEqual(dt.hh, 14)
        self.assertEqual(dt.mm, 30)

    def test_creation_invalid_month(self) -> None:
        """Test creating HistoricalDateTime with invalid month"""
        with self.assertRaises(ValueError):
            HistoricalDateTime(2023, 0, 15)
        with self.assertRaises(ValueError):
            HistoricalDateTime(2023, 13, 15)

    def test_creation_invalid_day(self) -> None:
        """Test creating HistoricalDateTime with invalid day"""
        with self.assertRaises(ValueError):
            HistoricalDateTime(2023, 2, 29)  # Not a leap year
        with self.assertRaises(ValueError):
            HistoricalDateTime(2023, 4, 31)  # April has 30 days

    def test_leap_year_validation(self) -> None:
        """Test leap year validation"""
        # Valid leap year dates
        HistoricalDateTime(2000, 2, 29)  # Divisible by 400
        HistoricalDateTime(2024, 2, 29)  # Divisible by 4

        # Invalid leap year date
        with self.assertRaises(ValueError):
            HistoricalDateTime(1900, 2, 29)  # Divisible by 100, not 400

    def test_extreme_years(self) -> None:
        """Test extreme year values"""
        # Very ancient dates
        ancient = HistoricalDateTime(-10000, 6, 15)
        self.assertEqual(ancient.y, -10000)

        # Very future dates
        future = HistoricalDateTime(50000, 12, 31)
        self.assertEqual(future.y, 50000)

        # Year zero
        year_zero = HistoricalDateTime(0, 1, 1)
        self.assertEqual(year_zero.y, 0)


class HistoricalDateTimePropertiesTests(unittest.TestCase):
    """Test HistoricalDateTime computed properties"""

    def test_jdn_property(self) -> None:
        """Test Julian Day Number property"""
        dt = HistoricalDateTime(2023, 12, 25)
        jdn = dt.jdn
        self.assertIsInstance(jdn, int)
        self.assertGreater(jdn, 0)

    def test_minute_of_day_property(self) -> None:
        """Test minute_of_day property"""
        dt = HistoricalDateTime(2023, 12, 25, 14, 30)
        expected_minute = 14 * 60 + 30
        self.assertEqual(dt.minute_of_day, expected_minute)

        # Test edge cases
        midnight = HistoricalDateTime(2023, 12, 25, 0, 0)
        self.assertEqual(midnight.minute_of_day, 0)

        end_of_day = HistoricalDateTime(2023, 12, 25, 23, 59)
        self.assertEqual(end_of_day.minute_of_day, 23 * 60 + 59)

    def test_key_property(self) -> None:
        """Test key property for sorting and comparison"""
        dt = HistoricalDateTime(2023, 12, 25, 14, 30)
        key = dt.key
        self.assertIsInstance(key, int)

        # Test int() conversion
        self.assertEqual(int(dt), key)

    def test_key_ordering(self) -> None:
        """Test that keys maintain chronological order"""
        dt1 = HistoricalDateTime(2023, 12, 25, 14, 30)
        dt2 = HistoricalDateTime(2023, 12, 25, 14, 31)
        dt3 = HistoricalDateTime(2023, 12, 26, 0, 0)

        self.assertLess(dt1.key, dt2.key)
        self.assertLess(dt2.key, dt3.key)
        self.assertLess(dt1.key, dt3.key)


class HistoricalDateTimeIOTests(unittest.TestCase):
    """Test HistoricalDateTime I/O operations"""

    def test_to_iso_date_only(self) -> None:
        """Test ISO output for date-only values"""
        dt = HistoricalDateTime(2023, 12, 25)
        self.assertEqual(dt.to_iso(), "2023-12-25T00:00")
        self.assertEqual(str(dt), "2023-12-25T00:00")

    def test_to_iso_with_time(self) -> None:
        """Test ISO output with time components"""
        dt = HistoricalDateTime(2023, 12, 25, 14, 30)
        self.assertEqual(dt.to_iso(), "2023-12-25T14:30")
        self.assertEqual(str(dt), "2023-12-25T14:30")

    def test_to_iso_large_years(self) -> None:
        """Test ISO output for large years"""
        dt = HistoricalDateTime(12345, 1, 1)
        self.assertEqual(dt.to_iso(), "+12345-01-01T00:00")

        dt = HistoricalDateTime(-1000, 6, 15, 12, 0)
        self.assertEqual(dt.to_iso(), "-1000-06-15T12:00")

    def test_repr(self) -> None:
        """Test string representation"""
        dt = HistoricalDateTime(2023, 12, 25, 14, 30)
        expected = "HistoricalDateTime('2023-12-25T14:30')"
        self.assertEqual(repr(dt), expected)

    def test_from_iso_date_only(self) -> None:
        """Test parsing ISO date-only strings"""
        dt = HistoricalDateTime.from_iso("2023-12-25")
        self.assertEqual(dt.y, 2023)
        self.assertEqual(dt.m, 12)
        self.assertEqual(dt.d, 25)
        self.assertEqual(dt.hh, 0)
        self.assertEqual(dt.mm, 0)

    def test_from_iso_with_time(self) -> None:
        """Test parsing ISO strings with time"""
        dt = HistoricalDateTime.from_iso("2023-12-25T14:30")
        self.assertEqual(dt.y, 2023)
        self.assertEqual(dt.m, 12)
        self.assertEqual(dt.d, 25)
        self.assertEqual(dt.hh, 14)
        self.assertEqual(dt.mm, 30)

    def test_from_iso_with_seconds(self) -> None:
        """Test parsing ISO strings with seconds"""
        dt = HistoricalDateTime.from_iso("2023-12-25T14:30:59")
        self.assertEqual(dt.y, 2023)
        self.assertEqual(dt.m, 12)
        self.assertEqual(dt.d, 25)
        self.assertEqual(dt.hh, 14)
        self.assertEqual(dt.mm, 30)

    def test_from_iso_with_fseconds(self) -> None:
        """Test parsing ISO strings with seconds"""
        dt = HistoricalDateTime.from_iso("2023-12-25T14:30:59.123")
        self.assertEqual(dt.y, 2023)
        self.assertEqual(dt.m, 12)
        self.assertEqual(dt.d, 25)
        self.assertEqual(dt.hh, 14)
        self.assertEqual(dt.mm, 30)

    def test_from_iso_large_years(self) -> None:
        """Test parsing ISO strings with large years"""
        dt = HistoricalDateTime.from_iso("+12345-01-01")
        self.assertEqual(dt.y, 12345)

        dt = HistoricalDateTime.from_iso("-1000-06-15T12:00")
        self.assertEqual(dt.y, -1000)
        self.assertEqual(dt.m, 6)
        self.assertEqual(dt.d, 15)
        self.assertEqual(dt.hh, 12)
        self.assertEqual(dt.mm, 0)

    def test_from_iso_invalid(self) -> None:
        """Test parsing invalid ISO strings"""
        invalid_strings = [
            "invalid",
            "2023-13-01",
            "2023-02-30",
            "2023/12/25",
        ]

        for invalid_str in invalid_strings:
            with self.subTest(invalid_str=invalid_str), self.assertRaises(ValueError):
                HistoricalDateTime.from_iso(invalid_str)

    def test_iso_roundtrip(self) -> None:
        """Test ISO string roundtrip conversion"""
        original = HistoricalDateTime(2023, 12, 25, 14, 30)
        iso_str = original.to_iso()
        reconstructed = HistoricalDateTime.from_iso(iso_str)
        self.assertEqual(original, reconstructed)

    def test_key_roundtrip(self) -> None:
        """Test key-based roundtrip conversion"""
        original = HistoricalDateTime(2023, 12, 25, 14, 30)
        key = original.key
        reconstructed = HistoricalDateTime.from_key(key)
        self.assertEqual(original, reconstructed)

    def test_from_key_various_values(self) -> None:
        """Test from_key with various key values"""
        test_cases = [
            HistoricalDateTime(1, 1, 1),
            HistoricalDateTime(2000, 1, 1, 12, 0),
            HistoricalDateTime(-1000, 6, 15, 23, 59),
            HistoricalDateTime(10000, 12, 31, 0, 1),
        ]

        for original in test_cases:
            with self.subTest(original=original):
                key = original.key
                reconstructed = HistoricalDateTime.from_key(key)
                self.assertEqual(original, reconstructed)


class HistoricalDateTimeStandardLibraryInteropTests(unittest.TestCase):
    """Test interoperability with standard library datetime"""

    @typing.no_type_check
    def test_to_datetime_valid_range(self) -> None:
        """Test conversion to standard datetime for valid year range"""
        dt = HistoricalDateTime(2023, 12, 25, 14, 30)
        std_dt = dt.to_datetime()

        self.assertIsNotNone(std_dt)
        self.assertEqual(std_dt.year, 2023)
        self.assertEqual(std_dt.month, 12)
        self.assertEqual(std_dt.day, 25)
        self.assertEqual(std_dt.hour, 14)
        self.assertEqual(std_dt.minute, 30)
        self.assertEqual(std_dt.second, 0)

    def test_to_datetime_invalid_range(self) -> None:
        """Test conversion to standard datetime for invalid year range"""
        dt_large = HistoricalDateTime(10000, 1, 1)
        self.assertIsNone(dt_large.to_datetime())

        dt_negative = HistoricalDateTime(-100, 1, 1)
        self.assertIsNone(dt_negative.to_datetime())

        dt_zero = HistoricalDateTime(0, 1, 1)
        self.assertIsNone(dt_zero.to_datetime())

    def test_from_datetime(self) -> None:
        """Test creation from standard datetime"""
        std_dt = _dt.datetime(2023, 12, 25, 14, 30, 45, 123456)
        hist_dt = HistoricalDateTime.from_datetime(std_dt)

        self.assertEqual(hist_dt.y, 2023)
        self.assertEqual(hist_dt.m, 12)
        self.assertEqual(hist_dt.d, 25)
        self.assertEqual(hist_dt.hh, 14)
        self.assertEqual(hist_dt.mm, 30)

    def test_datetime_roundtrip(self) -> None:
        """Test roundtrip conversion with standard datetime"""
        std_dt = _dt.datetime(2023, 12, 25, 14, 30)
        hist_dt = HistoricalDateTime.from_datetime(std_dt)
        converted_back = hist_dt.to_datetime()

        self.assertEqual(std_dt, converted_back)


class HistoricalDateTimeComparisonTests(unittest.TestCase):
    """Test comparison operations"""

    def test_equality(self) -> None:
        """Test equality comparison"""
        dt1 = HistoricalDateTime(2023, 12, 25, 14, 30)
        dt2 = HistoricalDateTime(2023, 12, 25, 14, 30)
        dt3 = HistoricalDateTime(2023, 12, 25, 14, 31)

        self.assertEqual(dt1, dt2)
        self.assertNotEqual(dt1, dt3)
        self.assertNotEqual(dt1, "not a datetime")

    def test_ordering(self) -> None:
        """Test ordering comparisons"""
        dt1 = HistoricalDateTime(2023, 12, 25, 14, 30)
        dt2 = HistoricalDateTime(2023, 12, 25, 14, 31)
        dt3 = HistoricalDateTime(2023, 12, 26, 0, 0)

        self.assertTrue(dt1 < dt2)
        self.assertTrue(dt2 < dt3)
        self.assertTrue(dt1 < dt3)

        self.assertTrue(dt3 > dt2)
        self.assertTrue(dt2 > dt1)
        self.assertTrue(dt3 > dt1)

        self.assertTrue(dt1 <= dt2)
        self.assertTrue(dt1 <= dt1)  # noqa: PLR0124
        self.assertTrue(dt3 >= dt2)
        self.assertTrue(dt1 >= dt1)  # noqa: PLR0124

    def test_ordering_across_years(self) -> None:
        """Test ordering across different years"""
        ancient = HistoricalDateTime(-1000, 1, 1)
        medieval = HistoricalDateTime(1066, 10, 14)
        modern = HistoricalDateTime(2023, 12, 25)

        self.assertTrue(ancient < medieval)
        self.assertTrue(medieval < modern)
        self.assertTrue(ancient < modern)

    def test_hash(self) -> None:
        """Test hash function"""
        dt1 = HistoricalDateTime(2023, 12, 25, 14, 30)
        dt2 = HistoricalDateTime(2023, 12, 25, 14, 30)
        dt3 = HistoricalDateTime(2023, 12, 25, 14, 31)

        self.assertEqual(hash(dt1), hash(dt2))
        self.assertNotEqual(hash(dt1), hash(dt3))

        # Can be used in sets
        dt_set = {dt1, dt2, dt3}
        self.assertEqual(len(dt_set), 2)

    def test_sorting(self) -> None:
        """Test sorting large dataset of HistoricalDateTime objects"""
        dates = [
            HistoricalDateTime(-1000, 1, 1),
            HistoricalDateTime(2023, 12, 25, 14, 30),
            HistoricalDateTime(0, 1, 1),
            HistoricalDateTime(1066, 10, 14, 9, 0),
            HistoricalDateTime(2023, 12, 25, 14, 29),
            HistoricalDateTime(10000, 1, 1),
        ]

        sorted_dates = sorted(dates)

        # Verify correct order
        expected_order = [
            HistoricalDateTime(-1000, 1, 1),
            HistoricalDateTime(0, 1, 1),
            HistoricalDateTime(1066, 10, 14, 9, 0),
            HistoricalDateTime(2023, 12, 25, 14, 29),
            HistoricalDateTime(2023, 12, 25, 14, 30),
            HistoricalDateTime(10000, 1, 1),
        ]

        self.assertEqual(sorted_dates, expected_order)


class HistoricalDateTimeArithmeticTests(unittest.TestCase):
    """Test arithmetic operations"""

    def test_add_days(self) -> None:
        """Test adding days"""
        dt = HistoricalDateTime(2023, 12, 25)

        # Add positive days
        future = dt.add_days(7)
        self.assertEqual(future.y, 2024)
        self.assertEqual(future.m, 1)
        self.assertEqual(future.d, 1)

        # Add negative days (subtract)
        past = dt.add_days(-7)
        self.assertEqual(past.y, 2023)
        self.assertEqual(past.m, 12)
        self.assertEqual(past.d, 18)

    def test_add_minutes(self) -> None:
        """Test adding minutes"""
        dt = HistoricalDateTime(2023, 12, 25, 23, 30)

        # Add minutes within same day
        same_day = dt.add_minutes(15)
        self.assertEqual(same_day.hh, 23)
        self.assertEqual(same_day.mm, 45)

        # Add minutes to next day
        next_day = dt.add_minutes(60)
        self.assertEqual(next_day.y, 2023)
        self.assertEqual(next_day.m, 12)
        self.assertEqual(next_day.d, 26)
        self.assertEqual(next_day.hh, 0)
        self.assertEqual(next_day.mm, 30)

    def test_replace(self) -> None:
        """Test replace method"""
        dt = HistoricalDateTime(2023, 12, 25, 14, 30)

        # Replace year
        new_year = dt.replace(y=2024)
        self.assertEqual(new_year.y, 2024)
        self.assertEqual(new_year.m, 12)
        self.assertEqual(new_year.d, 25)

        # Replace multiple components
        replaced = dt.replace(m=6, d=15, hh=12)
        self.assertEqual(replaced.y, 2023)
        self.assertEqual(replaced.m, 6)
        self.assertEqual(replaced.d, 15)
        self.assertEqual(replaced.hh, 12)
        self.assertEqual(replaced.mm, 30)

    def test_add_timedelta(self) -> None:
        """Test adding timedelta objects"""
        dt = HistoricalDateTime(2023, 12, 25, 12, 0)

        # Add days
        td_days = timedelta(days=3)
        result = dt + td_days
        self.assertEqual(result.y, 2023)
        self.assertEqual(result.m, 12)
        self.assertEqual(result.d, 28)

        # Add hours and minutes
        td_time = timedelta(hours=2, minutes=30)
        result = dt + td_time
        self.assertEqual(result.hh, 14)
        self.assertEqual(result.mm, 30)

        # Add complex timedelta
        td_complex = timedelta(days=1, hours=25, minutes=90, seconds=30)
        result = dt + td_complex
        # 25 hours = 1 day + 1 hour, 90 minutes = 1 hour + 30 minutes
        # Total: 2 days, 2 hours, 30 minutes (seconds dropped)
        self.assertEqual(result.y, 2023)
        self.assertEqual(result.m, 12)
        self.assertEqual(result.d, 27)
        self.assertEqual(result.hh, 14)
        self.assertEqual(result.mm, 30)

    @typing.no_type_check
    def test_subtract_datetime(self) -> None:
        """Test subtracting HistoricalDateTime objects"""
        dt1 = HistoricalDateTime(2023, 12, 25, 14, 30)
        dt2 = HistoricalDateTime(2023, 12, 25, 12, 0)

        diff = dt1 - dt2
        self.assertIsInstance(diff, timedelta)
        self.assertEqual(diff.total_seconds(), 2.5 * 3600)  # 2.5 hours

    @typing.no_type_check
    def test_subtract_timedelta(self) -> None:
        """Test subtracting timedelta objects"""
        dt = HistoricalDateTime(2023, 12, 25, 14, 30)
        td = timedelta(hours=2, minutes=15)

        result = dt - td
        self.assertEqual(result.hh, 12)
        self.assertEqual(result.mm, 15)

    @typing.no_type_check
    def test_invalid_arithmetic(self) -> None:
        """Test invalid arithmetic operations"""
        dt = HistoricalDateTime(2023, 12, 25)

        # Should return NotImplemented, not raise TypeError directly
        result = dt.__add__(5)
        self.assertEqual(result, NotImplemented)

        result = dt.__sub__("invalid")
        self.assertEqual(result, NotImplemented)


class HistoricalDateTimeEdgeCaseTests(unittest.TestCase):
    """Test edge cases and boundary conditions"""

    def test_year_zero(self) -> None:
        """Test year 0 (1 BC in astronomical numbering)"""
        dt = HistoricalDateTime(0, 1, 1)
        self.assertEqual(dt.y, 0)
        self.assertEqual(dt.to_iso(), "0000-01-01T00:00")

    def test_very_ancient_dates(self) -> None:
        """Test very ancient dates"""
        dt = HistoricalDateTime(-10000, 6, 15, 12, 30)
        self.assertEqual(dt.y, -10000)
        self.assertEqual(dt.to_iso(), "-10000-06-15T12:30")

    def test_very_future_dates(self) -> None:
        """Test very future dates"""
        dt = HistoricalDateTime(50000, 12, 31, 23, 59)
        self.assertEqual(dt.y, 50000)
        self.assertEqual(dt.to_iso(), "+50000-12-31T23:59")

    def test_extreme_time_normalization(self) -> None:
        """Test extreme time value normalization"""
        # Many hours and minutes
        dt = HistoricalDateTime(2023, 12, 25, 48, 1500)  # 48 hours, 1500 minutes
        # 1500 minutes = 25 hours, so total 73 hours = 3 days + 1 hour
        self.assertEqual(dt.y, 2023)
        self.assertEqual(dt.m, 12)
        self.assertEqual(dt.d, 28)
        self.assertEqual(dt.hh, 1)
        self.assertEqual(dt.mm, 0)

    def test_key_space_coverage(self) -> None:
        """Test that key values cover expected range"""
        # Very ancient date
        ancient = HistoricalDateTime(-10000, 1, 1)
        ancient_key = ancient.key

        # Very future date
        future = HistoricalDateTime(10000, 12, 31, 23, 59)
        future_key = future.key

        # Ensure keys are different and in expected order
        self.assertLess(ancient_key, future_key)

        # Ensure keys fit in reasonable integer range (64-bit)
        self.assertGreater(ancient_key, -(2**63))
        self.assertLess(future_key, 2**63)


if __name__ == "__main__":
    unittest.main()
