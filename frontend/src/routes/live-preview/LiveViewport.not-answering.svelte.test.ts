// NEH-418: a camera whose start has not returned answers its preview with
// 503 and detail.code camera_not_answering. Its pane names it, tells the
// operator to turn it off and on and then to restart the unit, and offers
// "Restart the unit" (PowerControl). The other pane is left as it is, and
// a frame clears the notice. A preview request with no answer is given up
// after PREVIEW_ANSWER_TIMEOUT_MS, so the next poll can be answered.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page } from '@vitest/browser/context';
import { tick } from 'svelte';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import '../../app.css';

import LiveViewport from './LiveViewport.svelte';
import { camerasApi, type CameraCapabilities } from '$lib/api';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { clearChord } from '$lib/capture-key';

const INTERVAL_MS = 2000;
const ANSWER_TIMEOUT_MS = 45_000;

const CAPS: CameraCapabilities = {
	backend: 'gphoto2',
	live_preview: true,
	focus_control: false,
	live_controls: false,
	zoom: false,
	autofocus_calibration: false,
	dslr_settings: true,
	continuous_preview: true
};

type Answer = 'frame' | 'not-answering' | 'never';

async function framePng(): Promise<Blob> {
	const canvas = document.createElement('canvas');
	canvas.width = 400;
	canvas.height = 300;
	return await new Promise<Blob>((resolve, reject) => {
		canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('no blob'))), 'image/png');
	});
}

function stubCameras(answers: Record<number, Answer>) {
	const calls: number[] = [];
	vi.stubGlobal(
		'fetch',
		vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
			const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
			const match = url.match(/\/cameras\/preview\/(\d+)/);
			if (!match) return new Response(null, { status: 404 });
			const idx = Number(match[1]);
			calls.push(idx);
			switch (answers[idx]) {
				case 'frame':
					return new Response(await framePng(), { status: 200 });
				case 'not-answering':
					return new Response(
						JSON.stringify({
							detail: { code: 'camera_not_answering', camera_index: idx, message: 'x' }
						}),
						{ status: 503, headers: { 'Content-Type': 'application/json' } }
					);
				default:
					// The request whose camera start never returns: no answer until
					// the caller gives up.
					return await new Promise<Response>((_, reject) => {
						init?.signal?.addEventListener('abort', () =>
							reject(new DOMException('aborted', 'AbortError'))
						);
					});
			}
		})
	);
	return calls;
}

function renderViewport(overrides: Record<string, unknown> = {}) {
	vi.spyOn(camerasApi, 'getCapabilities').mockResolvedValue(CAPS);
	const target = document.createElement('div');
	target.style.cssText = 'width: 2000px; height: 2000px;';
	document.body.appendChild(target);
	return render(LiveViewport, {
		target,
		props: {
			cameraMode: 'double' as const,
			shutterSpeed: '1/125s',
			iso: '100',
			aperture: '5.6',
			projectId: 1,
			projectName: 'Test project',
			collectionId: 1,
			onCaptureDone: vi.fn(),
			devices: [],
			rotateDeg: { 0: 0, 1: 0 },
			onRotateDegChange: vi.fn(),
			...overrides
		}
	});
}

const feeds = (c: HTMLElement) => c.querySelectorAll('.camera-feed');
const notice = (c: HTMLElement, pane: number) =>
	feeds(c)[pane]?.querySelector('.camera-not-answering') ?? null;

const realSetTimeout = globalThis.setTimeout.bind(globalThis);
async function settle() {
	for (let i = 0; i < 5; i++) {
		await tick();
		await new Promise((r) => realSetTimeout(r, 20));
	}
}

beforeEach(() => {
	locale.set('en');
});

afterEach(() => {
	vi.useRealTimers();
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
	clearChord();
});

describe('LiveViewport — a camera that is not answering (NEH-418)', () => {
	it('names the camera on its pane, leaves the other pane alone, and a frame clears it', async () => {
		vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] });
		const answers: Record<number, Answer> = { 0: 'not-answering', 1: 'frame' };
		stubCameras(answers);
		const { container: c } = renderViewport();
		await expect
			.poll(() => notice(c, 0)?.textContent ?? '')
			.toContain(en.lv_camera_not_answering(en.lv_camera_in_sentence({ number: 1 })));
		expect(notice(c, 1)).toBeNull();
		answers[0] = 'frame';
		vi.advanceTimersByTime(INTERVAL_MS);
		await settle();
		await expect.poll(() => notice(c, 0)).toBeNull();
	});

	it('names the camera by the page it photographs once the roles are confirmed', async () => {
		vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] });
		stubCameras({ 0: 'not-answering', 1: 'frame' });
		const { container: c } = renderViewport({ swapLocked: true });
		// The left pane shows the role-left camera, which is the right camera.
		await expect
			.poll(() => notice(c, 0)?.textContent ?? '')
			.toContain(en.lv_camera_not_answering('the right camera'));
	});

	it('offers "Restart the unit", which asks for the confirmation', async () => {
		vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] });
		stubCameras({ 0: 'not-answering', 1: 'frame' });
		const { container: c } = renderViewport();
		await expect.poll(() => notice(c, 0)).not.toBeNull();
		const button = notice(c, 0)!.querySelector('button') as HTMLButtonElement;
		expect(button.textContent?.trim()).toBe(en.config_reboot_label);
		button.click();
		await expect.element(page.getByText(en.config_confirm_reboot_title)).toBeVisible();
	});

	it('gives up a preview request with no answer, so the next poll gets the report', async () => {
		vi.useFakeTimers({
			toFake: ['setInterval', 'clearInterval', 'setTimeout', 'clearTimeout', 'Date']
		});
		const answers: Record<number, Answer> = { 0: 'never', 1: 'frame' };
		const calls = stubCameras(answers);
		const { container: c } = renderViewport();
		await settle();
		expect(calls.filter((cam) => cam === 0)).toHaveLength(1);
		// While the first request is unanswered, no other is sent for camera 0.
		vi.advanceTimersByTime(INTERVAL_MS * 3);
		await settle();
		expect(calls.filter((cam) => cam === 0)).toHaveLength(1);
		answers[0] = 'not-answering';
		vi.advanceTimersByTime(ANSWER_TIMEOUT_MS);
		await settle();
		vi.advanceTimersByTime(INTERVAL_MS);
		await settle();
		expect(calls.filter((cam) => cam === 0).length).toBeGreaterThan(1);
		await expect.poll(() => notice(c, 0)).not.toBeNull();
	});
});
