// Linking the unit to a Fisqua workspace by a code (NEH-345): the pure
// helpers of the Settings card. The answer of GET /system/pairing is read
// field by field, so nothing else the backend sends reaches the page; the
// code is grouped three and three; refusals are read as codes; the poll
// runs every interval while the page is visible and stops once the page has
// been hidden for long.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
	groupCode,
	pairingErrorCode,
	pairingFinalText,
	pairingOutcomeText,
	pairingPanel,
	pairingRefusalText,
	pollPairing,
	readPairingStatus,
	PAIRING_HIDDEN_STOP_MS,
	PAIRING_POLL_MS
} from './fisqua-pairing';
import { es as m } from './i18n/es';
import { en } from './i18n/en';

const ANSWER = {
	state: 'showing',
	reason: null,
	trouble: null,
	deviceId: 'k3m9qz7a',
	deviceIdError: null,
	unitName: 'Sala 2',
	code: 'ABCDEF',
	expiresInSeconds: 290,
	renewalSecondsLeft: 540,
	environment: 'production',
	currentTenant: null,
	linked: { configured: false, tenant: null, environment: null },
	eligible: { ok: true, reason: null },
	retryAfterSeconds: null,
	result: null,
	restartRequired: false,
	lastOutcome: null
};

describe('readPairingStatus', () => {
	it('keeps the fields of the contract', () => {
		expect(readPairingStatus(ANSWER)).toEqual(ANSWER);
	});

	it('drops any other field, secrets included', () => {
		const s = readPairingStatus({
			...ANSWER,
			collectSecret: 'cs-1',
			secret: 's-1',
			token: 't-1',
			apiKey: 'k-1',
			linked: { ...ANSWER.linked, token: 't-2' },
			result: {
				tenant: 'archivo-x',
				environment: 'production',
				at: '2026-11-13T10:00:00Z',
				by: 'admin1',
				secret: 's-2'
			}
		});
		expect(JSON.stringify(s)).not.toMatch(/secret|token|apiKey|cs-1|s-1|t-1|t-2|k-1|s-2/i);
		expect(s?.result).toEqual({
			tenant: 'archivo-x',
			environment: 'production',
			at: '2026-11-13T10:00:00Z',
			by: 'admin1'
		});
	});

	it('reads a missing or malformed field as null rather than failing', () => {
		const s = readPairingStatus({ state: 'idle' });
		expect(s?.state).toBe('idle');
		expect(s?.code).toBeNull();
		expect(s?.linked).toEqual({ configured: false, tenant: null, environment: null });
		expect(s?.eligible).toEqual({ ok: true, reason: null });
		expect(s?.renewalSecondsLeft).toBeNull();
		expect(s?.trouble).toBeNull();
		expect(s?.deviceIdError).toBeNull();
	});

	it('keeps restartRequired and lastOutcome, and reads them as false and null when absent', () => {
		const s = readPairingStatus({
			...ANSWER,
			state: 'idle',
			restartRequired: true,
			lastOutcome: 'apply_unverified'
		});
		expect([s?.restartRequired, s?.lastOutcome]).toEqual([true, 'apply_unverified']);
		const bare = readPairingStatus({ state: 'idle' });
		expect([bare?.restartRequired, bare?.lastOutcome]).toEqual([false, null]);
	});

	it('keeps the reason, the trouble and the device id error', () => {
		const s = readPairingStatus({
			...ANSWER,
			state: 'not_eligible',
			reason: 'offsite_held',
			trouble: 'busy',
			deviceIdError: 'invalid'
		});
		expect([s?.reason, s?.trouble, s?.deviceIdError]).toEqual(['offsite_held', 'busy', 'invalid']);
	});

	it('is null for an answer without a state', () => {
		expect(readPairingStatus(null)).toBeNull();
		expect(readPairingStatus({ code: 'ABCDEF' })).toBeNull();
		expect(readPairingStatus('showing')).toBeNull();
	});
});

describe('groupCode', () => {
	it('groups six characters three and three', () => {
		expect(groupCode('ABCDEF')).toBe('ABC-DEF');
		expect(groupCode('abc-def')).toBe('ABC-DEF');
		expect(groupCode(' abc def ')).toBe('ABC-DEF');
	});

	it('leaves any other length as it is, in capitals', () => {
		expect(groupCode('ABCDE')).toBe('ABCDE');
	});
});

