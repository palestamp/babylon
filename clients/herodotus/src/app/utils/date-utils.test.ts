import { describe, it, expect } from 'vitest';
import { LocalDateTime } from '@js-joda/core';
import {
  alignTime,
  addInterval,
  parseFlexibleDate,
  formatDateForDisplay,
  eraYearToAstronomical,
  astronomicalToEraYear,
  parseDateOrRange,
  formatDateRangeForDisplay
} from './date-utils';
import { TimeUnit } from '../types';

describe('alignTime', () => {
  it('should align time to specified units using table-driven tests', () => {
    const testCases: Array<{
      name: string;
      input: LocalDateTime;
      unit: TimeUnit;
      expected: LocalDateTime;
    }> = [
        // Millennium tests
        {
          name: 'align year 2045 to millennium',
          input: LocalDateTime.of(2045, 6, 15, 14, 30, 45),
          unit: 'millennium',
          expected: LocalDateTime.of(2000, 1, 1, 0, 0, 0)
        },
        {
          name: 'align year 1234 to millennium',
          input: LocalDateTime.of(1234, 12, 31, 23, 59, 59),
          unit: 'millennium',
          expected: LocalDateTime.of(1000, 1, 1, 0, 0, 0)
        },
        {
          name: 'align BC year -500 to millennium',
          input: LocalDateTime.of(-500, 3, 10, 12, 0, 0),
          unit: 'millennium',
          expected: LocalDateTime.of(-999, 1, 1, 0, 0, 0)
        },

        // Century tests
        {
          name: 'align year 2045 to century',
          input: LocalDateTime.of(2045, 6, 15, 14, 30, 45),
          unit: 'century',
          expected: LocalDateTime.of(2000, 1, 1, 0, 0, 0)
        },
        {
          name: 'align year 1756 to century',
          input: LocalDateTime.of(1756, 7, 4, 18, 0, 0),
          unit: 'century',
          expected: LocalDateTime.of(1700, 1, 1, 0, 0, 0)
        },
        {
          name: 'align BC year -50 to century',
          input: LocalDateTime.of(-50, 1, 1, 0, 0, 0),
          unit: 'century',
          expected: LocalDateTime.of(-99, 1, 1, 0, 0, 0)
        },

        // Decade tests
        {
          name: 'align year 2025 to decade',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          unit: 'decade',
          expected: LocalDateTime.of(2020, 1, 1, 0, 0, 0)
        },
        {
          name: 'align year 1987 to decade',
          input: LocalDateTime.of(1987, 12, 25, 0, 0, 1),
          unit: 'decade',
          expected: LocalDateTime.of(1980, 1, 1, 0, 0, 0)
        },
        {
          name: 'align BC year -25 to decade (special BC adjustment)',
          input: LocalDateTime.of(-25, 6, 15, 12, 0, 0),
          unit: 'decade',
          expected: LocalDateTime.of(-29, 1, 1, 0, 0, 0) // -30 + 1 = -29 due to BC adjustment
        },
        {
          name: 'align BC year -15 to decade (special BC adjustment)',
          input: LocalDateTime.of(-15, 1, 1, 0, 0, 0),
          unit: 'decade',
          expected: LocalDateTime.of(-19, 1, 1, 0, 0, 0) // -20 + 1 = -19 due to BC adjustment
        },

        // Year tests
        {
          name: 'align date to year',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          unit: 'year',
          expected: LocalDateTime.of(2025, 1, 1, 0, 0, 0)
        },
        {
          name: 'align BC year to year',
          input: LocalDateTime.of(-44, 3, 15, 14, 0, 0),
          unit: 'year',
          expected: LocalDateTime.of(-44, 1, 1, 0, 0, 0)
        },

        // Month tests
        {
          name: 'align date to month',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          unit: 'month',
          expected: LocalDateTime.of(2025, 8, 1, 0, 0, 0)
        },
        {
          name: 'align February date to month',
          input: LocalDateTime.of(2024, 2, 29, 23, 59, 59), // Leap year
          unit: 'month',
          expected: LocalDateTime.of(2024, 2, 1, 0, 0, 0)
        },

        // Day tests
        {
          name: 'align datetime to day',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          unit: 'day',
          expected: LocalDateTime.of(2025, 8, 17, 0, 0, 0)
        },
        {
          name: 'align end of day to day',
          input: LocalDateTime.of(2024, 12, 31, 23, 59, 59),
          unit: 'day',
          expected: LocalDateTime.of(2024, 12, 31, 0, 0, 0)
        },

        // Hour tests
        {
          name: 'align datetime to hour',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          unit: 'hour',
          expected: LocalDateTime.of(2025, 8, 17, 10, 0, 0)
        },
        {
          name: 'align midnight to hour',
          input: LocalDateTime.of(2025, 1, 1, 0, 45, 30),
          unit: 'hour',
          expected: LocalDateTime.of(2025, 1, 1, 0, 0, 0)
        },

        // Minute tests
        {
          name: 'align datetime to minute',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          unit: 'minute',
          expected: LocalDateTime.of(2025, 8, 17, 10, 15, 0)
        },
        {
          name: 'align end of minute to minute',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 59),
          unit: 'minute',
          expected: LocalDateTime.of(2025, 8, 17, 10, 15, 0)
        }
      ];

    testCases.forEach(({ name, input, unit, expected }) => {
      const result = alignTime(input, unit);
      expect(result.equals(expected),
        `${name}: expected ${expected.toString()}, got ${result.toString()}`
      ).toBe(true);
    });
  });

  it('should return original datetime for unknown unit (default case)', () => {
    const input = LocalDateTime.of(2025, 8, 17, 10, 15, 30);
    const result = alignTime(input, 'unknown' as any);
    expect(result.equals(input)).toBe(true);
  });
});

