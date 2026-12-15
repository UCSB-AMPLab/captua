// NEH-506: the white-balance sample is read from the image of the pane that
// was clicked, whichever camera that pane shows. With the order swapped in
// double mode the first pane shows camera 1, so a choice of image by camera
// index reads the other pane's image. Each camera's preview here is a solid,
// distinct color (real PNGs drawn on a canvas and served through the
// component's own preview fetch), so the color handed to onSample says which
// image was read.
//
// Version: 0.5.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { userEvent } from '@vitest/browser/context';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import '../../app.css';

import LiveViewport from './LiveViewport.svelte';
import { wbSamplingStore } from '$lib/stores/wbSampling';

const COLORS: Record<number, [number, number, number]> = {
	0: [200, 40, 40],
	1: [40, 40, 200]
};

afterEach(() => {
	wbSamplingStore.set({ active: false, cameraIndex: 0, onSample: null });
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
	document.body.innerHTML = '';
});

async function solidPng(rgb: [number, number, number]): Promise<Blob> {
	const canvas = document.createElement('canvas');
	canvas.width = 120;
	canvas.height = 90;
	const ctx = canvas.getContext('2d');
	if (ctx) {
		ctx.fillStyle = `rgb(${rgb[0]}, ${rgb[1]}, ${rgb[2]})`;
		ctx.fillRect(0, 0, canvas.width, canvas.height);
	}
	return await new Promise<Blob>((resolve, reject) => {
		canvas.toBlob(
			(blob) => (blob ? resolve(blob) : reject(new Error('canvas.toBlob returned null'))),
			'image/png'
		);
	});
}

// Answers GET /cameras/preview/{index} with that camera's solid color.
function stubPreviewFetch() {
	vi.stubGlobal(
		'fetch',
		vi.fn(async (input: RequestInfo | URL) => {
			const url =
				typeof input === 'string'
					? input
					: input instanceof URL
						? input.href
						: (input as Request).url;
			const match = url.match(/\/cameras\/preview\/(\d+)/);
			const rgb = match ? COLORS[Number(match[1])] : undefined;
			if (!rgb) return new Response(null, { status: 404 });
			return new Response(await solidPng(rgb), { status: 200 });
		})
	);
}

function renderViewport(swapped: boolean) {
	const target = document.createElement('div');
	target.style.cssText = 'width: 1200px; height: 800px;';
	document.body.appendChild(target);
	const screen = render(LiveViewport, {
		target,
		props: {
			cameraMode: 'double' as const,
			swapped,
			projectId: 1,
			projectName: 'Test project',
			volumeId: 1,
			onCaptureDone: vi.fn(),
			devices: [],
			rotateDeg: { 0: 0, 1: 0 },
			onRotateDegChange: vi.fn()
		}
	});
	const matBoard = screen.container.querySelector('.mat-board') as HTMLElement;
	matBoard.style.cssText = 'width: 1000px; height: 600px; flex-shrink: 0;';
	return screen;
}

function paneImg(container: HTMLElement, pane: number): HTMLImageElement | null {
	const feeds = container.querySelectorAll('.camera-feed');
	return (feeds[pane]?.querySelector('img.feed-img') as HTMLImageElement | null) ?? null;
}

async function waitForBothPanes(container: HTMLElement) {
	for (const pane of [0, 1]) {
		await expect
			.poll(() => paneImg(container, pane)?.naturalWidth ?? 0, { timeout: 5000 })
			.toBe(120);
	}
}

// Starts sampling for `camera`, clicks the overlay in `pane`, and returns
// the color handed to onSample.
async function sampleFromPane(
	container: HTMLElement,
	camera: number,
	pane: number
): Promise<[number, number, number]> {
	const onSample = vi.fn();
	wbSamplingStore.set({ active: true, cameraIndex: camera, onSample });
	const feeds = container.querySelectorAll('.camera-feed');
	await expect
		.poll(() => feeds[pane]?.querySelector('.wb-sample-overlay') !== null, { timeout: 5000 })
		.toBe(true);
	const overlay = feeds[pane].querySelector('.wb-sample-overlay') as HTMLElement;
	// Off the center: the guide lines over the middle of the viewport take a
	// click there.
	await userEvent.click(overlay, { position: { x: 15, y: 15 } });
	await expect.poll(() => onSample.mock.calls.length, { timeout: 5000 }).toBe(1);
	return onSample.mock.calls[0] as [number, number, number];
}

describe('LiveViewport — white-balance sample from the clicked pane (NEH-506)', () => {
	it('not swapped: a click on the first pane reads camera 0', async () => {
		stubPreviewFetch();
		const screen = renderViewport(false);
		await waitForBothPanes(screen.container);

		expect(await sampleFromPane(screen.container, 0, 0)).toEqual(COLORS[0]);
	});

	it('swapped: a click on the first pane reads the first pane, which shows camera 1', async () => {
		stubPreviewFetch();
		const screen = renderViewport(true);
		await waitForBothPanes(screen.container);

		expect(await sampleFromPane(screen.container, 1, 0)).toEqual(COLORS[1]);
	});

	it('swapped: a click on the second pane reads the second pane, which shows camera 0', async () => {
		stubPreviewFetch();
		const screen = renderViewport(true);
		await waitForBothPanes(screen.container);

		expect(await sampleFromPane(screen.container, 0, 1)).toEqual(COLORS[0]);
	});
});
