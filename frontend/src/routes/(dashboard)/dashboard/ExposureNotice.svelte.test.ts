// NEH-346: the Overview's exposure notice in "Needs attention", for
// administrators only. Until an administrator chooses the unit's exposure,
// it says that each camera chooses its own and links to Settings > Cameras;
// once chosen, it names each camera that did not take a chosen value. A unit
// whose cameras take no choice, another role and a failed read show nothing.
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
const cam = (index: number, role: string, unconfirmed: string[] = []) => ({
	index,
	role,
	settable: KEYS,
	read: {},
	choices: {},
	unconfirmed,
	differs: [],
	automatic: []
});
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
