// NEH-340: the flag a volume carries in its lists and on its page while it
// is asked for colour card shots and they are not all there: "No colour
// card shots" with none, "Colour card shots skipped" when a request was
// skipped (or a page went before the shots). Nothing with the setting off,
// for a volume whose shots are present, or from an older backend. Its hover
// text says that Captua sends the volume to Fisqua with a mark only where
// that happens: in Fisqua mode, for a volume not kept on the unit. Anywhere
// else, and while the unit's state is not known, the flag has no hover text.
//
// Version: 0.5.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { es } from '$lib/i18n/es';
import { unitState, type UnitState } from '$lib/unit-mode';
import ColourCardFlag from './ColourCardFlag.svelte';

const unit = (mode: UnitState['mode'], kept: number[] = []) =>
	({
		mode,
		projectsEnabled: false,
		projectsShown: false,
		defaultProjectId: null,
		prerequisites: { backup: [], fisqua: [] },
		keptVolumes: kept.map((id) => ({ id, name: `V${id}`, files: 0 }))
	}) as UnitState;

const none = { enabled: true, status: 'none', sets: 0 } as const;
const titleOf = (container: HTMLElement) =>
	container.querySelector('[data-colour-card-flag]')?.getAttribute('title') ?? null;

afterEach(() => {
	locale.set('en');
	unitState.set(null);
});

describe('ColourCardFlag', () => {
	it('none: "No colour card shots", saying how Fisqua receives the volume', () => {
		locale.set('en');
		unitState.set(unit('fisqua', [9]));
		const { container } = render(ColourCardFlag, { summary: none, volumeId: 4 });
		const flag = container.querySelector('[data-colour-card-flag]');
		expect(flag?.textContent?.trim()).toBe(en.cc_flag_none);
		expect(flag?.getAttribute('title')).toBe(en.cc_flag_title);
	});

	it('says nothing about Fisqua for a volume kept on the unit', () => {
		unitState.set(unit('fisqua', [4]));
		const { container } = render(ColourCardFlag, { summary: none, volumeId: 4 });
		expect(container.querySelector('[data-colour-card-flag]')?.textContent?.trim()).toBe(
			en.cc_flag_none
		);
		expect(titleOf(container)).toBeNull();
	});

	for (const mode of ['offline', 'backup'] as const) {
		it(`says nothing about Fisqua on a unit in ${mode} mode`, () => {
			unitState.set(unit(mode));
			const { container } = render(ColourCardFlag, { summary: none, volumeId: 4 });
			expect(titleOf(container)).toBeNull();
		});
	}

	it("says nothing about Fisqua while the unit's state is not known", () => {
		unitState.set(null);
		const { container } = render(ColourCardFlag, { summary: none, volumeId: 4 });
		expect(container.querySelector('[data-colour-card-flag]')).not.toBeNull();
		expect(titleOf(container)).toBeNull();
	});

	it('skipped, in Spanish', () => {
		locale.set('es');
		const { container } = render(ColourCardFlag, {
			summary: { enabled: true, status: 'skipped', sets: 1 }
		});
		expect(container.querySelector('[data-colour-card-flag]')?.textContent?.trim()).toBe(
			es.cc_flag_skipped
		);
	});

	for (const summary of [
		{ enabled: true, status: 'present', sets: 1 },
		{ enabled: false },
		null,
		undefined
	]) {
		it(`nothing for ${JSON.stringify(summary)}`, () => {
			const { container } = render(ColourCardFlag, { summary: summary as never });
			expect(container.querySelector('[data-colour-card-flag]')).toBeNull();
		});
	}
});
