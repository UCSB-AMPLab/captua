// NEH-462: the cameras' alignment in the Overview's "Needs attention" block.
// An administrator sees one notice when a camera is recorded in the band
// adjust, or else when the step was never done or was recorded for another
// pair of cameras, with a button to the alignment step
// (/live-preview?alignment=1). Nothing shows when the step is done within
// the limits, when the read fails, or for any other role, which reads nothing.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { tick } from 'svelte';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { camerasApi, type AlignmentCamera, type AlignmentStatus } from '$lib/api';
import { authStore } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import AlignmentNotice from './AlignmentNotice.svelte';

async function settle() {
	for (let i = 0; i < 5; i++) {
		await tick();
		await new Promise((r) => setTimeout(r, 10));
	}
}

const camera = (
	role: 'left' | 'right',
	state: AlignmentCamera['state'],
	band: AlignmentCamera['band'] = null,
	stale_reason: AlignmentCamera['stale_reason'] = null
) => ({ role, hardware_id: role, state, band, alignment: null, stale_reason }) as AlignmentCamera;
const status = (cameras: AlignmentCamera[]): AlignmentStatus => ({
	step_due: cameras.some((c) => c.state !== 'recorded'),
	available: true,
	cameras
});
const notice = () => document.querySelector('[data-alignment-notice]');

function signIn(role: 'admin' | 'operator') {
	authStore.setSession({ id: 1, username: role, email: null, role, is_active: true });
}

beforeEach(() => locale.set('en'));
afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
});

describe('AlignmentNotice', () => {
	it('asks an administrator for the step never done', async () => {
		signIn('admin');
		vi.spyOn(camerasApi, 'getAlignment').mockResolvedValue(
			status([camera('left', 'missing'), camera('right', 'recorded', 'good')])
		);
		const { container } = render(AlignmentNotice);
		await settle();

		expect(notice()?.getAttribute('data-alignment-notice')).toBe('missing');
		expect(container.textContent).toContain(en.dash_align_missing);
		expect(container.querySelector('a')?.getAttribute('href')).toBe('/live-preview?alignment=1');
	});

	it('names the card when every stale camera was recorded with an earlier card', async () => {
		signIn('admin');
		const read = vi
			.spyOn(camerasApi, 'getAlignment')
			.mockResolvedValue(
				status([camera('left', 'stale', null, 'card'), camera('right', 'stale', null, 'card')])
			);
		const first = render(AlignmentNotice);
		await settle();
		expect(first.container.textContent).toContain(en.dash_align_stale_card);
		first.unmount();

		// One camera stale by the pair: the more general instruction.
		read.mockResolvedValue(
			status([camera('left', 'stale', null, 'card'), camera('right', 'stale', null, 'pair')])
		);
		const second = render(AlignmentNotice);
		await settle();
		expect(second.container.textContent).toContain(en.dash_align_stale);
		expect(second.container.textContent).not.toContain(en.dash_align_stale_card);
	});

	it('asks again for a pair recorded before, and says first when a camera needs adjusting', async () => {
		signIn('admin');
		const read = vi
			.spyOn(camerasApi, 'getAlignment')
			.mockResolvedValue(status([camera('left', 'stale'), camera('right', 'stale')]));
		const first = render(AlignmentNotice);
		await settle();
		expect(first.container.textContent).toContain(en.dash_align_stale);
		first.unmount();

		read.mockResolvedValue(
			status([camera('left', 'recorded', 'adjust'), camera('right', 'missing')])
		);
		const second = render(AlignmentNotice);
		await settle();
		expect(notice()?.getAttribute('data-alignment-notice')).toBe('adjust');
		expect(second.container.textContent).toContain(en.dash_align_adjust_title);
	});

	it('shows nothing when the step is done within the limits, or the read fails', async () => {
		signIn('admin');
		const read = vi
			.spyOn(camerasApi, 'getAlignment')
			.mockResolvedValue(
				status([camera('left', 'recorded', 'acceptable'), camera('right', 'recorded', 'good')])
			);
		const done = render(AlignmentNotice);
		await settle();
		expect(notice()).toBeNull();
		done.unmount();

		vi.spyOn(console, 'error').mockImplementation(() => {});
		read.mockRejectedValue(new Error('offline'));
		render(AlignmentNotice);
		await settle();
		expect(notice()).toBeNull();
	});

	it('reads nothing for any other role', async () => {
		signIn('operator');
		const read = vi.spyOn(camerasApi, 'getAlignment');
		render(AlignmentNotice);
		await settle();
		expect(read).not.toHaveBeenCalled();
		expect(notice()).toBeNull();
	});
});
