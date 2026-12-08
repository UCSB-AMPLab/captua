// The first-run wizard asks the backend directly at the unit's loopback
// address, port 8000, whether the request is local, and creates the first
// administrator there without a token. The address is formed only for a page
// opened as localhost or 127.0.0.1, and every failure of the direct status
// call counts as "not local". isFieldRefusal says which failed registrations
// leave no account behind.
//
// Version: 0.5.0
import { describe, expect, it, vi } from 'vitest';
import {
	directBackendBase,
	isLocalUnit,
	registerAtUnit,
	FirstRunError,
	FirstRunTimeout,
	REGISTER_TIMEOUT_MS,
	isFieldRefusal
} from './first-run';
import { BackendChangedError, hasBackendChanged } from './backend-version';
import {
	BACKEND_VERSION_HEADER,
	INTERFACE_VERSION,
	INTERFACE_VERSION_HEADER
} from './interface-version';

function json(body: unknown, status = 200) {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json' }
	});
}

describe('directBackendBase', () => {
	it('is port 8000 of localhost and of 127.0.0.1', () => {
		expect(directBackendBase('localhost')).toBe('http://localhost:8000');
		expect(directBackendBase('127.0.0.1')).toBe('http://127.0.0.1:8000');
	});

	it('is null for a LAN name or address', () => {
		expect(directBackendBase('captua.local')).toBeNull();
		expect(directBackendBase('192.168.1.20')).toBeNull();
		expect(directBackendBase('')).toBeNull();
	});
});

describe('isLocalUnit', () => {
	it('asks the direct status route without credentials and reads `local`', async () => {
		const fetchImpl = vi.fn(async () => json({ needs_setup: true, local: true }));
		expect(await isLocalUnit('http://localhost:8000', fetchImpl)).toBe(true);
		expect(fetchImpl).toHaveBeenCalledWith(
			'http://localhost:8000/auth/setup/status',
			expect.objectContaining({ credentials: 'omit' })
		);
	});

	it('is false for local false, a missing field, an error answer, a network failure and no base', async () => {
		expect(await isLocalUnit('http://localhost:8000', async () => json({ local: false }))).toBe(
			false
		);
		expect(await isLocalUnit('http://localhost:8000', async () => json({}))).toBe(false);
		expect(await isLocalUnit('http://localhost:8000', async () => json({ local: true }, 500))).toBe(
			false
		);
		expect(
			await isLocalUnit('http://localhost:8000', async () => {
				throw new TypeError('Failed to fetch');
			})
		).toBe(false);
		const never = vi.fn();
		expect(await isLocalUnit(null, never)).toBe(false);
		expect(never).not.toHaveBeenCalled();
	});

	it('is false when the direct call does not answer in time', async () => {
		const hanging = (_url: string, init?: RequestInit) =>
			new Promise<Response>((_resolve, reject) => {
				init?.signal?.addEventListener('abort', () => reject(new DOMException('x', 'AbortError')));
			});
		expect(await isLocalUnit('http://localhost:8000', hanging, 20)).toBe(false);
	});
});

