// NEH-302: the flag of a record whose latest capture was taken at a changed
// focal length: "Focal lengths differ", with one line per warning as its
// hover text, naming cameras (the left page is the right camera's). Nothing
// for a record without warnings or from a backend before 0.5.0. A picture
// less sharp than its camera's earlier ones has its own flag, "Less sharp",
// naming the camera; a record with both kinds shows both.
//
// Version: 0.5.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { es } from '$lib/i18n/es';
import FocalLengthPill from './FocalLengthPill.svelte';

const flagOf = (container: HTMLElement) => container.querySelector('[data-focal-length-flag]');
const sharpOf = (container: HTMLElement) => container.querySelector('[data-sharpness-flag]');

afterEach(() => locale.set('en'));

describe('FocalLengthPill', () => {
	it('shows the flag with the cameras and their focal lengths', () => {
		locale.set('en');
		const { container } = render(FocalLengthPill, {
			record: {
				focal_length_warnings: [
					{ kind: 'pair', left: 21, right: 23 },
					{ kind: 'volume', role: 'right', start: 21, now: 23 }
				]
			}
		});
		const flag = flagOf(container);
		expect(flag?.textContent?.trim()).toBe(en.pill_focal_length);
		expect(flag?.getAttribute('title')).toBe(
			`${en.pill_focal_pair(23, 21)} ${en.pill_focal_volume('left', 21, 23)}`
		);
		expect(flag?.getAttribute('title')).toContain('Left camera at 23 mm, right camera at 21 mm.');
	});

	it('is in Spanish in Spanish', () => {
		locale.set('es');
		const { container } = render(FocalLengthPill, {
			record: { focal_length_warnings: [{ kind: 'volume', role: 'single', start: 35, now: 40 }] }
		});
		expect(flagOf(container)?.textContent?.trim()).toBe(es.pill_focal_length);
		expect(flagOf(container)?.getAttribute('title')).toBe(es.pill_focal_volume('single', 35, 40));
	});

	it('shows nothing without warnings', () => {
		for (const focal_length_warnings of [null, undefined, []]) {
			const { container } = render(FocalLengthPill, { record: { focal_length_warnings } });
			expect(flagOf(container)).toBeNull();
		}
	});

	it('shows a less sharp flag naming the camera, without the focal length flag', () => {
		locale.set('en');
		const sharp = { kind: 'sharpness' as const, role: 'left' as const, score: 0.05, baseline: 0.6 };
		const { container } = render(FocalLengthPill, { record: { focal_length_warnings: [sharp] } });
		expect(flagOf(container)).toBeNull();
		const flag = sharpOf(container);
		expect(flag?.textContent?.trim()).toBe(en.pill_sharpness);
		// The left page is the right camera's.
		expect(flag?.getAttribute('title')).toBe(en.pill_sharpness_tip('right'));
		expect(flag?.getAttribute('title')).toBe(
			"The right camera's picture is less sharp than that camera's earlier pictures in this volume."
		);
	});

	it('shows both flags for a record with both kinds', () => {
		locale.set('en');
		const { container } = render(FocalLengthPill, {
			record: {
				focal_length_warnings: [
					{ kind: 'pair', left: 30, right: 18 },
					{ kind: 'sharpness', role: 'right', score: 0.05, baseline: 0.6 },
					{ kind: 'sharpness', role: 'single', score: 0.05, baseline: 0.6 }
				]
			}
		});
		expect(flagOf(container)?.getAttribute('title')).toBe(en.pill_focal_pair(18, 30));
		expect(sharpOf(container)?.getAttribute('title')).toBe(
			`${en.pill_sharpness_tip('left')} ${en.pill_sharpness_tip('single')}`
		);
	});

	it('names the less sharp camera in Spanish in Spanish', () => {
		locale.set('es');
		const { container } = render(FocalLengthPill, {
			record: {
				focal_length_warnings: [{ kind: 'sharpness', role: 'right', score: 0.05, baseline: 0.6 }]
			}
		});
		expect(sharpOf(container)?.textContent?.trim()).toBe('Foto menos nítida');
		expect(sharpOf(container)?.getAttribute('title')).toBe(es.pill_sharpness_tip('left'));
		expect(es.pill_sharpness_tip('left')).toContain('la cámara izquierda');
	});

	it('shows no less sharp flag without a sharpness warning', () => {
		const { container } = render(FocalLengthPill, {
			record: { focal_length_warnings: [{ kind: 'pair', left: 30, right: 18 }] }
		});
		expect(sharpOf(container)).toBeNull();
	});

	it('shows a page at the edge of its photo with its own flag', () => {
		locale.set('en');
		const { container } = render(FocalLengthPill, {
			record: { focal_length_warnings: [{ kind: 'page_edge', role: 'left', edges: ['outer'] }] }
		});
		const flag = container.querySelector('[data-page-edge-flag]');
		expect(flag?.textContent?.trim()).toBe(en.pill_edge);
		// The left page is the right camera's.
		expect(flag?.getAttribute('title')).toBe(en.pill_edge_tip('right', ['outer']));
		expect(flagOf(container)).toBeNull();
		expect(sharpOf(container)).toBeNull();
	});
});
