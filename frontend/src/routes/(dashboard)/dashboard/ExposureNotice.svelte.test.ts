// NEH-346, NEH-513: the Overview's exposure notice in "Needs attention", for
// administrators only. Until an administrator chooses the unit's exposure,
// it says that each camera chooses its own and links to Settings > Cameras;
// once chosen, it names each camera that did not take a chosen value, or
// else each camera that chooses its own white balance or ISO for every
// picture. A unit whose cameras take no choice, another role and a failed
// read show nothing.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page } from 'vitest/browser';

vi.mock('$env/dynamic/public', () => ({ env: {} }));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));

import { camerasApi } from '$lib/api';
import { authStore, type UserRole } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import '../../../app.css';
import ExposureNotice from './ExposureNotice.svelte';

function signIn(role: UserRole) {
	authStore.setSession({ id: 1, username: role, email: null, role, is_active: true });
}

const KEYS = ['white_balance', 'iso', 'shutter_speed', 'aperture'];
const cam = (
	index: number,
	role: string,
	unconfirmed: string[] = [],
	automatic: string[] = [],
	read: object = {}
) => ({
	index,
	role,
	settable: KEYS,
	read,
	choices: {},
	unconfirmed,
	differs: [],
	automatic
});
// What the cameras read at the unit on 16 December (NEH-513).
const UNIT_READ = { white_balance: 'Auto', iso: 'Auto', shutter_speed: '1/125', aperture: '5.6' };
const report = (extra: object) => ({
	state: 'set',
	settable: KEYS,
	values: null,
	choices: {},
	cameras: [],
	...extra
});

beforeEach(() => {
	locale.set('en');
	signIn('admin');
});
afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
});

describe('Needs attention: the unit exposure', () => {
	it('tells an administrator the exposure is not set, with the way to Settings', async () => {
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(report({ state: 'not_set' }));
		render(ExposureNotice);
		await expect.element(page.getByText(en.dash_exposure_not_set_title)).toBeVisible();
		await expect
			.element(page.getByRole('link', { name: en.dash_exposure_link }))
			.toHaveAttribute('href', '/dashboard/config?section=cameras');
	});

	it('names the camera that did not take a chosen value', async () => {
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(
			report({ cameras: [cam(0, 'right', ['white_balance', 'iso']), cam(1, 'left')] })
		);
		render(ExposureNotice);
		await expect.element(page.getByText(en.dash_exposure_unconfirmed_title)).toBeVisible();
		await expect.element(page.getByText('Left camera: white balance and ISO.')).toBeVisible();
		expect(page.getByText(/^Right camera:/).elements()).toHaveLength(0);
	});

	it('names the cameras that choose their own white balance and ISO once the exposure is set', async () => {
		// NEH-513: the report from a unit on 16 December, every value left to the cameras.
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(
			report({
				values: { white_balance: null, iso: null, shutter_speed: null, aperture: null },
				cameras: [
					cam(0, 'right', [], ['white_balance', 'iso'], UNIT_READ),
					cam(1, 'left', [], ['white_balance', 'iso'], UNIT_READ)
				]
			})
		);
		render(ExposureNotice);
		await expect.element(page.getByText(en.dash_exposure_automatic_title)).toBeVisible();
		await expect
			.element(
				page.getByText(en.dash_exposure_automatic_camera('Left camera', 'white balance and ISO', 2))
			)
			.toBeVisible();
		await expect
			.element(
				page.getByText(
					en.dash_exposure_automatic_camera('Right camera', 'white balance and ISO', 2)
				)
			)
			.toBeVisible();
		await expect.element(page.getByText(en.dash_exposure_automatic_body)).toBeVisible();
		await expect
			.element(page.getByRole('link', { name: en.dash_exposure_link }))
			.toHaveAttribute('href', '/dashboard/config?section=cameras');
	});

	it('names every camera for an ISO the unit chose as automatic', async () => {
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(
			report({
				values: { white_balance: 'Daylight', iso: 'Auto', shutter_speed: null, aperture: null },
				cameras: [cam(0, 'right', [], [], UNIT_READ), cam(1, 'left', [], [], UNIT_READ)]
			})
		);
		render(ExposureNotice);
		await expect
			.element(page.getByText(en.dash_exposure_automatic_camera('Left camera', 'ISO', 1)))
			.toBeVisible();
		await expect
			.element(page.getByText(en.dash_exposure_automatic_camera('Right camera', 'ISO', 1)))
			.toBeVisible();
	});

	it('says nothing of a camera turned to automatic white balance when the unit chose Daylight', async () => {
		const read = vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(
			report({
				values: { white_balance: 'Daylight', iso: null, shutter_speed: null, aperture: null },
				cameras: [
					{ ...cam(0, 'right', [], ['white_balance'], UNIT_READ), differs: ['white_balance'] },
					cam(1, 'left', [], [], { ...UNIT_READ, white_balance: 'Daylight', iso: '100' })
				]
			})
		);
		const view = render(ExposureNotice);
		await vi.waitFor(() => expect(read).toHaveBeenCalled());
		await new Promise((r) => setTimeout(r, 50));
		expect(view.container.querySelector('[data-attention-notice]')).toBeNull();
	});

	it('says nothing of a shutter speed or aperture on automatic', async () => {
		const read = vi
			.spyOn(camerasApi, 'getExposure')
			.mockResolvedValue(
				report({ cameras: [cam(0, 'right', [], ['shutter_speed', 'aperture']), cam(1, 'left')] })
			);
		const view = render(ExposureNotice);
		await vi.waitFor(() => expect(read).toHaveBeenCalled());
		await new Promise((r) => setTimeout(r, 50));
		expect(view.container.querySelector('[data-attention-notice]')).toBeNull();
	});

	it('shows nothing once the cameras took the values, or when Captua sets none on them', async () => {
		const read = vi
			.spyOn(camerasApi, 'getExposure')
			.mockResolvedValue(report({ cameras: [cam(0, 'right'), cam(1, 'left')] }));
		const first = render(ExposureNotice);
		await vi.waitFor(() => expect(read).toHaveBeenCalled());
		await new Promise((r) => setTimeout(r, 50));
		expect(first.container.querySelector('[data-attention-notice]')).toBeNull();
		first.unmount();

		read.mockResolvedValue(report({ state: 'unsupported', settable: [] }));
		const second = render(ExposureNotice);
		await new Promise((r) => setTimeout(r, 50));
		expect(second.container.querySelector('[data-attention-notice]')).toBeNull();
	});

	it('reads nothing and shows nothing for an operator', async () => {
		signIn('operator');
		const read = vi.spyOn(camerasApi, 'getExposure');
		const view = render(ExposureNotice);
		await new Promise((r) => setTimeout(r, 50));
		expect(read).not.toHaveBeenCalled();
		expect(view.container.querySelector('[data-attention-notice]')).toBeNull();
	});
});
