/**
 * Date utilities for js-joda integration
 * Provides conversion helpers between native Date, ISO strings, and js-joda types
 */

import {
  LocalDateTime,
  ZonedDateTime,
  Instant,
  ZoneId,
  DateTimeFormatter,
  ChronoUnit,
  Duration
} from '@js-joda/core';
import { TimeUnit } from '@app/types';

// Time constants using js-joda Duration
export const MILLIS_PER_MINUTE = Duration.ofMinutes(1).toMillis();
export const MILLIS_PER_HOUR = Duration.ofHours(1).toMillis();
export const MILLIS_PER_DAY = Duration.ofDays(1).toMillis();
export const MILLIS_PER_WEEK = Duration.ofDays(7).toMillis();
export const MILLIS_PER_MONTH = Duration.ofDays(30).toMillis(); // Approximate
export const MILLIS_PER_YEAR = Duration.ofDays(365).toMillis(); // Approximate
export const MILLIS_PER_DECADE = Duration.ofDays(365 * 10).toMillis();
export const MILLIS_PER_CENTURY = Duration.ofDays(365 * 100).toMillis();
export const MILLIS_PER_MILLENNIUM = Duration.ofDays(365 * 1000).toMillis();

/**
 * Convert ISO string to LocalDateTime
 * Handles both timezone-aware and timezone-naive ISO strings
 */
export function parseISOString(isoString: string): LocalDateTime {
  try {
    // First try parsing as ZonedDateTime (with timezone) and convert to LocalDateTime
    if (isoString.includes('+') || isoString.includes('Z') || isoString.match(/[+-]\d{2}:\d{2}$/)) {
      const zonedDateTime = ZonedDateTime.parse(isoString);
      return zonedDateTime.toLocalDateTime();
    }
    // Fallback to LocalDateTime parsing for timezone-naive strings
    return LocalDateTime.parse(isoString);
  } catch (error) {
    // If both fail, try parsing as Instant and convert to LocalDateTime
    try {
      const instant = Instant.parse(isoString);
      return LocalDateTime.ofInstant(instant, ZoneId.systemDefault());
    } catch (secondError) {
      console.error('Failed to parse ISO string:', isoString, error, secondError);
      throw error;
    }
  }
}

/**
 * Convert LocalDateTime to ISO string
 * Outputs in the format expected by Django (ISO format with 'T' separator)
 */
export function toISOString(dateTime: LocalDateTime): string {
  return dateTime.format(DateTimeFormatter.ISO_LOCAL_DATE_TIME);
}

/**
 * Convert native Date to LocalDateTime
 */
export function fromDate(date: Date): LocalDateTime {
  return LocalDateTime.ofInstant(Instant.ofEpochMilli(date.getTime()), ZoneId.systemDefault());
}

/**
 * Convert LocalDateTime to native Date
 */
export function toDate(dateTime: LocalDateTime): Date {
  return new Date(dateTime.atZone(ZoneId.systemDefault()).toInstant().toEpochMilli());
}

/**
 * Get current LocalDateTime
 */
export function now(): LocalDateTime {
  return LocalDateTime.now();
}

/**
 * Get epoch milliseconds from LocalDateTime
 */
export function toEpochMillis(dateTime: LocalDateTime): number {
  return dateTime.atZone(ZoneId.systemDefault()).toInstant().toEpochMilli();
}

/**
 * Create LocalDateTime from epoch milliseconds
 */
export function fromEpochMillis(epochMillis: number): LocalDateTime {
  // Ensure we have an integer value for milliseconds
  const millisInt = Math.round(epochMillis);
  return LocalDateTime.ofInstant(Instant.ofEpochMilli(millisInt), ZoneId.systemDefault());
}

/**
 * Add time to LocalDateTime
 */
export function addTime(dateTime: LocalDateTime, amount: number, unit: ChronoUnit): LocalDateTime {
  return dateTime.plus(amount, unit);
}

/**
 * Subtract time from LocalDateTime
 */
export function subtractTime(dateTime: LocalDateTime, amount: number, unit: ChronoUnit): LocalDateTime {
  return dateTime.minus(amount, unit);
}

/**
 * Get time difference in milliseconds
 */