describe('addInterval', () => {
  it('should add intervals to datetime using table-driven tests', () => {
    const testCases: Array<{
      name: string;
      input: LocalDateTime;
      interval: number;
      unit: TimeUnit;
      expected: LocalDateTime;
    }> = [
        // Millennium tests
        {
          name: 'add 1 millennium to year 1000',
          input: LocalDateTime.of(1000, 1, 1, 0, 0, 0),
          interval: 1,
          unit: 'millennium',
          expected: LocalDateTime.of(2000, 1, 1, 0, 0, 0)
        },
        {
          name: 'add 2 millennia to year 500',
          input: LocalDateTime.of(500, 6, 15, 12, 30, 45),
          interval: 2,
          unit: 'millennium',
          expected: LocalDateTime.of(2500, 6, 15, 12, 30, 45)
        },
        {
          name: 'add negative millennium (subtract)',
          input: LocalDateTime.of(2000, 1, 1, 0, 0, 0),
          interval: -1,
          unit: 'millennium',
          expected: LocalDateTime.of(1000, 1, 1, 0, 0, 0)
        },
        {
          name: 'special case: add millennium to -999 (crosses to year 0)',
          input: LocalDateTime.of(-999, 1, 1, 0, 0, 0),
          interval: 1,
          unit: 'millennium',
          expected: LocalDateTime.of(0, 1, 1, 0, 0, 0)
        },
        {
          name: 'special case: add millennium to -2999 (crosses to year 0)',
          input: LocalDateTime.of(-2999, 1, 1, 0, 0, 0),
          interval: 3,
          unit: 'millennium',
          expected: LocalDateTime.of(0, 1, 1, 0, 0, 0)
        },
        {
          name: 'add millennium to BC year other than -999',
          input: LocalDateTime.of(-500, 3, 10, 14, 20, 30),
          interval: 1,
          unit: 'millennium',
          expected: LocalDateTime.of(500, 3, 10, 14, 20, 30)
        },

        // Century tests
        {
          name: 'add 1 century to year 1900',
          input: LocalDateTime.of(1900, 1, 1, 0, 0, 0),
          interval: 1,
          unit: 'century',
          expected: LocalDateTime.of(2000, 1, 1, 0, 0, 0)
        },
        {
          name: 'add 3 centuries to year 1456',
          input: LocalDateTime.of(1456, 7, 4, 18, 0, 0),
          interval: 3,
          unit: 'century',
          expected: LocalDateTime.of(1756, 7, 4, 18, 0, 0)
        },
        {
          name: 'add negative century (subtract)',
          input: LocalDateTime.of(2000, 12, 31, 23, 59, 59),
          interval: -5,
          unit: 'century',
          expected: LocalDateTime.of(1500, 12, 31, 23, 59, 59)
        },
        {
          name: 'special case: add century to -99 (crosses to year 0)',
          input: LocalDateTime.of(-99, 1, 1, 0, 0, 0),
          interval: 1,
          unit: 'century',
          expected: LocalDateTime.of(0, 1, 1, 0, 0, 0)
        },
        {
          name: 'add century to BC year other than -99',
          input: LocalDateTime.of(-50, 6, 15, 12, 0, 0),
          interval: 1,
          unit: 'century',
          expected: LocalDateTime.of(50, 6, 15, 12, 0, 0)
        },

        // Decade tests
        {
          name: 'add 1 decade to year 2020',
          input: LocalDateTime.of(2020, 1, 1, 0, 0, 0),
          interval: 1,
          unit: 'decade',
          expected: LocalDateTime.of(2030, 1, 1, 0, 0, 0)
        },
        {
          name: 'add 4 decades to year 1980',
          input: LocalDateTime.of(1980, 8, 17, 10, 15, 30),
          interval: 4,
          unit: 'decade',
          expected: LocalDateTime.of(2020, 8, 17, 10, 15, 30)
        },
        {
          name: 'add negative decade (subtract)',
          input: LocalDateTime.of(2025, 5, 10, 14, 30, 0),
          interval: -2,
          unit: 'decade',
          expected: LocalDateTime.of(2005, 5, 10, 14, 30, 0)
        },
        {
          name: 'special case: add decade to -9 (crosses to year 0)',
          input: LocalDateTime.of(-9, 1, 1, 0, 0, 0),
          interval: 1,
          unit: 'decade',
          expected: LocalDateTime.of(0, 1, 1, 0, 0, 0)
        },
        {
          name: 'add decade to BC year other than -9',
          input: LocalDateTime.of(-25, 3, 15, 9, 45, 15),
          interval: 1,
          unit: 'decade',
          expected: LocalDateTime.of(-15, 3, 15, 9, 45, 15)
        },

        // Year tests
        {
          name: 'add 1 year',
          input: LocalDateTime.of(2024, 2, 29, 12, 0, 0), // Leap year
          interval: 1,
          unit: 'year',
          expected: LocalDateTime.of(2025, 2, 28, 12, 0, 0) // Non-leap year, Feb 28
        },
        {
          name: 'add 5 years',
          input: LocalDateTime.of(2000, 12, 31, 23, 59, 59),
          interval: 5,
          unit: 'year',
          expected: LocalDateTime.of(2005, 12, 31, 23, 59, 59)
        },
        {
          name: 'add negative years (subtract)',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          interval: -10,
          unit: 'year',
          expected: LocalDateTime.of(2015, 8, 17, 10, 15, 30)
        },
        {
          name: 'add year crossing BC/AD boundary, special alignment case',
          input: LocalDateTime.of(-1, 6, 15, 18, 30, 45),
          interval: 2,
          unit: 'year',
          expected: LocalDateTime.of(0, 1, 1, 0, 0, 0)
        },
        {
          name: 'ensure no infinite loop for year 0',
          input: LocalDateTime.of(0, 6, 15, 18, 30, 45),
          interval: 1,
          unit: 'year',
          expected: LocalDateTime.of(1, 6, 15, 18, 30, 45)
        },

        // Month tests
        {
          name: 'add 1 month',
          input: LocalDateTime.of(2025, 1, 31, 14, 30, 0),
          interval: 1,
          unit: 'month',
          expected: LocalDateTime.of(2025, 2, 28, 14, 30, 0) // Jan 31 + 1 month = Feb 28 (not leap year)
        },
        {
          name: 'add 6 months',
          input: LocalDateTime.of(2024, 6, 15, 9, 45, 30),
          interval: 6,
          unit: 'month',
          expected: LocalDateTime.of(2024, 12, 15, 9, 45, 30)
        },
        {
          name: 'add 13 months (crosses year boundary)',
          input: LocalDateTime.of(2024, 11, 10, 16, 20, 0),
          interval: 13,
          unit: 'month',
          expected: LocalDateTime.of(2025, 12, 10, 16, 20, 0)
        },
        {
          name: 'add negative months (subtract)',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          interval: -3,
          unit: 'month',
          expected: LocalDateTime.of(2025, 5, 17, 10, 15, 30)
        },

        // Day tests
        {
          name: 'add 1 day',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          interval: 1,
          unit: 'day',
          expected: LocalDateTime.of(2025, 8, 18, 10, 15, 30)
        },
        {
          name: 'add 15 days',
          input: LocalDateTime.of(2025, 1, 15, 0, 0, 0),
          interval: 15,
          unit: 'day',
          expected: LocalDateTime.of(2025, 1, 30, 0, 0, 0)
        },
        {
          name: 'add days crossing month boundary',
          input: LocalDateTime.of(2025, 1, 30, 12, 30, 45),
          interval: 5,
          unit: 'day',
          expected: LocalDateTime.of(2025, 2, 4, 12, 30, 45)
        },
        {
          name: 'add negative days (subtract)',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          interval: -10,
          unit: 'day',
          expected: LocalDateTime.of(2025, 8, 7, 10, 15, 30)
        },

        // Hour tests
        {
          name: 'add 1 hour',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          interval: 1,
          unit: 'hour',
          expected: LocalDateTime.of(2025, 8, 17, 11, 15, 30)
        },
        {
          name: 'add 12 hours',
          input: LocalDateTime.of(2025, 8, 17, 6, 30, 0),
          interval: 12,
          unit: 'hour',
          expected: LocalDateTime.of(2025, 8, 17, 18, 30, 0)
        },
        {
          name: 'add hours crossing day boundary',
          input: LocalDateTime.of(2025, 8, 17, 20, 45, 15),
          interval: 8,
          unit: 'hour',
          expected: LocalDateTime.of(2025, 8, 18, 4, 45, 15)
        },
        {
          name: 'add negative hours (subtract)',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          interval: -5,
          unit: 'hour',
          expected: LocalDateTime.of(2025, 8, 17, 5, 15, 30)
        },

        // Minute tests
        {
          name: 'add 1 minute',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          interval: 1,
          unit: 'minute',
          expected: LocalDateTime.of(2025, 8, 17, 10, 16, 30)
        },
        {
          name: 'add 30 minutes',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 0),
          interval: 30,
          unit: 'minute',
          expected: LocalDateTime.of(2025, 8, 17, 10, 45, 0)
        },
        {
          name: 'add minutes crossing hour boundary',
          input: LocalDateTime.of(2025, 8, 17, 10, 45, 30),
          interval: 30,
          unit: 'minute',
          expected: LocalDateTime.of(2025, 8, 17, 11, 15, 30)
        },
        {
          name: 'add large number of minutes crossing day boundary',
          input: LocalDateTime.of(2025, 8, 17, 23, 30, 0),
          interval: 120, // 2 hours
          unit: 'minute',
          expected: LocalDateTime.of(2025, 8, 18, 1, 30, 0)
        },
        {
          name: 'add negative minutes (subtract)',
          input: LocalDateTime.of(2025, 8, 17, 10, 15, 30),
          interval: -45,
          unit: 'minute',
          expected: LocalDateTime.of(2025, 8, 17, 9, 30, 30)
        }
      ];

    testCases.forEach(({ name, input, interval, unit, expected }) => {
      const result = addInterval(input, interval, unit);
      expect(result.equals(expected),
        `${name}: expected ${expected.toString()}, got ${result.toString()}`
      ).toBe(true);
    });
  });

  it('should return original datetime for unknown unit (default case)', () => {
    const input = LocalDateTime.of(2025, 8, 17, 10, 15, 30);
    const result = addInterval(input, 5, 'unknown' as any);
    expect(result.equals(input)).toBe(true);
  });

  it('should handle zero interval', () => {
    const input = LocalDateTime.of(2025, 8, 17, 10, 15, 30);
    const units: TimeUnit[] = ['millennium', 'century', 'decade', 'year', 'month', 'day', 'hour', 'minute'];

    units.forEach(unit => {
      const result = addInterval(input, 0, unit);
      expect(result.equals(input), `Zero interval for ${unit} should return original datetime`).toBe(true);
    });
  });
});