describe('pairingErrorCode', () => {
	it('reads detail.code, whatever the status', () => {
		expect(
			pairingErrorCode({ status: 409, detail: { code: 'offsite_held', message: 'English' } })
		).toBe('offsite_held');
		expect(
			pairingErrorCode({ status: 422, detail: { code: 'unit_name', message: 'English' } })
		).toBe('unit_name');
	});

	it('is null for any other body', () => {
		expect(
			pairingErrorCode({
				status: 409,
				detail: { message: 'x', problems: [{ code: 'rclone_missing' }] }
			})
		).toBeNull();
		expect(
			pairingErrorCode({ status: 422, detail: [{ loc: ['body', 'unitName'], msg: 'too long' }] })
		).toBeNull();
		expect(pairingErrorCode({ status: 500 })).toBeNull();
		expect(pairingErrorCode({ status: 409, detail: 'string' })).toBeNull();
		expect(pairingErrorCode(new Error('x'))).toBeNull();
		expect(pairingErrorCode(null)).toBeNull();
	});
});

describe('pairingPanel', () => {
	it.each([
		['idle', 'form'],
		['cancelled', 'form'],
		['ended', 'form'],
		['requesting', 'requesting'],
		['showing', 'code'],
		['applying', 'applying'],
		['restarting', 'restarting'],
		['restart_needed', 'restart_needed'],
		['lapsed', 'renew'],
		['lost_answer', 'renew'],
		['unknown', 'renew'],
		['cannot_pair', 'final'],
		['wrong_environment', 'final'],
		['other_workspace', 'final'],
		['bad_payload', 'final'],
		['not_eligible', 'final'],
		['apply_failed', 'final'],
		['apply_unverified', 'final'],
		['settings_overridden', 'final'],
		['script_missing', 'final'],
		['script_too_old', 'final'],
		['error', 'final'],
		['a_state_from_a_newer_backend', 'final']
	])('%s → %s', (state, panel) => {
		expect(pairingPanel(state)).toBe(panel);
	});
});

class FakeDocument extends EventTarget {
	visibilityState: 'visible' | 'hidden' = 'visible';
	hide() {
		this.visibilityState = 'hidden';
		this.dispatchEvent(new Event('visibilitychange'));
	}
	show() {
		this.visibilityState = 'visible';
		this.dispatchEvent(new Event('visibilitychange'));
	}
}

