// What the Users page's dialog sends when it saves, and what it shows.
//
// Create checks, in this order and before anything is sent, the username
// (required), the email (optional, but an address when given), the password
// (required, at least PASSWORD_MIN_LENGTH characters) and its repetition;
// the first that fails is the one line shown, and the dialog stays open. A
// valid form is sent as one registration with the username and the email
// trimmed (an empty email as null), the password as typed and the chosen
// role; a role other than reviewer is then set on the new account.
//
// Edit sends the role only when it changed, then the status only when it
// changed, in that order; the first refusal stops the rest. After a
// successful save the list is read again and the dialog closes; after a
// refusal the list is not read again and the dialog stays open with the
// refusal's line. While a save is being sent the button says so and cannot
// be pressed.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page, userEvent } from 'vitest/browser';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { authStore } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import '../../../../app.css';
import UsersPage from './+page.svelte';

const users = [
	{
		id: 3,
		username: 'jefa',
		email: null,
		role: 'admin',
		is_active: true,
		created_at: '2026-01-01T00:00:00Z'
	},
	{
		id: 4,
		username: 'ana',
		email: null,
		role: 'operator',
		is_active: true,
		created_at: '2026-01-01T00:00:00Z'
	}
];

const CREATED = { id: 9, username: 'nueva', email: null, role: 'reviewer', is_active: true };

function json(body: unknown, status = 200) {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json' }
	});
}

let requests: { call: string; body: unknown }[];
let answer: (method: string, path: string) => Response | Promise<Response> | null;

function calls() {
	return requests.map((r) => r.call);
}

beforeEach(() => {
	locale.set('en');
	requests = [];
	answer = () => null;
	authStore.setSession({ id: 3, username: 'jefa', email: null, role: 'admin', is_active: true });
	vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
		const url = new URL(
			typeof input === 'string' ? input : (input as Request).url,
			'http://localhost:8000'
		);
		const method = (init?.method ?? 'GET').toUpperCase();
		const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined;
		requests.push({ call: `${method} ${url.pathname}${url.search}`, body });
		const given = answer(method, url.pathname);
		if (given) return given;
		if (url.pathname === '/auth/users') return json(users);
		if (url.pathname === '/auth/register') return json(CREATED);
		if (url.pathname.startsWith('/auth/users/')) return json({ ...users[1] });
		return json(null);
	});
});
afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
});

function dialog(): HTMLElement | null {
	return document.querySelector('[role="dialog"]');
}

function rowOf(name: string) {
	return [...document.querySelectorAll('tr.table-row')].find(
		(r) => r.querySelector('.user-fullname')?.textContent?.trim() === name
	) as HTMLElement;
}

function roleButton(label: string): HTMLButtonElement {
	return [...dialog()!.querySelectorAll('button.role-option')].find(
		(b) => b.querySelector('.role-option-label')?.textContent?.trim() === label
	) as HTMLButtonElement;
}

function errorLines(): string[] {
	return [...dialog()!.querySelectorAll('.form-error')].map((e) => e.textContent!.trim());
}

async function openCreate() {
	render(UsersPage);
	await expect.element(page.getByText('jefa', { exact: true })).toBeVisible();
	await page.getByRole('button', { name: en.users_new }).click();
	await expect.element(page.getByRole('dialog')).toBeVisible();
}

async function fillCreate(f: { username?: string; email?: string; pw?: string; confirm?: string }) {
	if (f.username !== undefined)
		await userEvent.fill(page.getByPlaceholder(en.users_ph_username), f.username);
	if (f.email !== undefined)
		await userEvent.fill(page.getByPlaceholder(en.users_ph_email), f.email);
	if (f.pw !== undefined) await userEvent.fill(page.getByPlaceholder(en.users_ph_password), f.pw);
	if (f.confirm !== undefined)
		await userEvent.fill(page.getByPlaceholder(en.users_ph_confirm), f.confirm);
}

async function pressCreate() {
	await page.getByRole('button', { name: en.users_create_btn }).click();
}