describe('eraYearToAstronomical', () => {
  it('should convert BC years to astronomical years', () => {
    expect(eraYearToAstronomical(1, 'BC')).toBe(0);
    expect(eraYearToAstronomical(2, 'BC')).toBe(-1);
    expect(eraYearToAstronomical(640, 'BC')).toBe(-639);
    expect(eraYearToAstronomical(100, 'BC')).toBe(-99);
    expect(eraYearToAstronomical(1000, 'BC')).toBe(-999);
  });

  it('should convert AD years to astronomical years', () => {
    expect(eraYearToAstronomical(1, 'AD')).toBe(1);
    expect(eraYearToAstronomical(220, 'AD')).toBe(220);
    expect(eraYearToAstronomical(2025, 'AD')).toBe(2025);
  });

  it('should handle BCE and CE as alternatives', () => {
    expect(eraYearToAstronomical(640, 'BCE')).toBe(-639);
    expect(eraYearToAstronomical(220, 'CE')).toBe(220);
  });
});

describe('astronomicalToEraYear', () => {
  it('should convert astronomical year 0 to 1 BC', () => {
    expect(astronomicalToEraYear(0)).toEqual({ year: 1, era: 'BC' });
  });

  it('should convert negative astronomical years to BC', () => {
    expect(astronomicalToEraYear(-1)).toEqual({ year: 2, era: 'BC' });
    expect(astronomicalToEraYear(-639)).toEqual({ year: 640, era: 'BC' });
    expect(astronomicalToEraYear(-99)).toEqual({ year: 100, era: 'BC' });
  });

  it('should convert positive astronomical years to AD', () => {
    expect(astronomicalToEraYear(1)).toEqual({ year: 1, era: 'AD' });
    expect(astronomicalToEraYear(220)).toEqual({ year: 220, era: 'AD' });
    expect(astronomicalToEraYear(2025)).toEqual({ year: 2025, era: 'AD' });
  });
});