export function diffInMillis(start: LocalDateTime, end: LocalDateTime): number {
  return Duration.between(start, end).toMillis();
}

/**
 * Format LocalDateTime for display
 */
export function formatForDisplay(dateTime: LocalDateTime, pattern: string): string {
  return dateTime.format(DateTimeFormatter.ofPattern(pattern));
}

/**
 * Format LocalDateTime for datetime-local input
 */
export function formatForDatetimeLocal(dateTime: LocalDateTime): string {
  return dateTime.format(DateTimeFormatter.ofPattern('yyyy-MM-dd\'T\'HH:mm'));
}

/**
 * Parse datetime-local input string to LocalDateTime
 */
export function parseDatetimeLocal(value: string): LocalDateTime {
  return LocalDateTime.parse(value, DateTimeFormatter.ofPattern('yyyy-MM-dd\'T\'HH:mm'));
}

/**
 * Align time to specific unit (floor operation)
 */
export function alignTime(dateTime: LocalDateTime, unit: TimeUnit): LocalDateTime {
  switch (unit) {
    case 'millennium':
      let millennium = Math.floor(dateTime.year() / 1000) * 1000;
      if (millennium < 0) {
        millennium += 1; // Adjust BC years to align to "round" traditional years (20BC, 10BC)
      }
      return LocalDateTime.of(millennium, 1, 1, 0, 0, 0);
    case 'century':
      let century = Math.floor(dateTime.year() / 100) * 100;
      if (century < 0) {
        century += 1; // Adjust BC years to align to "round" traditional years (20BC, 10BC)
      }
      return LocalDateTime.of(century, 1, 1, 0, 0, 0);
    case 'decade':
      let decade = Math.floor(dateTime.year() / 10) * 10;
      if (decade < 0) {
        decade += 1; // Adjust BC years to align to "round" traditional years (20BC, 10BC)
      }
      return LocalDateTime.of(decade, 1, 1, 0, 0, 0);
    case 'year':
      return LocalDateTime.of(dateTime.year(), 1, 1, 0, 0, 0);
    case 'month':
      return LocalDateTime.of(dateTime.year(), dateTime.month(), 1, 0, 0, 0);
    case 'day':
      return LocalDateTime.of(dateTime.year(), dateTime.month(), dateTime.dayOfMonth(), 0, 0, 0);
    case 'hour':
      return LocalDateTime.of(dateTime.year(), dateTime.month(), dateTime.dayOfMonth(), dateTime.hour(), 0, 0);
    case 'minute':
      return LocalDateTime.of(dateTime.year(), dateTime.month(), dateTime.dayOfMonth(), dateTime.hour(), dateTime.minute(), 0);
    default:
      return dateTime;
  }
}

/**
 * Add interval to time based on unit
 */
export function addInterval(dateTime: LocalDateTime, interval: number, unit: TimeUnit): LocalDateTime {
  switch (unit) {
    case 'millennium':
      if (dateTime.year() - 1 + interval * 1000 === 0) {
        return LocalDateTime.of(0, 1, 1, 0, 0, 0);
      }
      return dateTime.plusYears(interval * 1000);
    case 'century':
      if (dateTime.year() - 1 + interval * 100 === 0) {
        return LocalDateTime.of(0, 1, 1, 0, 0, 0);
      }
      return dateTime.plusYears(interval * 100);
    case 'decade':
      if (dateTime.year() - 1 + interval * 10 === 0) {
        return LocalDateTime.of(0, 1, 1, 0, 0, 0);
      }
      return dateTime.plusYears(interval * 10);
    case 'year':
      let year = dateTime.year();
      if (year < 0 && interval !== 1 && year - 1 + interval === 0) {
        return LocalDateTime.of(0, 1, 1, 0, 0, 0);
      }
      return dateTime.plusYears(interval);
    case 'month':
      return dateTime.plusMonths(interval);
    case 'day':
      return dateTime.plusDays(interval);
    case 'hour':
      return dateTime.plusHours(interval);
    case 'minute':
      return dateTime.plusMinutes(interval);
    default:
      return dateTime;
  }
}

/**
 * Convert ISO 8601 year to traditional BC/AD notation
 * ISO year 0 = 1BC, ISO year -1 = 2BC, ISO year 1 = AD1
 */