describe('pollPairing', () => {
	beforeEach(() => vi.useFakeTimers());
	afterEach(() => vi.useRealTimers());

	it('polls every 2 s by default and the hidden limit is longer than the backend heartbeat', () => {
		expect(PAIRING_POLL_MS).toBe(2000);
		expect(PAIRING_HIDDEN_STOP_MS).toBeGreaterThan(30_000);
	});

	it('reads at once, then every interval after the last read ends', async () => {
		const read = vi.fn().mockResolvedValue(undefined);
		const doc = new FakeDocument();
		const stop = pollPairing({ read, intervalMs: 100, hiddenStopMs: 1000, doc });
		await vi.advanceTimersByTimeAsync(0);
		expect(read).toHaveBeenCalledTimes(1);
		await vi.advanceTimersByTimeAsync(99);
		expect(read).toHaveBeenCalledTimes(1);
		await vi.advanceTimersByTimeAsync(1);
		expect(read).toHaveBeenCalledTimes(2);
		await vi.advanceTimersByTimeAsync(300);
		expect(read).toHaveBeenCalledTimes(5);
		stop();
	});

	it('keeps polling after a failed read', async () => {
		const read = vi.fn().mockRejectedValue(new Error('down'));
		const stop = pollPairing({
			read,
			intervalMs: 100,
			hiddenStopMs: 1000,
			doc: new FakeDocument()
		});
		await vi.advanceTimersByTimeAsync(250);
		expect(read).toHaveBeenCalledTimes(3);
		stop();
	});

	it('stops when stopped, and aborts the read in flight', async () => {
		let signal: AbortSignal | undefined;
		const read = vi.fn((s: AbortSignal) => {
			signal = s;
			return new Promise<void>(() => {});
		});
		const doc = new FakeDocument();
		const stop = pollPairing({ read, intervalMs: 100, hiddenStopMs: 1000, doc });
		await vi.advanceTimersByTimeAsync(0);
		stop();
		expect(signal?.aborted).toBe(true);
		await vi.advanceTimersByTimeAsync(10_000);
		expect(read).toHaveBeenCalledTimes(1);
	});

	it('gives up on a read that does not answer in time and polls again', async () => {
		const read = vi.fn(() => new Promise<void>(() => {}));
		const stop = pollPairing({
			read,
			intervalMs: 100,
			hiddenStopMs: 100_000,
			timeoutMs: 500,
			doc: new FakeDocument()
		});
		await vi.advanceTimersByTimeAsync(0);
		expect(read).toHaveBeenCalledTimes(1);
		await vi.advanceTimersByTimeAsync(600);
		expect(read).toHaveBeenCalledTimes(2);
		stop();
	});

	it('keeps polling while the page is hidden briefly', async () => {
		const read = vi.fn().mockResolvedValue(undefined);
		const doc = new FakeDocument();
		const stop = pollPairing({ read, intervalMs: 100, hiddenStopMs: 1000, doc });
		await vi.advanceTimersByTimeAsync(0);
		doc.hide();
		await vi.advanceTimersByTimeAsync(500);
		expect(read).toHaveBeenCalledTimes(6);
		stop();
	});

	it('stops once the page has been hidden for long, and reads again when it is shown', async () => {
		const read = vi.fn().mockResolvedValue(undefined);
		const doc = new FakeDocument();
		const stop = pollPairing({ read, intervalMs: 100, hiddenStopMs: 1000, doc });
		await vi.advanceTimersByTimeAsync(0);
		doc.hide();
		await vi.advanceTimersByTimeAsync(1000);
		const atStop = read.mock.calls.length;
		await vi.advanceTimersByTimeAsync(5000);
		expect(read).toHaveBeenCalledTimes(atStop);
		doc.show();
		await vi.advanceTimersByTimeAsync(0);
		expect(read).toHaveBeenCalledTimes(atStop + 1);
		await vi.advanceTimersByTimeAsync(100);
		expect(read).toHaveBeenCalledTimes(atStop + 2);
		stop();
	});

	it('removes its listener when stopped', async () => {
		const read = vi.fn().mockResolvedValue(undefined);
		const doc = new FakeDocument();
		const remove = vi.spyOn(doc, 'removeEventListener');
		const stop = pollPairing({ read, intervalMs: 100, hiddenStopMs: 1000, doc });
		stop();
		expect(remove).toHaveBeenCalledWith('visibilitychange', expect.any(Function));
	});
});

describe('pairingRefusalText for the device id codes', () => {
	it('gives the three device id codes the one device id line', () => {
		for (const code of ['device_id_missing', 'device_id_invalid', 'device_id_unreadable']) {
			expect(pairingRefusalText(code, m)).toBe(m.fisqua_link_device_id_invalid);
		}
	});
});

describe('pairingRefusalText for an offsite settings save in progress (NEH-341)', () => {
	it('says that offsite settings are being saved, in both languages, not the generic line', () => {
		for (const msgs of [m, en]) {
			const text = pairingRefusalText('offsite_save_running', msgs);
			expect(text).toBe(msgs.fisqua_link_offsite_save_running);
			expect(text).not.toBe(msgs.fisqua_link_generic);
		}
	});
});