describe('registerAtUnit', () => {
	const data = {
		username: 'primera',
		password: 'fake-pw8',
		email: null,
		default_language: 'en' as const
	};

	it('posts the account as JSON without credentials or a token, and returns the user', async () => {
		const user = { id: 1, username: 'primera', email: null, role: 'admin', is_active: true };
		const fetchImpl = vi.fn(async () => json(user));
		expect(await registerAtUnit('http://localhost:8000', data, fetchImpl)).toEqual(user);
		const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
		expect(url).toBe('http://localhost:8000/auth/register');
		expect(init.method).toBe('POST');
		expect(init.credentials).toBe('omit');
		expect(JSON.parse(init.body as string)).toEqual(data);
		expect(init.headers).toEqual({
			'Content-Type': 'application/json',
			[INTERFACE_VERSION_HEADER]: INTERFACE_VERSION
		});
	});

	it('throws a FirstRunError with the status and the detail of a refusal', async () => {
		const detail = { code: 'password_too_short', message: 'x', min_length: 8 };
		const error = await registerAtUnit<never>('http://localhost:8000', data, async () =>
			json({ detail }, 422)
		).catch((e) => e as FirstRunError);
		expect(error).toBeInstanceOf(FirstRunError);
		expect(error.status).toBe(422);
		expect(error.detail).toEqual(detail);

		const conflict = await registerAtUnit<never>('http://localhost:8000', data, async () =>
			json({ detail: 'Username or email already exists' }, 409)
		).catch((e) => e as FirstRunError);
		expect(conflict.status).toBe(409);
		expect(conflict.message).toBe('Username or email already exists');
	});

	it('ends a registration with no answer after its time, as a FirstRunTimeout', async () => {
		expect(REGISTER_TIMEOUT_MS).toBe(30_000);
		const hanging = (_url: string, init?: RequestInit) =>
			new Promise<Response>((_resolve, reject) => {
				init?.signal?.addEventListener('abort', () => reject(new DOMException('x', 'AbortError')));
			});
		const error = await registerAtUnit<never>('http://localhost:8000', data, hanging, 20).catch(
			(e) => e
		);
		expect(error).toBeInstanceOf(FirstRunTimeout);
	});

	it('ends a registration whose body never comes, as a FirstRunTimeout', async () => {
		const headersOnly = async (_url: string, init?: RequestInit) =>
			({
				ok: true,
				status: 200,
				headers: new Headers({ [BACKEND_VERSION_HEADER]: INTERFACE_VERSION }),
				json: () =>
					new Promise((_resolve, reject) =>
						init?.signal?.addEventListener('abort', () =>
							reject(new DOMException('x', 'AbortError'))
						)
					)
			}) as unknown as Response;
		const error = await registerAtUnit<never>('http://localhost:8000', data, headersOnly, 20).catch(
			(e) => e
		);
		expect(error).toBeInstanceOf(FirstRunTimeout);
	});
});

describe('registerAtUnit, the error of each refusal', () => {
	const data = {
		username: 'primera',
		password: 'fake-pw8',
		email: null,
		default_language: 'en' as const
	};
	const register = (fetchImpl: () => Promise<Response>) =>
		registerAtUnit<never>('http://localhost:8000', data, fetchImpl).catch((e) => e);

	it('takes the message of an object detail, or the detail written out when it has none', async () => {
		const withMessage = await register(async () => json({ detail: { message: 'Taken' } }, 409));
		expect(withMessage).toBeInstanceOf(FirstRunError);
		expect(withMessage.message).toBe('Taken');
		expect(withMessage.detail).toEqual({ message: 'Taken' });

		const bare = await register(async () => json({ detail: { code: 'x' } }, 422));
		expect(bare.message).toBe(JSON.stringify({ code: 'x' }));
		expect(bare.detail).toEqual({ code: 'x' });
	});

	it('keeps no detail for a text detail, and names the status when there is none', async () => {
		const text = await register(async () => json({ detail: 'Nope' }, 400));
		expect(text.message).toBe('Nope');
		expect(text.detail).toBeUndefined();

		const none = await register(async () => json({}, 500));
		expect(none).toBeInstanceOf(FirstRunError);
		expect(none.status).toBe(500);
		expect(none.message).toBe('HTTP 500');
		expect(none.detail).toBeUndefined();

		const notJson = await register(async () => new Response('oops', { status: 503 }));
		expect(notJson).toBeInstanceOf(FirstRunError);
		expect(notJson.message).toBe('HTTP 503');

		const nullBody = await register(async () => json(null, 502));
		expect(nullBody.message).toBe('HTTP 502');
	});

	it('returns a body that is not JSON as null, and passes a network failure on as it is', async () => {
		const ok = () =>
			new Response('ok', {
				status: 200,
				headers: { [BACKEND_VERSION_HEADER]: INTERFACE_VERSION }
			});
		expect(await register(async () => ok())).toBeNull();
		const down = new TypeError('Failed to fetch');
		expect(
			await register(async () => {
				throw down;
			})
		).toBe(down);
	});
});