function formatTraditionalYear(isoYear: number): string {
  if (isoYear <= 0) {
    return `${1 - isoYear}BC`;
  } else {
    return `${isoYear}`;
  }
}

/**
 * Format date for grid labels
 */
export function formatGridLabel(dateTime: LocalDateTime, unit: TimeUnit): string {
  switch (unit) {
    case 'millennium':
      const millennium = Math.floor(dateTime.year() / 1000) * 1000;
      if (millennium === 0) {
        return '1 BC'; // year zero according to ISO 8601
      }
      return millennium > 0 ? `AD ${millennium}` : `${-1 * millennium} BC`;
    case 'century':
      let year = dateTime.year();
      if (year < 0) {
        return `${-1 * (year - 1)} BC`
      }

      const century = Math.floor(year / 100) + 1;
      return `${century}${getOrdinalSuffix(century)} century`;
    case 'decade':
      const decade = dateTime.year();
      if (decade === 0) {
        return '1 BC'; // year zero according to ISO 8601
      }
      return formatTraditionalYear(decade);
    case 'year':
      return formatTraditionalYear(dateTime.year());
    case 'month':
      return dateTime.format(DateTimeFormatter.ofPattern('M'));
    case 'day':
      return dateTime.format(DateTimeFormatter.ofPattern('d'));
    case 'hour':
      return dateTime.format(DateTimeFormatter.ofPattern('HH'));
    case 'minute':
      return dateTime.format(DateTimeFormatter.ofPattern('mm'));
    default:
      return dateTime.toString();
  }
}

/**
 * Get ordinal suffix for numbers (1st, 2nd, 3rd, etc.)
 */
function getOrdinalSuffix(num: number): string {
  const j = num % 10;
  const k = num % 100;
  if (j == 1 && k != 11) {
    return 'st';
  }
  if (j == 2 && k != 12) {
    return 'nd';
  }
  if (j == 3 && k != 13) {
    return 'rd';
  }
  return 'th';
}

export function formatDuration(dur: Duration): string {
  let totalSeconds = dur.seconds();

  const years = Math.floor(totalSeconds / (365 * 24 * 3600));
  totalSeconds %= 365 * 24 * 3600;

  const days = Math.floor(totalSeconds / (24 * 3600));
  totalSeconds %= 24 * 3600;

  const hours = Math.floor(totalSeconds / 3600);
  totalSeconds %= 3600;

  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;

  const parts: Array<string> = [];
  if (years) parts.push(`${years}y`);
  if (days) parts.push(`${days}d`);
  if (hours) parts.push(`${hours}h`);
  if (minutes) parts.push(`${minutes}m`);
  if (seconds || parts.length === 0) parts.push(`${seconds}s`);

  return parts.join(' ');
}

// ============================================================================
// Flexible Date Parsing
// ============================================================================

/**
 * Month name mappings (case-insensitive)
 */
const MONTH_NAMES: Record<string, number> = {
  'january': 1, 'jan': 1,
  'february': 2, 'feb': 2,
  'march': 3, 'mar': 3,
  'april': 4, 'apr': 4,
  'may': 5,
  'june': 6, 'jun': 6,
  'july': 7, 'jul': 7,
  'august': 8, 'aug': 8,
  'september': 9, 'sep': 9, 'sept': 9,
  'october': 10, 'oct': 10,
  'november': 11, 'nov': 11,
  'december': 12, 'dec': 12,
};

const MONTH_NAMES_REVERSE: Record<number, string> = {
  1: 'January', 2: 'February', 3: 'March', 4: 'April',
  5: 'May', 6: 'June', 7: 'July', 8: 'August',
  9: 'September', 10: 'October', 11: 'November', 12: 'December',
};

/**
 * Convert traditional BC/AD year to astronomical year
 * Examples:
 *   1 BC  -> 0
 *   2 BC  -> -1
 *   640 BC -> -639
 *   1 AD  -> 1
 *   220 AD -> 220
 */
export function eraYearToAstronomical(year: number, era: 'BC' | 'AD' | 'BCE' | 'CE'): number {
  const isBC = era === 'BC' || era === 'BCE';
  if (isBC) {
    return 1 - year; // 1 BC = 0, 2 BC = -1, 640 BC = -639
  }
  return year;
}

