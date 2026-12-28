// NEH-302: the notice after a capture taken at a changed focal length. It
// names the cameras (the left page is the right camera's) with their focal
// lengths in millimetres, says which zoom ring to check, and closes only
// through "Continue anyway"; a dismissal that fails says so and keeps the
// notice open. A picture less sharp than its camera's earlier ones is named
// in the same notice, with its own title when no focal length changed.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import type { FocalLengthNotice } from '$lib/focal-length';
import FocalLengthNoticeDialog from './FocalLengthNoticeDialog.svelte';

const notice = (warnings: FocalLengthNotice['warnings']): FocalLengthNotice => ({
	record_id: 7,
	sequence: 3,
	warnings,
	raised_at: '2026-12-04T10:00:00'
});

const dialog = () => document.querySelector('[data-focal-length-notice]') as HTMLElement | null;
const text = () => dialog()?.textContent?.replace(/\s+/g, ' ') ?? '';
const button = () => dialog()?.querySelector('button') as HTMLButtonElement;

beforeEach(() => locale.set('en'));
afterEach(() => {
	locale.set('en');
	document.querySelectorAll('[data-focal-length-notice]').forEach((n) => n.remove());
});

describe('FocalLengthNoticeDialog', () => {
	it('names the camera that moved and the zoom ring to check', () => {
		render(FocalLengthNoticeDialog, {
			notice: notice([
				{ kind: 'pair', left: 21, right: 23 },
				{ kind: 'volume', role: 'right', start: 21, now: 23 }
			]),
			onDismiss: async () => {}
		});
		expect(text()).toContain(en.fl_pair(23, 21));
		expect(text()).toContain(en.fl_volume('left', 21, 23));
		expect(text()).toContain(en.fl_fix('left'));
		expect(button().textContent?.trim()).toBe(en.fl_continue);
	});

	it('asks to check both cameras when only the pair differs', () => {
		render(FocalLengthNoticeDialog, {
			notice: notice([{ kind: 'pair', left: 30, right: 18 }]),
			onDismiss: async () => {}
		});
		expect(text()).toContain(en.fl_fix('both'));
	});

	it('closes through "Continue anyway"', async () => {
		const onDismiss = vi.fn(async () => {});
		render(FocalLengthNoticeDialog, {
			notice: notice([{ kind: 'pair', left: 30, right: 18 }]),
			onDismiss
		});
		button().click();
		await vi.waitFor(() => expect(onDismiss).toHaveBeenCalledTimes(1));
	});

	it('says so when the dismissal fails', async () => {
		vi.spyOn(console, 'error').mockImplementation(() => {});
		render(FocalLengthNoticeDialog, {
			notice: notice([{ kind: 'pair', left: 30, right: 18 }]),
			onDismiss: async () => {
				throw new Error('offline');
			}
		});
		button().click();
		await vi.waitFor(() => expect(text()).toContain(en.fl_dismiss_failed));
		expect(button().disabled).toBe(false);
	});

	it('names the camera of a less sharp picture, without a zoom ring', () => {
		render(FocalLengthNoticeDialog, {
			notice: notice([{ kind: 'sharpness', role: 'right', score: 0.05, baseline: 0.6 }]),
			onDismiss: async () => {}
		});
		expect(dialog()?.querySelector('h3')?.textContent?.trim()).toBe(en.fl_sharp_title);
		expect(text()).toContain(en.fl_sharp('left'));
		expect(text()).not.toContain(en.fl_fix('both'));
		expect(button().textContent?.trim()).toBe(en.fl_continue);
	});

	it('shows a less sharp picture beside a moved zoom', () => {
		render(FocalLengthNoticeDialog, {
			notice: notice([
				{ kind: 'volume', role: 'left', start: 21, now: 23 },
				{ kind: 'sharpness', role: 'single', score: 0.05, baseline: 0.6 }
			]),
			onDismiss: async () => {}
		});
		expect(dialog()?.querySelector('h3')?.textContent?.trim()).toBe(en.fl_title);
		expect(text()).toContain(en.fl_volume('right', 21, 23));
		expect(text()).toContain(en.fl_sharp('single'));
		expect(text()).toContain(en.fl_fix('right'));
	});

	it('names the camera and the edge of a page that reaches it', () => {
		render(FocalLengthNoticeDialog, {
			notice: notice([{ kind: 'page_edge', role: 'left', edges: ['outer'] }]),
			onDismiss: async () => {}
		});
		expect(dialog()?.querySelector('h3')?.textContent?.trim()).toBe(en.fl_edge_title);
		expect(text()).toContain(en.fl_edge('right', ['outer']));
		expect(text()).not.toContain(en.fl_fix('both'));
	});

	it('keeps the title of the focus when a page is also at the edge', () => {
		render(FocalLengthNoticeDialog, {
			notice: notice([
				{ kind: 'sharpness', role: 'right', score: 0.05, baseline: 0.6 },
				{ kind: 'page_edge', role: 'left', edges: ['top'] }
			]),
			onDismiss: async () => {}
		});
		expect(dialog()?.querySelector('h3')?.textContent?.trim()).toBe(en.fl_sharp_title);
		expect(text()).toContain(en.fl_edge('right', ['top']));
	});
});
