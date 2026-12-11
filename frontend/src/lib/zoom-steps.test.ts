// NEH-339: the stepped zoom of a CHDK camera (the PowerShot A2500), set from
// the camera check. Steps run from 0 to zoom_steps - 1; a failed request's
// detail is the backend's, in either of the two forms it sends. Each camera's
// step and count are read from the device list by index.
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';
import {
	clampStep,
	deviceSteps,
	stepRange,
	reportsDifferentSteps,
	zoomFailureDetail
} from './zoom-steps';

function failure(status: number, message: string, detail?: unknown) {
	return Object.assign(new Error(message), { status, detail });
}

describe('stepRange', () => {
	it('is the last valid step of the camera with fewer steps, or null when one is unknown', () => {
		expect(stepRange(64, 64)).toBe(63);
		expect(stepRange(64, 40)).toBe(39);
		expect(stepRange(64, null)).toBeNull();
		expect(stepRange(undefined, 64)).toBeNull();
		expect(stepRange(0, 64)).toBeNull();
	});
});

describe('clampStep', () => {
	it('keeps a step between 0 and the last one', () => {
		expect(clampStep(25, 63)).toBe(25);
		expect(clampStep(-1, 63)).toBe(0);
		expect(clampStep(64, 63)).toBe(63);
	});
});

describe('zoomFailureDetail', () => {
	it('is the string detail of a refusal', () => {
		expect(zoomFailureDetail(failure(502, 'The camera on usb:001,004 did not answer'))).toBe(
			'The camera on usb:001,004 did not answer'
		);
		expect(zoomFailureDetail(failure(422, 'zoom_step must be between 0 and 63'))).toBe(
			'zoom_step must be between 0 and 63'
		);
	});

	it("joins the messages of pydantic's list form", () => {
		const list = [
			{ type: 'int_type', loc: ['body', 'zoom_step'], msg: 'Input should be a valid integer' },
			{ type: 'missing', loc: ['body'], msg: 'Field required' }
		];
		expect(zoomFailureDetail(failure(422, JSON.stringify(list), list))).toBe(
			'Input should be a valid integer; Field required'
		);
	});

	it('is undefined for a failure with no answer from the backend', () => {
		expect(zoomFailureDetail(new TypeError('Failed to fetch'))).toBeUndefined();
		expect(zoomFailureDetail('nope')).toBeUndefined();
	});
});

describe('deviceSteps', () => {
	it('reads each camera by its index, whatever the order of the list', () => {
		expect(
			deviceSteps([
				{ index: 1, zoom_step: 3, zoom_steps: 64 },
				{ index: 0, zoom_step: 0, zoom_steps: 32 }
			])
		).toEqual({ steps: { 0: 0, 1: 3 }, counts: { 0: 32, 1: 64 } });
	});

	it('null for a camera not listed, or not reporting its zoom', () => {
		expect(deviceSteps([{ index: 0 }])).toEqual({
			steps: { 0: null, 1: null },
			counts: { 0: null, 1: null }
		});
		expect(deviceSteps([])).toEqual({ steps: { 0: null, 1: null }, counts: { 0: null, 1: null } });
		expect(deviceSteps([{ index: 2, zoom_step: 1, zoom_steps: 2 }]).steps).toEqual({
			0: null,
			1: null
		});
	});
});

describe('reportsDifferentSteps', () => {
	it('only when both are known and not equal', () => {
		expect(reportsDifferentSteps({ 0: 1, 1: 2 })).toBe(true);
		expect(reportsDifferentSteps({ 0: 0, 1: 0 })).toBe(false);
		expect(reportsDifferentSteps({ 0: 0, 1: null })).toBe(false);
		expect(reportsDifferentSteps({ 0: null, 1: null })).toBe(false);
	});
});
