// NEH-219: an unreachable backend must never count as a rejected session.
//
// Version: 0.5.0
import { describe, expect, it, vi } from 'vitest';
import {
	abortableSleep,
	classifySessionError,
	sessionRetryDelay,
	waitForSession
} from './session-check';

// Local stand-ins for api.ts's error classes, as in login-error.test.ts.
class AuthError extends Error {
	status: number;
	constructor(status: number, message: string) {
		super(message);
		this.name = 'AuthError';
		this.status = status;
	}
}

class ApiError extends Error {
	status?: number;
	constructor(message: string, status?: number) {
		super(message);
		this.name = 'ApiError';
		this.status = status;
	}
}

describe('classifySessionError', () => {
	it('treats a 401 as a rejected session', () => {
		expect(classifySessionError(new AuthError(401, 'Invalid or expired token'))).toBe('invalid');
	});

	it('treats a 403 as a rejected session', () => {
		expect(classifySessionError(new AuthError(403, 'Forbidden'))).toBe('invalid');
	});

	it('treats a failed fetch as an unavailable backend', () => {
		expect(classifySessionError(new TypeError('Failed to fetch'))).toBe('unavailable');
	});

	it.each([502, 503, 504, 500])('treats a %i as an unavailable backend', (status) => {
		expect(classifySessionError(new ApiError(`HTTP ${status}`, status))).toBe('unavailable');
	});

	it('treats an unknown throw as an unavailable backend', () => {
		expect(classifySessionError('boom')).toBe('unavailable');
	});
});

describe('sessionRetryDelay', () => {
	it('starts at 2 s and doubles up to a 10 s ceiling', () => {
		expect([0, 1, 2, 3, 4, 10].map(sessionRetryDelay)).toEqual([
			2000, 4000, 8000, 10000, 10000, 10000
		]);
	});
});

describe('waitForSession', () => {
	const user = { id: 1, username: 'operator1' };

	it('returns the user without waiting when the first check succeeds', async () => {
		const onWaiting = vi.fn();
		const sleep = vi.fn(async () => {});

		const outcome = await waitForSession(async () => user, { onWaiting, sleep });

		expect(outcome).toEqual({ kind: 'valid', user });
		expect(onWaiting).not.toHaveBeenCalled();
		expect(sleep).not.toHaveBeenCalled();
	});

	it('keeps retrying with backoff through 502s and network errors, then returns the user', async () => {
		const check = vi
			.fn<() => Promise<typeof user>>()
			.mockRejectedValueOnce(new TypeError('Failed to fetch'))
			.mockRejectedValueOnce(new ApiError('HTTP 502', 502))
			.mockRejectedValueOnce(new ApiError('HTTP 503', 503))
			.mockRejectedValueOnce(new ApiError('HTTP 504', 504))
			.mockRejectedValueOnce(new ApiError('HTTP 502', 502))
			.mockResolvedValueOnce(user);
		const onWaiting = vi.fn();
		const waits: number[] = [];
		const sleep = vi.fn(async (ms: number) => {
			waits.push(ms);
		});

		const outcome = await waitForSession(check, { onWaiting, sleep });

		expect(outcome).toEqual({ kind: 'valid', user });
		expect(check).toHaveBeenCalledTimes(6);
		expect(waits).toEqual([2000, 4000, 8000, 10000, 10000]);
		expect(onWaiting.mock.calls).toEqual([[true], [false]]);
	});

	it('stops at a 401 after a period of waiting', async () => {
		const check = vi
			.fn<() => Promise<typeof user>>()
			.mockRejectedValueOnce(new ApiError('HTTP 502', 502))
			.mockRejectedValueOnce(new AuthError(401, 'Invalid or expired token'));
		const onWaiting = vi.fn();

		const outcome = await waitForSession(check, { onWaiting, sleep: async () => {} });

		expect(outcome).toEqual({ kind: 'invalid' });
		expect(onWaiting.mock.calls).toEqual([[true], [false]]);
	});

	it('returns invalid on a 403 at once', async () => {
		const sleep = vi.fn(async () => {});
		const outcome = await waitForSession(
			async () => {
				throw new AuthError(403, 'Forbidden');
			},
			{ sleep }
		);
		expect(outcome).toEqual({ kind: 'invalid' });
		expect(sleep).not.toHaveBeenCalled();
	});

	it('stops retrying once aborted', async () => {
		const controller = new AbortController();
		const check = vi.fn(async () => {
			throw new ApiError('HTTP 502', 502);
		});
		const sleep = vi.fn(async () => {
			controller.abort();
		});

		const outcome = await waitForSession(check, { signal: controller.signal, sleep });

		expect(outcome).toEqual({ kind: 'cancelled' });
		expect(check).toHaveBeenCalledTimes(1);
	});
});

