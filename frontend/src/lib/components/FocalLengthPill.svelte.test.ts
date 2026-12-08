// NEH-302: the flag of a record whose latest capture was taken at a changed
// focal length: "Focal lengths differ", with one line per warning as its
// hover text, naming cameras (the left page is the right camera's). Nothing
// for a record without warnings or from a backend before 0.5.0, and nothing
// for a sharpness warning, which carries no focal length.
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

	it('is not drawn for a sharpness warning, which has no focal length', () => {
		const sharp = { kind: 'sharpness' as const, role: 'left' as const, score: 0.05, baseline: 0.6 };
		const { container } = render(FocalLengthPill, { record: { focal_length_warnings: [sharp] } });
		expect(flagOf(container)).toBeNull();
		const mixed = render(FocalLengthPill, {
			record: { focal_length_warnings: [sharp, { kind: 'pair', left: 30, right: 18 }] }
		});
		expect(flagOf(mixed.container)?.getAttribute('title')).toBe(en.pill_focal_pair(18, 30));
	});
});