describe('isFieldRefusal', () => {
	const refused = (status: number, message = 'x') => new FirstRunError(status, message);

	it('a 4xx about what was entered, or the token or set-up refused: the account was not made', () => {
		expect(isFieldRefusal(refused(400))).toBe(true);
		expect(isFieldRefusal(refused(409, 'Username already exists'))).toBe(true);
		expect(isFieldRefusal(refused(422))).toBe(true);
		expect(isFieldRefusal(refused(499))).toBe(true);
		expect(isFieldRefusal(refused(401, 'Invalid bootstrap token'))).toBe(true);
		expect(isFieldRefusal(refused(403, 'Setup is unavailable'))).toBe(true);
		// The token's refusal wins over any status, a 5xx included.
		expect(isFieldRefusal(refused(503, 'No BOOTSTRAP TOKEN configured'))).toBe(true);
		expect(isFieldRefusal({ status: 400, message: 'plain object' })).toBe(true);
	});

	it('a 401 or 403 that is not the token: an account now exists, so not a refusal', () => {
		expect(isFieldRefusal(refused(401, 'Not authenticated'))).toBe(false);
		expect(isFieldRefusal(refused(403, 'Forbidden'))).toBe(false);
	});

	it('a timeout, no status, a 3xx or a 5xx: uncertain', () => {
		expect(isFieldRefusal(new FirstRunTimeout())).toBe(false);
		expect(isFieldRefusal(new TypeError('Failed to fetch'))).toBe(false);
		expect(isFieldRefusal(null)).toBe(false);
		expect(isFieldRefusal({ status: '400' })).toBe(false);
		expect(isFieldRefusal(refused(399))).toBe(false);
		expect(isFieldRefusal(refused(500))).toBe(false);
	});
});

describe('registerAtUnit and the interface version', () => {
	it('sends the version of the interface that asks, as every write does', async () => {
		const fetchImpl = vi.fn(async () => json({ id: 1 }));

		await registerAtUnit(
			'http://localhost:8000',
			{ username: 'a', password: 'p', email: null, default_language: 'es' },
			fetchImpl
		);

		const init = (fetchImpl.mock.calls[0] as unknown as [string, RequestInit])[1];
		expect(new Headers(init.headers).get(INTERFACE_VERSION_HEADER)).toBe(INTERFACE_VERSION);
	});
});

describe('the first-run page and the release that answers', () => {
	function fromEarlierBackend(body: unknown) {
		const response = json(body);
		response.headers.delete(BACKEND_VERSION_HEADER);
		return response;
	}
	const account = {
		username: 'a',
		password: 'p',
		email: null,
		default_language: 'es' as const
	};

	it('uses no status answer of another release, and sends nothing more', async () => {
		const fetchImpl = vi.fn(async () => fromEarlierBackend({ needs_setup: true, local: true }));

		expect(await isLocalUnit('http://localhost:8000', fetchImpl)).toBe(false);
		expect(hasBackendChanged()).toBe(true);

		const error = await registerAtUnit('http://localhost:8000', account, fetchImpl).catch((e) => e);
		expect(error).toBeInstanceOf(BackendChangedError);
		expect(fetchImpl).toHaveBeenCalledTimes(1);
	});

	it('uses no registration answer of another release', async () => {
		const error = await registerAtUnit('http://localhost:8000', account, async () =>
			fromEarlierBackend({ id: 1 })
		).catch((e) => e);

		expect(error).toBeInstanceOf(BackendChangedError);
		expect(hasBackendChanged()).toBe(true);
	});
});