async function openEditOfAna() {
	render(UsersPage);
	await expect.element(page.getByText('ana', { exact: true })).toBeVisible();
	(rowOf('ana').querySelector('.btn-actions') as HTMLElement).click();
	const item = page.getByRole('button', { name: en.common_edit });
	await expect.element(item).toBeInTheDocument();
	(item.element() as HTMLButtonElement).click();
	await expect.element(page.getByRole('dialog')).toBeVisible();
}

async function pressSave() {
	await page.getByRole('button', { name: en.common_save_changes }).click();
}

describe('create: refusals before anything is sent', () => {
	const cases: [string, Parameters<typeof fillCreate>[0], string][] = [
		[
			'a blank username, before a bad email',
			{ username: '   ', email: 'x@', pw: 'fake-pw-12', confirm: 'fake-pw-12' },
			en.users_val_username_required
		],
		[
			'an email that is not an address, before a blank password',
			{ username: 'nueva', email: 'x@', pw: '', confirm: '' },
			en.users_val_email_format
		],
		[
			'a blank password, before a mismatch',
			{ username: 'nueva', pw: '   ', confirm: 'other' },
			en.users_val_password_required
		],
		[
			'a short password, before a mismatch',
			{ username: 'nueva', pw: 'fake-pw', confirm: 'other' },
			en.common_password_too_short(8)
		],
		[
			'a repetition that differs',
			{ username: 'nueva', pw: 'fake-pw-12', confirm: 'fake-pw-13' },
			en.users_val_password_mismatch
		]
	];

	for (const [what, fields, line] of cases) {
		it(`shows one line for ${what}, keeps the dialog open and sends nothing`, async () => {
			await openCreate();
			await fillCreate(fields);
			await pressCreate();
			await expect.element(page.getByText(line)).toBeVisible();
			expect(errorLines()).toEqual([line]);
			expect(dialog()).not.toBeNull();
			expect(calls()).toEqual(['GET /auth/users']);
		});
	}

	it('clears the earlier line when the next attempt succeeds', async () => {
		await openCreate();
		await fillCreate({ username: 'nueva', pw: 'fake-pw-12', confirm: 'fake-pw-13' });
		await pressCreate();
		await expect.element(page.getByText(en.users_val_password_mismatch)).toBeVisible();
		await fillCreate({ confirm: 'fake-pw-12' });
		await pressCreate();
		await expect.element(page.getByRole('dialog')).not.toBeInTheDocument();
	});
});

describe('create: what is sent', () => {
	it('sends a reviewer as one registration, then reads the list and closes', async () => {
		await openCreate();
		await fillCreate({
			username: '  nueva  ',
			email: '  nueva@example.org ',
			pw: ' fake-pw-12 ',
			confirm: ' fake-pw-12 '
		});
		await pressCreate();
		await expect.element(page.getByRole('dialog')).not.toBeInTheDocument();
		expect(calls()).toEqual(['GET /auth/users', 'POST /auth/register', 'GET /auth/users']);
		expect(requests[1].body).toEqual({
			username: 'nueva',
			email: 'nueva@example.org',
			password: ' fake-pw-12 ',
			role: 'reviewer'
		});
	});

	it('sends an empty email as null, and sets any other role on the new account', async () => {
		await openCreate();
		await fillCreate({ username: 'nueva', pw: 'fake-pw-12', confirm: 'fake-pw-12' });
		roleButton(en.role_operator).click();
		await pressCreate();
		await expect.element(page.getByRole('dialog')).not.toBeInTheDocument();
		expect(calls()).toEqual([
			'GET /auth/users',
			'POST /auth/register',
			'PATCH /auth/users/9/role',
			'GET /auth/users'
		]);
		expect(requests[1].body).toMatchObject({ email: null, role: 'operator' });
		expect(requests[2].body).toEqual({ role: 'operator' });
	});

	it('keeps the dialog open with the refusal and does not read the list again', async () => {
		answer = (method, path) =>
			method === 'POST' && path === '/auth/register' ? json({ detail: 'nope' }, 400) : null;
		await openCreate();
		await fillCreate({ username: 'nueva', pw: 'fake-pw-12', confirm: 'fake-pw-12' });
		await pressCreate();
		await expect.element(page.getByText(en.users_err_create)).toBeVisible();
		expect(errorLines()).toEqual([en.users_err_create]);
		expect(calls()).toEqual(['GET /auth/users', 'POST /auth/register']);
	});

	it('says it is saving and cannot be pressed while the registration is sent', async () => {
		let release!: (r: Response) => void;
		answer = (method, path) =>
			method === 'POST' && path === '/auth/register'
				? new Promise<Response>((resolve) => (release = resolve))
				: null;
		await openCreate();
		await fillCreate({ username: 'nueva', pw: 'fake-pw-12', confirm: 'fake-pw-12' });
		await pressCreate();
		const busy = page.getByRole('button', { name: en.common_saving });
		await expect.element(busy).toBeDisabled();
		release(json(CREATED));
		await expect.element(page.getByRole('dialog')).not.toBeInTheDocument();
	});
});

