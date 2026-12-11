// The catalogue messages that show a measured quantity (dioptres, white
// balance gains and temperature, focal lengths, free space) write it with
// formatDecimal, so Spanish has a decimal comma and English a point. The
// source check keeps hand-made formatting out of both catalogues: toFixed
// and toLocaleString write the English point or the browser's own grouping,
// and a replaced point is a second way of doing what formatDecimal does.
//
// Version: 0.5.0

import { describe, expect, it } from 'vitest';
import { catalogueFiles } from '../test-support/catalogue-files';
import { es } from './es';
import { en } from './en';

const HAND_FORMATTING = [
	/\.toFixed\(/,
	/\.toPrecision\(/,
	/\.toLocaleString\(/,
	/\.replace\(\s*['"]\.['"]\s*,\s*['"],['"]\s*\)/
];

describe('numbers in the catalogues', () => {
	for (const locale of ['es', 'en'] as const) {
		it(`the ${locale} catalogue formats no number by hand`, () => {
			const files = catalogueFiles(locale);
			expect(files.length).toBeGreaterThan(1);
			const offending = files
				.flatMap(({ file, source }) =>
					source.split('\n').map((line, i) => ({ file, line: i + 1, text: line.trim() }))
				)
				.filter(({ text }) => HAND_FORMATTING.some((pattern) => pattern.test(text)));
			expect(offending).toEqual([]);
		});
	}

	it('dioptres', () => {
		expect(es.cam_focus_result(1.5)).toBe('Foco: 1,50 dioptrías');
		expect(en.cam_focus_result(1.5)).toBe('Focus: 1.50 diopters');
	});

	it('white balance', () => {
		expect(es.cam_wb_calibrated(5500)).toBe('Balance de blancos calibrado (~5500 K)');
		expect(en.cam_wb_calibrated(5500)).toBe('WB calibrated (~5,500 K)');
		expect(es.cam_wb_calibrated(null)).toBe('Balance de blancos calibrado');
		expect(en.cam_wb_calibrated(null)).toBe('WB calibrated');
		expect(es.cam_wb_sampled(1.854, 2.1)).toBe(
			'Balance de blancos ajustado con la muestra (R=1,85; B=2,10)'
		);
		expect(en.cam_wb_sampled(1.854, 2.1)).toBe('WB sampled (R=1.85, B=2.10)');
	});

	it('focal lengths', () => {
		expect(es.focus_focal(27.5)).toBe('27,5 mm');
		expect(en.focus_focal(27.5)).toBe('27.5 mm');
		expect(es.camcheck_focal_value(5.25)).toBe('5,25');
		expect(en.camcheck_focal_value(5.25)).toBe('5.25');
		expect(es.focus_focal_mismatch(27, 35.5)).toContain('(izquierda 35,5 mm, derecha 27 mm)');
		expect(en.focus_focal_mismatch(27, 35.5)).toContain('(left 35.5 mm, right 27 mm)');
	});

	it('free space in the testing space', () => {
		expect(es.testing_reserve_free(41.5)).toBe('Libre ahora: 41,5 GB');
		expect(en.testing_reserve_free(41.5)).toBe('Free now: 41.5 GB');
		expect(es.testing_reserve_free(1234.56)).toBe('Libre ahora: 1234,6 GB');
	});
});