describe('pairingRefusalText, pairingFinalText and pairingOutcomeText, line by line', () => {
	const status = (over: Partial<typeof ANSWER> & Record<string, unknown>) =>
		({ ...ANSWER, ...over }) as Parameters<typeof pairingFinalText>[0];

	it('gives each refusal code its own line, and the generic line to any other', () => {
		const lines: [string | null, string][] = [
			['unit_name', m.fisqua_link_name_invalid],
			['mode_not_eligible', m.fisqua_link_not_eligible],
			['offsite_held', m.fisqua_link_held],
			['rclone_missing', m.fisqua_link_rclone_missing],
			['busy_capturing', m.fisqua_link_busy_capturing],
			['device_id_invalid', m.fisqua_link_device_id_invalid],
			['script_too_old', m.fisqua_link_script_too_old],
			['script_missing', m.fisqua_link_script_missing],
			['restart_required', m.fisqua_link_restart_required],
			['offsite_job_running', m.fisqua_link_offsite_job_running],
			['offsite_save_running', m.fisqua_link_offsite_save_running],
			['device_id_missing', m.fisqua_link_device_id_invalid],
			['device_id_unreadable', m.fisqua_link_device_id_invalid],
			['other', m.fisqua_link_generic],
			['toString', m.fisqua_link_generic],
			[null, m.fisqua_link_generic]
		];
		for (const [code, line] of lines) expect(pairingRefusalText(code, m)).toBe(line);
	});

	it('gives each final state its own line, and the generic line to any other', () => {
		const lines: [string, string][] = [
			['lapsed', m.fisqua_link_lapsed],
			['lost_answer', m.fisqua_link_lost],
			['unknown', m.fisqua_link_unknown],
			['script_missing', m.fisqua_link_script_missing],
			['script_too_old', m.fisqua_link_script_too_old],
			['cannot_pair', m.fisqua_link_cannot_pair],
			['wrong_environment', m.fisqua_link_wrong_env],
			['bad_payload', m.fisqua_link_bad_payload],
			['apply_unverified', m.fisqua_link_unverified],
			['settings_overridden', m.fisqua_link_overridden],
			['error', m.fisqua_link_generic],
			['showing', m.fisqua_link_generic],
			['toString', m.fisqua_link_generic]
		];
		for (const [state, line] of lines) expect(pairingFinalText(status({ state }), m)).toBe(line);
	});

	it('words not_eligible by its reason', () => {
		expect(pairingFinalText(status({ state: 'not_eligible', reason: 'offsite_held' }), m)).toBe(
			m.fisqua_link_held
		);
		expect(pairingFinalText(status({ state: 'not_eligible', reason: null }), m)).toBe(
			m.fisqua_link_generic
		);
	});

	it('names the linked workspace for other_workspace, else the current one', () => {
		const linked = { configured: true, tenant: 'otro', environment: 'production' };
		expect(
			pairingFinalText(status({ state: 'other_workspace', linked, currentTenant: 'este' }), m)
		).toBe(m.fisqua_link_other_workspace('otro'));
		expect(
			pairingFinalText(
				status({
					state: 'other_workspace',
					linked: { ...linked, tenant: null },
					currentTenant: 'este'
				}),
				m
			)
		).toBe(m.fisqua_link_other_workspace('este'));
	});

	it('words apply_failed by its reason', () => {
		const lines: [string | null, string][] = [
			['uploads_still_running', m.fisqua_link_uploads_still_running],
			['offsite_jobs_still_running', m.fisqua_link_offsite_jobs_still_running],
			['prepare_failed', m.fisqua_link_prepare_failed],
			['shutting_down', m.fisqua_link_shutting_down],
			['other', m.fisqua_link_failed],
			[null, m.fisqua_link_failed]
		];
		for (const [reason, line] of lines)
			expect(pairingFinalText(status({ state: 'apply_failed', reason }), m)).toBe(line);
	});

	it('names how the last session ended, with its reason only while it is that outcome', () => {
		expect(pairingOutcomeText(status({ lastOutcome: null }), m)).toBeNull();
		expect(pairingOutcomeText(status({ lastOutcome: 'cancelled' }), m)).toBeNull();
		expect(pairingOutcomeText(status({ lastOutcome: 'ended' }), m)).toBeNull();
		expect(pairingOutcomeText(status({ lastOutcome: 'restart_needed' }), m)).toBe(
			m.fisqua_link_last_outcome(m.fisqua_link_restart_manual)
		);
		expect(
			pairingOutcomeText(
				status({ state: 'apply_failed', reason: 'prepare_failed', lastOutcome: 'apply_failed' }),
				m
			)
		).toBe(m.fisqua_link_last_outcome(m.fisqua_link_prepare_failed));
		expect(
			pairingOutcomeText(
				status({ state: 'idle', reason: 'prepare_failed', lastOutcome: 'apply_failed' }),
				m
			)
		).toBe(m.fisqua_link_last_outcome(m.fisqua_link_failed));
	});
});