// The order of the checks, the waits between them and what ends the loop,
// with the default delay and sleep under fake timers.
describe('waitForSession, timing and cancellation', () => {
	const user = { id: 1, username: 'operator1' };

	it('asks at 0, 2, 6, 14, 24 and 34 s while the backend cannot be asked', async () => {
		vi.useFakeTimers();
		try {
			const asked: number[] = [];
			const start = Date.now();
			const check = vi.fn(async () => {
				asked.push(Date.now() - start);
				if (asked.length < 6) throw new ApiError('HTTP 502', 502);
				return user;
			});
			const done = waitForSession(check);
			await vi.advanceTimersByTimeAsync(34000);
			await expect(done).resolves.toEqual({ kind: 'valid', user });
			expect(asked).toEqual([0, 2000, 6000, 14000, 24000, 34000]);
			expect(vi.getTimerCount()).toBe(0);
		} finally {
			vi.useRealTimers();
		}
	});

	it('hands the delay the number of the retry and the sleep the signal', async () => {
		const { signal } = new AbortController();
		const delay = vi.fn((attempt: number) => 100 + attempt);
		const sleep = vi.fn(async () => {});
		const check = vi
			.fn<() => Promise<typeof user>>()
			.mockRejectedValueOnce(new TypeError('Failed to fetch'))
			.mockRejectedValueOnce(new TypeError('Failed to fetch'))
			.mockResolvedValueOnce(user);
		const outcome = await waitForSession(check, { signal, delay, sleep });
		expect(outcome).toEqual({ kind: 'valid', user });
		expect(delay.mock.calls).toEqual([[0], [1]]);
		expect(sleep.mock.calls).toEqual([
			[100, signal],
			[101, signal]
		]);
	});

	it('asks nothing on a signal that is already aborted', async () => {
		const controller = new AbortController();
		controller.abort();
		const check = vi.fn(async () => user);
		const onWaiting = vi.fn();
		const outcome = await waitForSession(check, { signal: controller.signal, onWaiting });
		expect(outcome).toEqual({ kind: 'cancelled' });
		expect(check).not.toHaveBeenCalled();
		expect(onWaiting).not.toHaveBeenCalled();
	});

	it('is cancelled when the signal aborts during a check that then succeeds', async () => {
		const controller = new AbortController();
		const onWaiting = vi.fn();
		const check = vi
			.fn<() => Promise<typeof user>>()
			.mockRejectedValueOnce(new ApiError('HTTP 502', 502))
			.mockImplementationOnce(async () => {
				controller.abort();
				return user;
			});
		const outcome = await waitForSession(check, {
			signal: controller.signal,
			onWaiting,
			sleep: async () => {}
		});
		expect(outcome).toEqual({ kind: 'cancelled' });
		// The waiting is not reported over.
		expect(onWaiting.mock.calls).toEqual([[true]]);
	});

	it('is cancelled, not invalid, when the signal aborts during a check that is refused', async () => {
		const controller = new AbortController();
		const onWaiting = vi.fn();
		const sleep = vi.fn(async () => {});
		const check = vi.fn(async () => {
			controller.abort();
			throw new AuthError(401, 'Invalid or expired token');
		});
		const outcome = await waitForSession(check, { signal: controller.signal, onWaiting, sleep });
		expect(outcome).toEqual({ kind: 'cancelled' });
		expect(onWaiting).not.toHaveBeenCalled();
		expect(sleep).not.toHaveBeenCalled();
	});

	it('reports no waiting for a 401 at once', async () => {
		const onWaiting = vi.fn();
		const outcome = await waitForSession(
			async () => {
				throw new AuthError(401, 'Invalid or expired token');
			},
			{ onWaiting }
		);
		expect(outcome).toEqual({ kind: 'invalid' });
		expect(onWaiting).not.toHaveBeenCalled();
	});

	it('works without an onWaiting callback', async () => {
		const check = vi
			.fn<() => Promise<typeof user>>()
			.mockRejectedValueOnce(new ApiError('HTTP 502', 502))
			.mockRejectedValueOnce(new AuthError(403, 'Forbidden'));
		await expect(waitForSession(check, { sleep: async () => {} })).resolves.toEqual({
			kind: 'invalid'
		});
	});
});

// A signal whose abort listeners can be counted.
function countingSignal() {
	const controller = new AbortController();
	const signal = controller.signal;
	const live = new Set<EventListenerOrEventListenerObject>();
	const add = signal.addEventListener.bind(signal);
	const remove = signal.removeEventListener.bind(signal);
	signal.addEventListener = ((
		type: string,
		listener: EventListenerOrEventListenerObject,
		options?: AddEventListenerOptions | boolean
	) => {
		if (type === 'abort') live.add(listener);
		add(type, listener, options);
	}) as AbortSignal['addEventListener'];
	signal.removeEventListener = ((
		type: string,
		listener: EventListenerOrEventListenerObject,
		options?: EventListenerOptions | boolean
	) => {
		if (type === 'abort') live.delete(listener);
		remove(type, listener, options);
	}) as AbortSignal['removeEventListener'];
	return { controller, signal, live };
}

describe('abortableSleep', () => {
	it('leaves no abort listener on the signal after many retries', async () => {
		vi.useFakeTimers();
		try {
			const { signal, live } = countingSignal();
			let calls = 0;
			const check = async () => {
				calls++;
				if (calls <= 50) throw new ApiError('HTTP 502', 502);
				return { id: 1 };
			};

			const done = waitForSession(check, { signal, delay: () => 10 });
			await vi.advanceTimersByTimeAsync(50 * 10 + 10);
			const outcome = await done;

			expect(outcome).toEqual({ kind: 'valid', user: { id: 1 } });
			expect(calls).toBe(51);
			expect(live.size).toBe(0);
		} finally {
			vi.useRealTimers();
		}
	});

	it('resolves early when the signal is aborted, and clears its timer', async () => {
		vi.useFakeTimers();
		try {
			const { controller, signal } = countingSignal();
			const resolved = vi.fn();
			abortableSleep(10000, signal).then(resolved);

			controller.abort();
			await vi.advanceTimersByTimeAsync(0);

			expect(resolved).toHaveBeenCalled();
			expect(vi.getTimerCount()).toBe(0);
		} finally {
			vi.useRealTimers();
		}
	});

	it('resolves at once on a signal that is already aborted', async () => {
		const controller = new AbortController();
		controller.abort();
		await expect(abortableSleep(10000, controller.signal)).resolves.toBeUndefined();
	});
});