describe('edit: what is sent', () => {
	it('sends nothing for an unchanged account, then reads the list and closes', async () => {
		await openEditOfAna();
		await pressSave();
		await expect.element(page.getByRole('dialog')).not.toBeInTheDocument();
		expect(calls()).toEqual(['GET /auth/users', 'GET /auth/users']);
	});

	it('sends only the role when only the role changed', async () => {
		await openEditOfAna();
		roleButton(en.role_reviewer).click();
		await pressSave();
		await expect.element(page.getByRole('dialog')).not.toBeInTheDocument();
		expect(calls()).toEqual(['GET /auth/users', 'PATCH /auth/users/4/role', 'GET /auth/users']);
		expect(requests[1].body).toEqual({ role: 'reviewer' });
	});

	it('sends only the status when only the status changed', async () => {
		await openEditOfAna();
		(dialog()!.querySelector('button.active-toggle') as HTMLButtonElement).click();
		await pressSave();
		await expect.element(page.getByRole('dialog')).not.toBeInTheDocument();
		expect(calls()).toEqual([
			'GET /auth/users',
			'PATCH /auth/users/4/active?is_active=false',
			'GET /auth/users'
		]);
	});

	it('sends the role, then the status, then reads the list', async () => {
		await openEditOfAna();
		roleButton(en.role_admin).click();
		(dialog()!.querySelector('button.active-toggle') as HTMLButtonElement).click();
		await pressSave();
		await expect.element(page.getByRole('dialog')).not.toBeInTheDocument();
		expect(calls()).toEqual([
			'GET /auth/users',
			'PATCH /auth/users/4/role',
			'PATCH /auth/users/4/active?is_active=false',
			'GET /auth/users'
		]);
	});

	it('stops at a refused role: no status, no list, the dialog open with the line', async () => {
		answer = (method, path) =>
			method === 'PATCH' && path.endsWith('/role') ? json({ detail: 'nope' }, 400) : null;
		await openEditOfAna();
		roleButton(en.role_admin).click();
		(dialog()!.querySelector('button.active-toggle') as HTMLButtonElement).click();
		await pressSave();
		await expect.element(page.getByText(en.users_err_save)).toBeVisible();
		expect(errorLines()).toEqual([en.users_err_save]);
		expect(calls()).toEqual(['GET /auth/users', 'PATCH /auth/users/4/role']);
	});

	it('keeps the dialog open after a refused status, the role already sent', async () => {
		answer = (method, path) =>
			method === 'PATCH' && path.endsWith('/active') ? json({ detail: 'nope' }, 400) : null;
		await openEditOfAna();
		roleButton(en.role_admin).click();
		(dialog()!.querySelector('button.active-toggle') as HTMLButtonElement).click();
		await pressSave();
		await expect.element(page.getByText(en.users_err_save)).toBeVisible();
		expect(calls()).toEqual([
			'GET /auth/users',
			'PATCH /auth/users/4/role',
			'PATCH /auth/users/4/active?is_active=false'
		]);
	});
});
