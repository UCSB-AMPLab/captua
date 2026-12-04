// The project list while the unit hides projects: the administrator, the
// operator and the reviewer are sent to Volumes, as the project page sends
// them, and the list is never shown or read before that. With projects
// shown, and for the testing account, whose unit state always shows them,
// the list stays. Nothing happens once the page has been left.
//
// Version: 0.4.1
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page } from 'vitest/browser';

const gotoMock = vi.hoisted(() => vi.fn());
vi.mock('$app/navigation', () => ({ goto: gotoMock }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { projectsApi, systemApi, type Project } from '$lib/api';
import { authStore, type AuthUser, type UserRole } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { resetUnit } from '$lib/unit-mode';
import { TESTING_USER } from '$lib/test-support/testing-routes';
import ProjectsPage from './+page.svelte';

const alpha = { id: 1, name: 'Alpha', created_at: '2026-11-01T00:00:00' } as Project;

function unit(projectsShown: boolean) {
	return {
		mode: projectsShown ? 'offline' : 'fisqua',
		projectsEnabled: true,
		projectsShown,
		defaultProjectId: 1,
		prerequisites: { backup: [], fisqua: [] }
	};
}

function signIn(role: UserRole) {
	authStore.setSession({ id: 1, username: role, email: null, role, is_active: true });
}

beforeEach(() => {
	locale.set('en');
	gotoMock.mockClear();
	vi.spyOn(projectsApi, 'list').mockResolvedValue([alpha]);
});
afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
	resetUnit();
});

describe('the project list while projects are hidden', () => {
	for (const role of ['admin', 'operator', 'reviewer'] as const) {
		it(`sends the ${role} to Volumes without showing or reading the list`, async () => {
			signIn(role);
			let answer!: (v: unknown) => void;
			vi.spyOn(systemApi, 'unit').mockReturnValue(new Promise((r) => (answer = r)) as never);
			onTestFinished(() => answer(undefined));
			const screen = render(ProjectsPage);
			await new Promise((r) => setTimeout(r, 50));
			expect(screen.container.textContent).not.toContain('Alpha');
			answer(unit(false));
			await vi.waitFor(() =>
				expect(gotoMock).toHaveBeenCalledWith('/dashboard/volumes', { replaceState: true })
			);
			await new Promise((r) => setTimeout(r, 50));
			expect(screen.container.textContent).not.toContain('Alpha');
			expect(projectsApi.list).not.toHaveBeenCalled();
		});
	}

	it('does not go once the page has been left', async () => {
		signIn('operator');
		let answer!: (v: unknown) => void;
		vi.spyOn(systemApi, 'unit').mockReturnValue(new Promise((r) => (answer = r)) as never);
		onTestFinished(() => answer(undefined));
		const screen = render(ProjectsPage);
		await vi.waitFor(() => expect(systemApi.unit).toHaveBeenCalled());
		screen.unmount();
		answer(unit(false));
		await new Promise((r) => setTimeout(r, 50));
		expect(gotoMock).not.toHaveBeenCalled();
	});
});

describe('the project list while projects are shown', () => {
	const users: [string, AuthUser][] = [
		['admin', { id: 1, username: 'admin1', email: null, role: 'admin', is_active: true }],
		['testing account', TESTING_USER]
	];
	for (const [label, user] of users) {
		it(`stays for the ${label}`, async () => {
			authStore.setSession(user);
			vi.spyOn(systemApi, 'unit').mockResolvedValue(unit(true) as never);
			render(ProjectsPage);
			await expect.element(page.getByText('Alpha')).toBeVisible();
			expect(gotoMock).not.toHaveBeenCalled();
		});
	}
});