/**
 * Convert astronomical year to traditional BC/AD notation
 * Examples:
 *   0    -> { year: 1, era: 'BC' }
 *   -1   -> { year: 2, era: 'BC' }
 *   -639 -> { year: 640, era: 'BC' }
 *   1    -> { year: 1, era: 'AD' }
 *   220  -> { year: 220, era: 'AD' }
 */
export function astronomicalToEraYear(year: number): { year: number; era: 'BC' | 'AD' } {
  if (year <= 0) {
    return { year: 1 - year, era: 'BC' };
  }
  return { year, era: 'AD' };
}

/**
 * Get days in month for a given year (handles leap years)
 */
function daysInMonth(year: number, month: number): number {
  if (month === 2) {
    // Leap year check (proleptic Gregorian)
    const isLeap = (year % 4 === 0) && ((year % 100 !== 0) || (year % 400 === 0));
    return isLeap ? 29 : 28;
  }
  const days = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  return days[month - 1] ?? 31;
}

/**
 * Validate and create LocalDateTime, throwing descriptive errors
 */
function createLocalDateTime(year: number, month: number, day: number, hour: number = 0, minute: number = 0): LocalDateTime {
  if (month < 1 || month > 12) {
    throw new Error(`Invalid month: ${month}. Month must be between 1 and 12.`);
  }
  const maxDay = daysInMonth(year, month);
  if (day < 1 || day > maxDay) {
    throw new Error(`Invalid day: ${day}. ${MONTH_NAMES_REVERSE[month]} ${year < 0 ? astronomicalToEraYear(year).year + ' BC' : year} has ${maxDay} days.`);
  }
  if (hour < 0 || hour > 23) {
    throw new Error(`Invalid hour: ${hour}. Hour must be between 0 and 23.`);
  }
  if (minute < 0 || minute > 59) {
    throw new Error(`Invalid minute: ${minute}. Minute must be between 0 and 59.`);
  }
  return LocalDateTime.of(year, month, day, hour, minute, 0);
}

