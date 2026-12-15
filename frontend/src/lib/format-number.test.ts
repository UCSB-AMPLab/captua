// The measured quantities of the interface, written with formatDecimal: a
// decimal comma in Spanish and a point in English, the fraction digits the
// caller asks for, and the thousands separator of format-count.ts.
//
// Version: 0.5.0

import { describe, expect, it } from 'vitest';
import { formatDecimal } from './format-number';

describe('formatDecimal', () => {
	it('writes a decimal comma in Spanish and a point in English', () => {
		expect(formatDecimal(2.4, 'es', 1)).toBe('2,4');
		expect(formatDecimal(2.4, 'en', 1)).toBe('2.4');
	});

	it('keeps a fixed number of fraction digits when the minimum equals the maximum', () => {
		expect(formatDecimal(1.5, 'es', 2, 2)).toBe('1,50');
		expect(formatDecimal(1.5, 'en', 2, 2)).toBe('1.50');
		expect(formatDecimal(1, 'es', 1, 1)).toBe('1,0');
		expect(formatDecimal(1.856, 'es', 2, 2)).toBe('1,86');
	});

	it('drops trailing zeros down to the minimum, which is 0 by default', () => {
		expect(formatDecimal(27, 'es', 2)).toBe('27');
		expect(formatDecimal(27.5, 'es', 2)).toBe('27,5');
		expect(formatDecimal(5.25, 'en', 2)).toBe('5.25');
	});

	it('groups thousands as formatCount does: from five digits in Spanish, four in English', () => {
		expect(formatDecimal(5500, 'es', 0)).toBe('5500');
		expect(formatDecimal(12345.6, 'es', 1)).toBe('12.345,6');
		expect(formatDecimal(5500, 'en', 0)).toBe('5,500');
	});
});