describe('parseFlexibleDate', () => {
  describe('ISO formats', () => {
    it('parses ISO datetime with T separator', () => {
      const result = parseFlexibleDate('2022-04-01T14:30');
      expect(result.year()).toBe(2022);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
      expect(result.hour()).toBe(14);
      expect(result.minute()).toBe(30);
    });

    it('parses ISO datetime with space separator', () => {
      const result = parseFlexibleDate('2022-04-01 14:30');
      expect(result.year()).toBe(2022);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
      expect(result.hour()).toBe(14);
      expect(result.minute()).toBe(30);
    });

    it('parses ISO date only', () => {
      const result = parseFlexibleDate('2022-04-01');
      expect(result.year()).toBe(2022);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
      expect(result.hour()).toBe(0);
      expect(result.minute()).toBe(0);
    });

    it('parses ISO year-month', () => {
      const result = parseFlexibleDate('2022-04');
      expect(result.year()).toBe(2022);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
    });

    it('parses year only', () => {
      const result = parseFlexibleDate('2022');
      expect(result.year()).toBe(2022);
      expect(result.monthValue()).toBe(1);
      expect(result.dayOfMonth()).toBe(1);
    });

    it('parses negative ISO date', () => {
      // For years before 1 AD, use BC notation (e.g., "501 BC") for clarity
      // But ISO format with negative years should work for full dates
      const result = parseFlexibleDate('-500-06-15');
      expect(result.year()).toBe(-500);
      expect(result.monthValue()).toBe(6);
      expect(result.dayOfMonth()).toBe(15);
    });
  });

  describe('BC/AD era notation', () => {
    it('parses 640 BC as year -639', () => {
      const result = parseFlexibleDate('640 BC');
      expect(result.year()).toBe(-639);
      expect(result.monthValue()).toBe(1);
      expect(result.dayOfMonth()).toBe(1);
    });

    it('parses 1 BC as year 0', () => {
      const result = parseFlexibleDate('1 BC');
      expect(result.year()).toBe(0);
    });

    it('parses 220 AD as year 220', () => {
      const result = parseFlexibleDate('220 AD');
      expect(result.year()).toBe(220);
    });

    it('handles case insensitivity', () => {
      expect(parseFlexibleDate('640 bc').year()).toBe(-639);
      expect(parseFlexibleDate('220 ad').year()).toBe(220);
      expect(parseFlexibleDate('640BC').year()).toBe(-639);
      expect(parseFlexibleDate('220AD').year()).toBe(220);
    });

    it('handles BCE and CE alternatives', () => {
      expect(parseFlexibleDate('640 BCE').year()).toBe(-639);
      expect(parseFlexibleDate('220 CE').year()).toBe(220);
    });
  });

  describe('Day Month Year format', () => {
    it('parses full month name: 1 April 2021', () => {
      const result = parseFlexibleDate('1 April 2021');
      expect(result.year()).toBe(2021);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
    });

    it('parses abbreviated month: 1 Apr 2022', () => {
      const result = parseFlexibleDate('1 Apr 2022');
      expect(result.year()).toBe(2022);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
    });

    it('parses with leading zeros: 01 April 2021', () => {
      const result = parseFlexibleDate('01 April 2021');
      expect(result.year()).toBe(2021);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
    });

    it('parses all month names', () => {
      const months = [
        ['January', 1], ['Jan', 1],
        ['February', 2], ['Feb', 2],
        ['March', 3], ['Mar', 3],
        ['April', 4], ['Apr', 4],
        ['May', 5],
        ['June', 6], ['Jun', 6],
        ['July', 7], ['Jul', 7],
        ['August', 8], ['Aug', 8],
        ['September', 9], ['Sep', 9], ['Sept', 9],
        ['October', 10], ['Oct', 10],
        ['November', 11], ['Nov', 11],
        ['December', 12], ['Dec', 12],
      ] as const;

      for (const [name, expected] of months) {
        const result = parseFlexibleDate(`15 ${name} 2022`);
        expect(result.monthValue(), `${name} should be month ${expected}`).toBe(expected);
      }
    });

    it('parses Day Month Year with BC era', () => {
      const result = parseFlexibleDate('15 March 44 BC');
      expect(result.year()).toBe(-43);
      expect(result.monthValue()).toBe(3);
      expect(result.dayOfMonth()).toBe(15);
    });

    it('parses Day Month Year with time', () => {
      const result = parseFlexibleDate('1 April 2021 14:30');
      expect(result.year()).toBe(2021);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
      expect(result.hour()).toBe(14);
      expect(result.minute()).toBe(30);
    });
  });

  describe('Month Day, Year format (Wikipedia style)', () => {
    it('parses April 17, 1806', () => {
      const result = parseFlexibleDate('April 17, 1806');
      expect(result.year()).toBe(1806);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(17);
    });

    it('parses June 11, 1870', () => {
      const result = parseFlexibleDate('June 11, 1870');
      expect(result.year()).toBe(1870);
      expect(result.monthValue()).toBe(6);
      expect(result.dayOfMonth()).toBe(11);
    });

    it('parses without comma: April 17 1806', () => {
      const result = parseFlexibleDate('April 17 1806');
      expect(result.year()).toBe(1806);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(17);
    });

    it('parses abbreviated month: Apr 17, 1806', () => {
      const result = parseFlexibleDate('Apr 17, 1806');
      expect(result.year()).toBe(1806);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(17);
    });

    it('parses with BC era: March 15, 44 BC', () => {
      const result = parseFlexibleDate('March 15, 44 BC');
      expect(result.year()).toBe(-43);
      expect(result.monthValue()).toBe(3);
      expect(result.dayOfMonth()).toBe(15);
    });

    it('parses with time: April 17, 1806 14:30', () => {
      const result = parseFlexibleDate('April 17, 1806 14:30');
      expect(result.year()).toBe(1806);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(17);
      expect(result.hour()).toBe(14);
      expect(result.minute()).toBe(30);
    });
  });

  describe('d-m-y format with dashes', () => {
    it('parses 01-04-2022', () => {
      const result = parseFlexibleDate('01-04-2022');
      expect(result.year()).toBe(2022);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
    });

    it('parses 1-4-2022 without leading zeros', () => {
      const result = parseFlexibleDate('1-4-2022');
      expect(result.year()).toBe(2022);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
    });

    it('parses d-m-y with time', () => {
      const result = parseFlexibleDate('01-04-2022 14:30');
      expect(result.year()).toBe(2022);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
      expect(result.hour()).toBe(14);
      expect(result.minute()).toBe(30);
    });
  });

  describe('d/m/y format with slashes', () => {
    it('parses 01/04/2022', () => {
      const result = parseFlexibleDate('01/04/2022');
      expect(result.year()).toBe(2022);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
    });

    it('parses 1/4/2022 without leading zeros', () => {
      const result = parseFlexibleDate('1/4/2022');
      expect(result.year()).toBe(2022);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
    });

    it('parses d/m/y with time', () => {
      const result = parseFlexibleDate('01/04/2022 14:30');
      expect(result.year()).toBe(2022);
      expect(result.monthValue()).toBe(4);
      expect(result.dayOfMonth()).toBe(1);
      expect(result.hour()).toBe(14);
      expect(result.minute()).toBe(30);
    });
  });

  describe('error handling', () => {
    it('throws on empty input', () => {
      expect(() => parseFlexibleDate('')).toThrow('Date is required');
      expect(() => parseFlexibleDate('   ')).toThrow('Date is required');
    });

    it('throws on invalid month', () => {
      expect(() => parseFlexibleDate('01-13-2022')).toThrow('Invalid month');
      expect(() => parseFlexibleDate('01-00-2022')).toThrow('Invalid month');
    });

    it('throws on invalid day for month', () => {
      expect(() => parseFlexibleDate('31-02-2022')).toThrow('Invalid day');
      expect(() => parseFlexibleDate('30 February 2022')).toThrow('Invalid day');
    });

    it('throws on unrecognized format', () => {
      expect(() => parseFlexibleDate('not a date')).toThrow('Unrecognized date format');
      expect(() => parseFlexibleDate('April 1st 2022')).toThrow('Unrecognized date format');
    });

    it('handles leap years correctly', () => {
      // 2024 is a leap year
      expect(parseFlexibleDate('29 February 2024').dayOfMonth()).toBe(29);
      // 2023 is not a leap year
      expect(() => parseFlexibleDate('29 February 2023')).toThrow('Invalid day');
    });

    it('handles century leap year rules', () => {
      // 2000 is a leap year (divisible by 400)
      expect(parseFlexibleDate('29-02-2000').dayOfMonth()).toBe(29);
      // 1900 is not a leap year (divisible by 100 but not 400)
      expect(() => parseFlexibleDate('29-02-1900')).toThrow('Invalid day');
    });
  });

  describe('whitespace handling', () => {
    it('trims leading and trailing whitespace', () => {
      const result = parseFlexibleDate('  2022-04-01  ');
      expect(result.year()).toBe(2022);
    });
  });
});

