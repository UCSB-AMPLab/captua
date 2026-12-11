// Measured quantities in the interface (dioptres, white balance gains and
// temperature, focal lengths, zoom factors, free space in GB), with the
// decimal separator of each language: a comma in Spanish ("1,50"), a point
// in English ("1.50"). Counts are written with formatCount and sizes in
// bytes with formatBytes; this sits beside them and groups thousands the
// same way: Spanish from five digits (5500, 12.345), English from four
// (5,500).
//
// The caller gives the most fraction digits to show and, when the figure
// keeps a fixed number of them (dioptres to two places), the least; the
// least is 0 otherwise, so 27 reads "27" and 27.5 "27,5". No import of the
// catalogue index, which imports the catalogues.
//
// Version: 0.5.0

type NumberLocale = 'es' | 'en';

const tags: Record<NumberLocale, string> = { es: 'es-CO', en: 'en-US' };
// 'min2' is ES2023; the cast is for TypeScript libs that predate it (see format-count.ts).
const grouping: Record<NumberLocale, boolean> = { es: 'min2' as unknown as boolean, en: true };

const cache = new Map<string, Intl.NumberFormat>();

function formatter(locale: NumberLocale, max: number, min: number): Intl.NumberFormat {
	const key = `${locale}:${max}:${min}`;
	let found = cache.get(key);
	if (!found) {
		found = new Intl.NumberFormat(tags[locale], {
			minimumFractionDigits: min,
			maximumFractionDigits: max,
			useGrouping: grouping[locale]
		});
		cache.set(key, found);
	}
	return found;
}

/** `value` as a measured quantity is written in `locale`, with at most `maxDigits` and at least `minDigits` fraction digits. */
export function formatDecimal(
	value: number,
	locale: NumberLocale,
	maxDigits: number,
	minDigits = 0
): string {
	return formatter(locale, maxDigits, Math.min(minDigits, maxDigits)).format(value);
}
