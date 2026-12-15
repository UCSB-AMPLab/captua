// NEH-189: the shared shutdown and restart flow — the confirmation, the
// request, the blocking state after a 200, and where a failure is shown.
//
// Version: 0.5.0
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { get } from 'svelte/store';
import { page } from 'vitest/browser';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { systemApi, PowerControlError } from '$lib/api';
import { powerControlOpen } from '$lib/stores/power';
import { es } from '$lib/i18n/es';
import PowerControl from './PowerControl.svelte';

describe('PowerControl', () => {
	let powerSpy: ReturnType<typeof vi.spyOn>;

	beforeEach(() => {
		powerSpy = vi.spyOn(systemApi, 'powerControl');
	});
	afterEach(() => {
		powerSpy.mockRestore();
	});

	it('asks before shutting down, sends the order on confirmation, and blocks the screen', async () => {
		powerSpy.mockResolvedValue({ message: 'ok' });
		const screen = render(PowerControl);
		screen.component.ask('poweroff');

		const dialog = page.getByRole('dialog', { name: '¿Apagar el equipo?' });
		await expect.element(dialog).toBeInTheDocument();
		expect(powerSpy).not.toHaveBeenCalled();

		await dialog.getByRole('button', { name: 'Sí, apagar' }).click();
		expect(powerSpy).toHaveBeenCalledWith('poweroff');
		await expect.element(page.getByText('Apagando el equipo…')).toBeInTheDocument();
		await expect.element(dialog).not.toBeInTheDocument();
	});

	it('sends nothing when the confirmation is cancelled', async () => {
		const screen = render(PowerControl);
		screen.component.ask('reboot');

		const dialog = page.getByRole('dialog', { name: '¿Reiniciar el equipo?' });
		await dialog.getByRole('button', { name: 'Cancelar' }).click();
		await expect.element(dialog).not.toBeInTheDocument();
		expect(powerSpy).not.toHaveBeenCalled();
	});

	it('reports itself open while the confirmation is up, so the capture key stays off', async () => {
		const screen = render(PowerControl);
		expect(get(powerControlOpen)).toBe(false);
		screen.component.ask('poweroff');
		await expect.poll(() => get(powerControlOpen)).toBe(true);

		await page.getByRole('button', { name: 'Cancelar' }).click();
		await expect.poll(() => get(powerControlOpen)).toBe(false);
	});

	it('on a 501, says power control is unavailable and does not block the screen', async () => {
		powerSpy.mockRejectedValue(new PowerControlError(501, 'Not Implemented'));
		const screen = render(PowerControl);
		screen.component.ask('poweroff');
		await page.getByRole('button', { name: 'Sí, apagar' }).click();

		const notice = page.getByRole('alertdialog');
		await expect
			.element(notice)
			.toHaveTextContent('El control de energía no está disponible en este equipo.');
		await expect.element(page.getByText('Apagando el equipo…')).not.toBeInTheDocument();

		await notice.getByRole('button', { name: 'Cerrar' }).click();
		await expect.element(notice).not.toBeInTheDocument();
	});

	it('on a 409 usb_copy_running, says a copy to a USB drive is running and does not block the screen', async () => {
		powerSpy.mockRejectedValue(new PowerControlError(409, 'x', 'usb_copy_running'));
		const screen = render(PowerControl);
		screen.component.ask('reboot');
		await page.getByRole('button', { name: 'Sí, reiniciar' }).click();
		const notice = page.getByRole('alertdialog');
		await expect.element(notice).toHaveTextContent(es.camera_kind_refused_usb_copy_running);
		await expect.element(page.getByText('Reiniciando el equipo…')).not.toBeInTheDocument();
	});

	it("reads the refusal's code and message from the backend's detail", async () => {
		powerSpy.mockRestore();
		const fetchSpy = vi
			.spyOn(globalThis, 'fetch')
			.mockResolvedValue(
				new Response(
					JSON.stringify({ detail: { code: 'usb_copy_running', message: 'English text' } }),
					{ status: 409, headers: { 'Content-Type': 'application/json' } }
				)
			);
		const refused = await systemApi.powerControl('reboot').catch((e: unknown) => e);
		expect(refused).toBeInstanceOf(PowerControlError);
		expect((refused as PowerControlError).code).toBe('usb_copy_running');
		expect((refused as PowerControlError).message).toBe('English text');
		fetchSpy.mockRestore();
		powerSpy = vi.spyOn(systemApi, 'powerControl');
	});

	it('hands the failure to onError instead of showing its own notice', async () => {
		powerSpy.mockRejectedValue(new PowerControlError(501, 'Not Implemented'));
		const onError = vi.fn<(message: string | null) => void>();
		const screen = render(PowerControl, { onError });
		screen.component.ask('poweroff');
		await page.getByRole('button', { name: 'Sí, apagar' }).click();

		await expect
			.poll(() => onError.mock.calls.at(-1)?.[0])
			.toBe('El control de energía no está disponible en este equipo.');
		await expect.element(page.getByRole('alertdialog')).not.toBeInTheDocument();
	});

	it('has the focus inside the confirmation once it opens (NEH-423)', async () => {
		const screen = render(PowerControl);
		screen.component.ask('poweroff');
		const dialog = page.getByRole('dialog', { name: '¿Apagar el equipo?' });
		await expect.element(dialog).toBeInTheDocument();
		await expect.poll(() => dialog.element().contains(document.activeElement)).toBe(true);
	});

	it('has the focus inside the failure notice once it opens (NEH-423)', async () => {
		powerSpy.mockRejectedValue(new PowerControlError(501, 'Not Implemented'));
		const screen = render(PowerControl);
		screen.component.ask('poweroff');
		await page.getByRole('button', { name: 'Sí, apagar' }).click();
		const notice = page.getByRole('alertdialog');
		await expect.element(notice).toBeInTheDocument();
		await expect.poll(() => notice.element().contains(document.activeElement)).toBe(true);
	});
});