describe('formatDateForDisplay', () => {
  it('formats modern dates without era suffix', () => {
    const dt = LocalDateTime.of(2022, 4, 15, 0, 0, 0);
    expect(formatDateForDisplay(dt)).toBe('15 April 2022');
  });

  it('includes time when not midnight', () => {
    const dt = LocalDateTime.of(2022, 4, 15, 14, 30, 0);
    expect(formatDateForDisplay(dt)).toBe('15 April 2022 14:30');
  });

  it('formats year 0 as 1 BC', () => {
    const dt = LocalDateTime.of(0, 3, 15, 0, 0, 0);
    expect(formatDateForDisplay(dt)).toBe('15 March 1 BC');
  });

  it('formats negative years as BC', () => {
    const dt = LocalDateTime.of(-639, 1, 1, 0, 0, 0);
    expect(formatDateForDisplay(dt)).toBe('1 January 640 BC');
  });

  it('formats BC dates with time', () => {
    const dt = LocalDateTime.of(-43, 3, 15, 12, 0, 0);
    expect(formatDateForDisplay(dt)).toBe('15 March 44 BC 12:00');
  });

  it('pads hours and minutes', () => {
    const dt = LocalDateTime.of(2022, 1, 5, 9, 5, 0);
    expect(formatDateForDisplay(dt)).toBe('5 January 2022 09:05');
  });
});