// Regex patterns for different date formats
// Time suffix is optional in most patterns: (?:\s+(\d{1,2}):(\d{2}))?
const PATTERNS = {
  // ISO format: 2022-04-01 or 2022-04-01T14:30 or 2022-04-01 14:30
  // Requires 4+ digits for positive years to distinguish from d-m-y, or negative years
  ISO_DATE: /^(-\d+|\d{4,})-(\d{1,2})-(\d{1,2})(?:[T ](\d{1,2}):(\d{2}))?$/,
  // ISO year-month: 2022-04
  ISO_YEAR_MONTH: /^(-\d+|\d{4,})-(\d{1,2})$/,
  // Year only: 2022 (requires 4+ digits to avoid ambiguity)
  YEAR_ONLY: /^(\d{4,})$/,
  // Era year: 640 BC, 220 AD, 640BC, 220AD, 640 BCE, 220 CE
  ERA_YEAR: /^(\d+)\s*(BC|AD|BCE|CE)$/i,
  // Day Month Year: 1 April 2021, 01 Apr 2022, with optional time
  DAY_MONTH_YEAR: /^(\d{1,2})\s+(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(\d+)(?:\s*(BC|AD|BCE|CE))?(?:\s+(\d{1,2}):(\d{2}))?$/i,
  // Month Day, Year (Wikipedia style): April 17, 1806, with optional time
  MONTH_DAY_YEAR: /^(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(\d{1,2}),?\s+(\d+)(?:\s*(BC|AD|BCE|CE))?(?:\s+(\d{1,2}):(\d{2}))?$/i,
  // d-m-y with dashes: 01-04-2022, 1-4-2022, with optional time
  DMY_DASH: /^(\d{1,2})-(\d{1,2})-(\d{4})(?:\s+(\d{1,2}):(\d{2}))?$/,
  // d/m/y with slashes: 01/04/2022, 1/4/2022, with optional time
  DMY_SLASH: /^(\d{1,2})\/(\d{1,2})\/(\d{4})(?:\s+(\d{1,2}):(\d{2}))?$/,
};

/**
 * Parse a flexible date string into LocalDateTime
 *
 * Supported formats:
 * - ISO: 2022-04-01, 2022-04-01T14:30, 2022-04
 * - Era notation: 640 BC, 220 AD, 640 BCE, 220 CE
 * - Day Month Year: 1 April 2021, 01 Apr 2022, 1 April 2021 14:30
 * - d-m-y: 01-04-2022, 1-4-2022
 * - d/m/y: 01/04/2022, 1/4/2022
 *
 * Order assumption: d-m-y or y-m-d (never m-d-y)
 */
export function parseFlexibleDate(input: string): LocalDateTime {
  const trimmed = input.trim();

  if (!trimmed) {
    throw new Error('Date is required');
  }

  let match: RegExpMatchArray | null;

  // 1. ISO format: 2022-04-01 or 2022-04-01T14:30 (with optional time)
  match = trimmed.match(PATTERNS.ISO_DATE);
  if (match) {
    const year = match[1]!;
    const month = match[2]!;
    const day = match[3]!;
    const hour = match[4] ? parseInt(match[4]) : 0;
    const minute = match[5] ? parseInt(match[5]) : 0;
    return createLocalDateTime(parseInt(year), parseInt(month), parseInt(day), hour, minute);
  }

  // 2. ISO year-month: 2022-04
  match = trimmed.match(PATTERNS.ISO_YEAR_MONTH);
  if (match) {
    const year = match[1]!;
    const month = match[2]!;
    return createLocalDateTime(parseInt(year), parseInt(month), 1);
  }

  // 3. Year only: 2022
  match = trimmed.match(PATTERNS.YEAR_ONLY);
  if (match) {
    const year = match[1]!;
    return createLocalDateTime(parseInt(year), 1, 1);
  }

  // 4. Era year: 640 BC, 220 AD
  match = trimmed.match(PATTERNS.ERA_YEAR);
  if (match) {
    const yearStr = match[1]!;
    const era = match[2]!;
    const year = eraYearToAstronomical(parseInt(yearStr), era.toUpperCase() as 'BC' | 'AD' | 'BCE' | 'CE');
    return createLocalDateTime(year, 1, 1);
  }

  // 5. Day Month Year: 1 April 2021 or 1 April 2021 14:30 (with optional time)
  match = trimmed.match(PATTERNS.DAY_MONTH_YEAR);
  if (match) {
    const day = match[1]!;
    const monthName = match[2]!;
    const yearStr = match[3]!;
    const era = match[4]; // Optional
    const hour = match[5] ? parseInt(match[5]) : 0;
    const minute = match[6] ? parseInt(match[6]) : 0;
    const month = MONTH_NAMES[monthName.toLowerCase()];
    if (!month) {
      throw new Error(`Unknown month: ${monthName}`);
    }
    let year = parseInt(yearStr);
    if (era) {
      year = eraYearToAstronomical(year, era.toUpperCase() as 'BC' | 'AD' | 'BCE' | 'CE');
    }
    return createLocalDateTime(year, month, parseInt(day), hour, minute);
  }

  // 6. Month Day, Year (Wikipedia style): April 17, 1806 or April 17, 1806 14:30
  match = trimmed.match(PATTERNS.MONTH_DAY_YEAR);
  if (match) {
    const monthName = match[1]!;
    const day = match[2]!;
    const yearStr = match[3]!;
    const era = match[4]; // Optional
    const hour = match[5] ? parseInt(match[5]) : 0;
    const minute = match[6] ? parseInt(match[6]) : 0;
    const month = MONTH_NAMES[monthName.toLowerCase()];
    if (!month) {
      throw new Error(`Unknown month: ${monthName}`);
    }
    let year = parseInt(yearStr);
    if (era) {
      year = eraYearToAstronomical(year, era.toUpperCase() as 'BC' | 'AD' | 'BCE' | 'CE');
    }
    return createLocalDateTime(year, month, parseInt(day), hour, minute);
  }

  // 7. d-m-y with dashes: 01-04-2022 or 01-04-2022 14:30 (with optional time)
  match = trimmed.match(PATTERNS.DMY_DASH);
  if (match) {
    const day = match[1]!;
    const month = match[2]!;
    const year = match[3]!;
    const hour = match[4] ? parseInt(match[4]) : 0;
    const minute = match[5] ? parseInt(match[5]) : 0;
    return createLocalDateTime(parseInt(year), parseInt(month), parseInt(day), hour, minute);
  }

  // 8. d/m/y with slashes: 01/04/2022 or 01/04/2022 14:30 (with optional time)
  match = trimmed.match(PATTERNS.DMY_SLASH);
  if (match) {
    const day = match[1]!;
    const month = match[2]!;
    const year = match[3]!;
    const hour = match[4] ? parseInt(match[4]) : 0;
    const minute = match[5] ? parseInt(match[5]) : 0;
    return createLocalDateTime(parseInt(year), parseInt(month), parseInt(day), hour, minute);
  }

  throw new Error(
    `Unrecognized date format: "${input}". ` +
    `Try formats like: 1 April 2021, April 17, 1806, 01-04-2022, 640 BC, 2022-04-01`
  );
}

/**
 * Format LocalDateTime for display in a human-readable format
 * Handles BC/AD years appropriately
 *
 * Examples:
 *   2022-04-15 14:30 -> "15 April 2022 14:30"
 *   -639-01-01 00:00 -> "1 January 640 BC"
 */
export function formatDateForDisplay(dateTime: LocalDateTime): string {
  const day = dateTime.dayOfMonth();
  const month = MONTH_NAMES_REVERSE[dateTime.monthValue()];
  const hour = dateTime.hour();
  const minute = dateTime.minute();
  const hasTime = hour !== 0 || minute !== 0;

  const { year, era } = astronomicalToEraYear(dateTime.year());

  let result = `${day} ${month} ${year}`;
  if (era === 'BC') {
    result += ' BC';
  }

  if (hasTime) {
    result += ` ${hour.toString().padStart(2, '0')}:${minute.toString().padStart(2, '0')}`;
  }

  return result;
}

// ============================================================================
// Date Range Parsing
// ============================================================================

/**
 * Result of parsing a date or date range
 */
export interface DateRangeResult {
  start: LocalDateTime;
  end: LocalDateTime | null;  // null for single dates (instant events)
}

/**
 * Supported range separators (in priority order)
 * Note: Plain '-' without spaces is NOT a separator to avoid conflicts with d-m-y format
 */
const RANGE_SEPARATORS = [' – ', ' - ', ' to '];

/**
 * Split input string into start and end parts if it contains a range separator
 */
function splitRange(input: string): [string, string | null] {
  for (const sep of RANGE_SEPARATORS) {
    const idx = input.indexOf(sep);
    if (idx !== -1) {
      return [input.slice(0, idx).trim(), input.slice(idx + sep.length).trim()];
    }
  }
  return [input, null];
}

/**
 * Parse a date string that may contain a range.
 * Returns start date and optional end date.
 *
 * Formats:
 * - Single date: "1 April 2021" -> { start, end: null }
 * - Date range: "1 April 2021 – 15 April 2021" -> { start, end }
 *
 * Range separators supported:
 * - " – " (en-dash with spaces)
 * - " - " (hyphen with spaces)
 * - " to " (word separator)
 *
 * @throws Error if dates cannot be parsed or end is before start
 */
export function parseDateOrRange(input: string): DateRangeResult {
  const trimmed = input.trim();

  if (!trimmed) {
    throw new Error('Date is required');
  }

  const [startStr, endStr] = splitRange(trimmed);

  // Parse start date
  const start = parseFlexibleDate(startStr);

  // If no end date, return single date result
  if (!endStr) {
    return { start, end: null };
  }

  // Parse end date
  const end = parseFlexibleDate(endStr);

  // Validate: end must be after or equal to start
  if (end.isBefore(start)) {
    throw new Error('End date must be after start date');
  }

  return { start, end };
}

/**
 * Format a date range for display in the input field.
 * Uses en-dash (–) as the range separator.
 *
 * Examples:
 *   { start, end } -> "1 April 2021 – 15 April 2021"
 *   { start, end: null } -> "1 April 2021"
 */
export function formatDateRangeForDisplay(start: LocalDateTime, end: LocalDateTime | null): string {
  const startDisplay = formatDateForDisplay(start);

  if (!end) {
    return startDisplay;
  }

  const endDisplay = formatDateForDisplay(end);
  return `${startDisplay} – ${endDisplay}`;
}
