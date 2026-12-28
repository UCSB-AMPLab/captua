// NEH-346: Settings > Cameras, "Exposure", for the administrator only. Each
// setting lists "Left to the camera" and the choices the open cameras offer;
// "Save" sends the four values to PUT /cameras/exposure, and the answer is
// shown. Each open camera's values are listed, with what is not the unit's
// choice and what Captua could not set. A unit whose cameras take no choice
// says so and offers no list. A save refused because another person's quick
// scan holds the cameras names that person (NEH-354). White balance or ISO
// left to cameras that read it as automatic is named beside "Save", before
// and after saving, and saving stays allowed (NEH-513).
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page, userEvent } from 'vitest/browser';

vi.mock('$env/dynamic/public', () => ({ env: {} }));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));

import { ApiError, camerasApi } from '$lib/api';
import { authStore, type UserRole } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import '../../../../app.css';
import ExposureSetting from './ExposureSetting.svelte';

function signIn(role: UserRole) {
	authStore.setSession({ id: 1, username: role, email: null, role, is_active: true });
}

const KEYS = ['white_balance', 'iso', 'shutter_speed', 'aperture'];
const CHOICES = {
	white_balance: ['Auto', 'Daylight', 'Tungsten'],
	iso: ['Auto', '100', '200'],
	shutter_speed: ['auto', '1/60', '1/125'],
	aperture: ['implicit auto', '5.6', '8']
};
const report = (extra: object = {}) => ({
	state: 'not_set',
	settable: KEYS,
	values: null,
	choices: CHOICES,
	cameras: [
		{
			index: 0,
			role: 'right',
			settable: KEYS,
			read: { white_balance: 'Auto', iso: 'Auto', shutter_speed: 'auto', aperture: '8' },
			choices: CHOICES,
			unconfirmed: [],
			differs: [],
			automatic: ['white_balance', 'iso', 'shutter_speed']
		}
	],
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

const list = (name: string) => page.getByRole('combobox', { name });

describe('Settings > Cameras: Exposure', () => {
	it("lists the cameras' own choices and the values each camera is on", async () => {
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(report());
		render(ExposureSetting);
		await expect.element(list(en.exposure_white_balance)).toBeVisible();
		await expect.element(page.getByText(en.exposure_setting_not_set)).toBeVisible();
		const options = [...(list(en.exposure_iso).element() as HTMLSelectElement).options].map(
			(o) => o.textContent
		);
		expect(options).toEqual([en.exposure_left_to_camera, 'Auto', '100', '200']);
		await expect
			.element(page.getByText('Auto white balance · Auto ISO · Auto shutter speed · f/8'))
			.toBeVisible();
	});

	it('saves the chosen values, with a setting left to the camera as null', async () => {
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(report());
		const values = {
			white_balance: 'Daylight',
			iso: '100',
			shutter_speed: '1/125',
			aperture: null
		};
		const put = vi
			.spyOn(camerasApi, 'setExposure')
			.mockResolvedValue(report({ state: 'set', values }));
		render(ExposureSetting);
		await userEvent.selectOptions(list(en.exposure_white_balance), 'Daylight');
		await userEvent.selectOptions(list(en.exposure_iso), '100');
		await userEvent.selectOptions(list(en.exposure_shutter_speed), '1/125');
		await userEvent.click(page.getByRole('button', { name: en.exposure_save }));
		await expect.element(page.getByText(en.exposure_saved)).toBeVisible();
		expect(put).toHaveBeenCalledWith(values);
	});

	it('names the white balance and ISO left to cameras on automatic, before and after saving', async () => {
		// NEH-513: every setting left to the cameras, both on white balance and ISO Auto.
		const read = { white_balance: 'Auto', iso: 'Auto', shutter_speed: '1/125', aperture: '5.6' };
		const camera = { ...report().cameras[0], read, automatic: ['white_balance', 'iso'] };
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(report({ cameras: [camera] }));
		// The answer differs from the report read first: ISO no longer automatic.
		const put = vi.spyOn(camerasApi, 'setExposure').mockResolvedValue(
			report({
				state: 'set',
				values: { white_balance: null, iso: null, shutter_speed: null, aperture: null },
				cameras: [
					{ ...camera, read: { ...read, iso: '100' }, automatic: ['white_balance'] },
					{
						...camera,
						index: 1,
						role: 'left',
						read: { ...read, iso: '100' },
						automatic: ['white_balance']
					}
				]
			})
		);
		render(ExposureSetting);
		await expect
			.element(page.getByText(en.exposure_stays_automatic('white balance and ISO', 2)))
			.toBeVisible();
		const save = page.getByRole('button', { name: en.exposure_save });
		await expect.element(save).toBeEnabled();
		await userEvent.click(save);
		await expect.element(page.getByText(en.exposure_saved)).toBeVisible();
		expect(put).toHaveBeenCalled();
		await expect
			.element(page.getByText(en.exposure_stays_automatic('white balance', 1)))
			.toBeVisible();
	});

	it('names a white balance or ISO chosen as automatic from the list', async () => {
		const chosenRead = {
			white_balance: 'Daylight',
			iso: '100',
			shutter_speed: '1/125',
			aperture: '8'
		};
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(
			report({ cameras: [{ ...report().cameras[0], read: chosenRead, automatic: [] }] })
		);
		const view = render(ExposureSetting);
		await expect.element(list(en.exposure_iso)).toBeVisible();
		expect(view.container.querySelector('[data-exposure-automatic]')).toBeNull();
		await userEvent.selectOptions(list(en.exposure_iso), 'Auto');
		await expect.element(page.getByText(en.exposure_stays_automatic('ISO', 1))).toBeVisible();
	});

	it('drops a setting from the warning once a value is chosen for it', async () => {
		const camera = { ...report().cameras[0], automatic: ['white_balance', 'iso'] };
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(report({ cameras: [camera] }));
		const view = render(ExposureSetting);
		await expect
			.element(page.getByText(en.exposure_stays_automatic('white balance and ISO', 2)))
			.toBeVisible();
		await userEvent.selectOptions(list(en.exposure_iso), '100');
		await expect
			.element(page.getByText(en.exposure_stays_automatic('white balance', 1)))
			.toBeVisible();
		await userEvent.selectOptions(list(en.exposure_white_balance), 'Daylight');
		await vi.waitFor(() =>
			expect(view.container.querySelector('[data-exposure-automatic]')).toBeNull()
		);
	});

	it('gives no warning for a shutter speed or aperture on automatic', async () => {
		const read = { white_balance: 'Daylight', iso: '100', shutter_speed: 'auto', aperture: 'Auto' };
		const camera = { ...report().cameras[0], read, automatic: ['shutter_speed', 'aperture'] };
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(report({ cameras: [camera] }));
		const view = render(ExposureSetting);
		await expect.element(list(en.exposure_white_balance)).toBeVisible();
		expect(view.container.querySelector('[data-exposure-automatic]')).toBeNull();
	});

	it('says why a value was refused', async () => {
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(report());
		vi.spyOn(camerasApi, 'setExposure').mockRejectedValue(
			new ApiError('refused', { code: 'exposure_choice_refused' }, 422)
		);
		render(ExposureSetting);
		await userEvent.click(page.getByRole('button', { name: en.exposure_save }));
		await expect.element(page.getByText(en.exposure_refused)).toBeVisible();
	});

	it('names whoever holds the cameras for a quick scan when the save is refused', async () => {
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(report());
		vi.spyOn(camerasApi, 'setExposure').mockRejectedValue(
			new ApiError(
				'English',
				{ code: 'quick_scan_holds_cameras', username: 'vera', until: '2026-12-05T10:10:00+00:00' },
				409
			)
		);
		render(ExposureSetting);
		await userEvent.click(page.getByRole('button', { name: en.exposure_save }));
		await expect.element(page.getByText(en.qs_err_holds_cameras('vera'))).toBeVisible();
	});

	it('marks a camera that is not on the unit choice or did not take it', async () => {
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(
			report({
				state: 'set',
				values: { white_balance: 'Daylight', iso: '100', shutter_speed: null, aperture: null },
				cameras: [
					{
						...report().cameras[0],
						differs: ['white_balance'],
						unconfirmed: ['iso']
					}
				]
			})
		);
		render(ExposureSetting);
		await expect.element(page.getByText(en.exposure_camera_differs('white balance'))).toBeVisible();
		await expect.element(page.getByText(en.exposure_camera_unconfirmed('ISO'))).toBeVisible();
	});

	it('says that Captua does not set the exposure of cameras that take no choice', async () => {
		vi.spyOn(camerasApi, 'getExposure').mockResolvedValue(
			report({ state: 'unsupported', settable: [], choices: {}, cameras: [] })
		);
		render(ExposureSetting);
		await expect.element(page.getByText(en.exposure_unsupported)).toBeVisible();
		expect(page.getByRole('combobox').elements()).toHaveLength(0);
	});

	it('shows nothing to an operator and reads nothing', async () => {
		signIn('operator');
		const read = vi.spyOn(camerasApi, 'getExposure');
		const view = render(ExposureSetting);
		await new Promise((r) => setTimeout(r, 50));
		expect(read).not.toHaveBeenCalled();
		expect(view.container.querySelector('[data-exposure-setting]')).toBeNull();
	});
});