describe('parseDateOrRange', () => {
  describe('single dates', () => {
    it('parses single date and returns null end', () => {
      const result = parseDateOrRange('1 April 2021');
      expect(result.start.year()).toBe(2021);
      expect(result.start.monthValue()).toBe(4);
      expect(result.start.dayOfMonth()).toBe(1);
      expect(result.end).toBeNull();
    });

    it('parses BC single date', () => {
      const result = parseDateOrRange('640 BC');
      expect(result.start.year()).toBe(-639);
      expect(result.end).toBeNull();
    });
  });

  describe('date ranges with en-dash', () => {
    it('parses range with en-dash separator', () => {
      const result = parseDateOrRange('1 April 2021 – 15 April 2021');
      expect(result.start.year()).toBe(2021);
      expect(result.start.monthValue()).toBe(4);
      expect(result.start.dayOfMonth()).toBe(1);
      expect(result.end?.year()).toBe(2021);
      expect(result.end?.monthValue()).toBe(4);
      expect(result.end?.dayOfMonth()).toBe(15);
    });

    it('parses historical range with en-dash', () => {
      const result = parseDateOrRange('17 April 1806 – 11 June 1870');
      expect(result.start.year()).toBe(1806);
      expect(result.start.monthValue()).toBe(4);
      expect(result.end?.year()).toBe(1870);
      expect(result.end?.monthValue()).toBe(6);
    });
  });

  describe('date ranges with hyphen', () => {
    it('parses range with hyphen separator (with spaces)', () => {
      const result = parseDateOrRange('1 April 2021 - 15 April 2021');
      expect(result.start.dayOfMonth()).toBe(1);
      expect(result.end?.dayOfMonth()).toBe(15);
    });
  });

  describe('date ranges with "to"', () => {
    it('parses range with "to" separator', () => {
      const result = parseDateOrRange('1 April 2021 to 15 April 2021');
      expect(result.start.dayOfMonth()).toBe(1);
      expect(result.end?.dayOfMonth()).toBe(15);
    });

    it('parses BC date range with "to"', () => {
      const result = parseDateOrRange('640 BC to 330 BC');
      expect(result.start.year()).toBe(-639);
      expect(result.end?.year()).toBe(-329);
    });
  });

  describe('validation', () => {
    it('throws when end date is before start date', () => {
      expect(() => parseDateOrRange('15 April 2021 – 1 April 2021'))
        .toThrow('End date must be after start date');
    });

    it('allows same start and end date', () => {
      const result = parseDateOrRange('15 April 2021 – 15 April 2021');
      expect(result.start.dayOfMonth()).toBe(15);
      expect(result.end?.dayOfMonth()).toBe(15);
    });

    it('throws on empty input', () => {
      expect(() => parseDateOrRange('')).toThrow('Date is required');
    });

    it('throws on invalid start date', () => {
      expect(() => parseDateOrRange('invalid – 15 April 2021'))
        .toThrow('Unrecognized date format');
    });

    it('throws on invalid end date', () => {
      expect(() => parseDateOrRange('1 April 2021 – invalid'))
        .toThrow('Unrecognized date format');
    });
  });

  describe('does not split on plain hyphen without spaces', () => {
    it('parses d-m-y format without treating hyphen as range separator', () => {
      const result = parseDateOrRange('01-04-2022');
      expect(result.start.year()).toBe(2022);
      expect(result.start.monthValue()).toBe(4);
      expect(result.start.dayOfMonth()).toBe(1);
      expect(result.end).toBeNull();
    });
  });

  describe('mixed formats in range', () => {
    it('parses range with different date formats', () => {
      const result = parseDateOrRange('01-04-2021 – 15 April 2021');
      expect(result.start.year()).toBe(2021);
      expect(result.start.monthValue()).toBe(4);
      expect(result.start.dayOfMonth()).toBe(1);
      expect(result.end?.dayOfMonth()).toBe(15);
    });

    it('parses ISO format range', () => {
      const result = parseDateOrRange('2021-04-01 – 2021-04-15');
      expect(result.start.dayOfMonth()).toBe(1);
      expect(result.end?.dayOfMonth()).toBe(15);
    });
  });
});

describe('formatDateRangeForDisplay', () => {
  it('formats single date (null end)', () => {
    const start = LocalDateTime.of(2021, 4, 1, 0, 0, 0);
    expect(formatDateRangeForDisplay(start, null)).toBe('1 April 2021');
  });

  it('formats date range with en-dash', () => {
    const start = LocalDateTime.of(2021, 4, 1, 0, 0, 0);
    const end = LocalDateTime.of(2021, 4, 15, 0, 0, 0);
    expect(formatDateRangeForDisplay(start, end)).toBe('1 April 2021 – 15 April 2021');
  });

  it('formats BC date range', () => {
    const start = LocalDateTime.of(-639, 1, 1, 0, 0, 0);
    const end = LocalDateTime.of(-329, 1, 1, 0, 0, 0);
    expect(formatDateRangeForDisplay(start, end)).toBe('1 January 640 BC – 1 January 330 BC');
  });

  it('formats range with times', () => {
    const start = LocalDateTime.of(2021, 4, 1, 10, 30, 0);
    const end = LocalDateTime.of(2021, 4, 1, 14, 0, 0);
    expect(formatDateRangeForDisplay(start, end)).toBe('1 April 2021 10:30 – 1 April 2021 14:00');
  });
});
