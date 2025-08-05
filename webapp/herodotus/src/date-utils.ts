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
import { TimeUnit } from './types';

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
export function toEpochMilli(dateTime: LocalDateTime): number {
  return dateTime.atZone(ZoneId.systemDefault()).toInstant().toEpochMilli();
}

/**
 * Create LocalDateTime from epoch milliseconds
 */
export function fromEpochMilli(epochMilli: number): LocalDateTime {
  // Ensure we have an integer value for milliseconds
  const millisInt = Math.round(epochMilli);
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
    case 'millenium':
      const millenium = Math.floor(dateTime.year() / 1000) * 1000;
      return LocalDateTime.of(millenium, 1, 1, 0, 0, 0);
    case 'century':
      const century = Math.floor(dateTime.year() / 100) * 100;
      return LocalDateTime.of(century, 1, 1, 0, 0, 0);
    case 'decade':
      const decade = Math.floor(dateTime.year() / 10) * 10;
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
    case 'millenium':
      return dateTime.plusYears(interval * 1000);
    case 'century':
      return dateTime.plusYears(interval * 100);
    case 'decade':
      return dateTime.plusYears(interval * 10);
    case 'year':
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
 * Format date for grid labels
 */
export function formatGridLabel(dateTime: LocalDateTime, unit: TimeUnit): string {
  switch (unit) {
    case 'millenium':
      const millenium = Math.floor(dateTime.year() / 1000) * 1000;
      if (millenium === 0) {
        return '1 BC'; // year zero according to ISO 8601
      }
      return millenium > 0 ? `AD ${millenium}` : `${-1 * millenium} BC`;
    case 'century':
      const century = Math.floor(dateTime.year() / 100) + 1;
      return `${century}${getOrdinalSuffix(century)} century`;
    case 'decade':
      return `${dateTime.year()}s`;
    case 'year':
      return dateTime.year().toString();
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