// Collecting quick-scan pictures on the unit (NEH-354, slice 4): the message
// for each way a copy to a USB drive ends, the lines of a finished copy, the
// addresses another device opens, and the camera-kind refusal while a copy
// runs, in both languages.
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';
import { collectAddresses, usbCopyDoneLines, usbCopyFailureText } from './quick-scan';
import { kindRefusalText } from './camera-kind';
import { en } from './i18n/en';
import { es } from './i18n/es';

const DONE = {
	total: 3,
	folder: 'quick-scan_20261204-100000',
	error: null,
	unmounted: true,
	removed: 3,
	kept: null
};

describe('usbCopyFailureText', () => {
	it('words the codes whose meaning differs for quick-scan pictures in their own way', () => {
		for (const msgs of [en, es]) {
			expect(usbCopyFailureText('usb_read', msgs)).toBe(msgs.qs_usb_err_read);
			expect(usbCopyFailureText('usb_verify', msgs)).toBe(msgs.qs_usb_err_verify);
			expect(usbCopyFailureText('usb_unmount', msgs)).toBe(msgs.qs_usb_err_unmount);
			expect(usbCopyFailureText('usb_empty', msgs)).toBe(msgs.qs_usb_err_empty);
			expect(usbCopyFailureText('backend_restarting', msgs)).toBe(msgs.qs_usb_err_restarting);
			expect(usbCopyFailureText('quick_scan_removing', msgs)).toBe(msgs.qs_usb_err_being_removed);
			expect(usbCopyFailureText('usb_exists', msgs)).toBe(msgs.qs_usb_err_exists);
			expect(usbCopyFailureText('usb_full', msgs)).toBe(msgs.qs_usb_err_full);
			expect(usbCopyFailureText('usb_unverifiable', msgs)).toBe(msgs.qs_usb_err_unverifiable);
			expect(usbCopyFailureText('not_found', msgs)).toBe(msgs.qs_usb_err_removing);
			expect(usbCopyFailureText('quick_scan_usb_unit_only', msgs)).toBe(msgs.qs_usb_err_unit_only);
		}
	});

	it("keeps the drive's own messages of the testing volume's copy", () => {
		for (const msgs of [en, es]) {
			expect(usbCopyFailureText('usb_mount', msgs)).toBe(msgs.testing_usb_err_mount);
			expect(usbCopyFailureText('usb_copy_busy', msgs)).toBe(msgs.testing_usb_err_copy_busy);
			expect(usbCopyFailureText('usb_not_eligible', msgs)).toBe(msgs.testing_usb_err_not_eligible);
		}
	});

	it('names no code it does not know', () => {
		expect(usbCopyFailureText('something_else', en)).toBeNull();
		expect(usbCopyFailureText(null, en)).toBeNull();
	});
});

describe('usbCopyDoneLines', () => {
	it('says the pictures were copied, checked and removed, and that the drive can be pulled out', () => {
		expect(usbCopyDoneLines(DONE, en)).toEqual([
			en.qs_usb_done(3, DONE.folder),
			en.qs_usb_removed(3),
			en.testing_usb_safe
		]);
	});

	it('says nothing was removed when the session changed or a capture was running', () => {
		for (const kept of ['quick_scan_changed_during_copy', 'quick_scan_capture_running']) {
			expect(usbCopyDoneLines({ ...DONE, removed: null, kept }, es)).toEqual([
				es.qs_usb_done(3, DONE.folder),
				es.qs_usb_kept_changed,
				es.testing_usb_safe
			]);
		}
	});

	it('says the pictures stay after a removal that failed, and were gone after one already made', () => {
		expect(
			usbCopyDoneLines({ ...DONE, removed: null, kept: 'quick_scan_remove_failed' }, en)[1]
		).toBe(en.qs_usb_kept_other);
		expect(usbCopyDoneLines({ ...DONE, removed: null, kept: 'not_found' }, en)[1]).toBe(
			en.qs_usb_err_removing
		);
		expect(usbCopyDoneLines({ ...DONE, removed: null, kept: 'quick_scan_removing' }, es)[1]).toBe(
			es.qs_usb_err_being_removed
		);
	});
});

describe('collectAddresses', () => {
	it('gives the name with .local, then each IPv4 address of a connected interface', () => {
		expect(
			collectAddresses({
				hostname: 'captua-02',
				interfaces: [
					{ state: 'connected', ipv4: ['192.168.10.42/24', '169.254.3.1/16'] },
					{ state: 'connected', ipv4: ['10.1.2.3/8', '192.168.10.42/24'] },
					{ state: 'disconnected', ipv4: ['10.9.9.9/8'] },
					{ state: 'connected', ipv4: ['127.0.0.1/8', 'not-an-address'] }
				]
			})
		).toEqual(['http://captua-02.local', 'http://192.168.10.42', 'http://10.1.2.3']);
	});

	it('does not add .local twice and gives nothing for no status', () => {
		expect(collectAddresses({ hostname: 'captua.local', interfaces: [] })).toEqual([
			'http://captua.local'
		]);
		expect(collectAddresses(null)).toEqual([]);
		expect(collectAddresses({ hostname: '', interfaces: [] })).toEqual([]);
	});
});

describe("the user delete dialog's line about quick-scan pictures", () => {
	it('has singular forms for one picture and for one quick scan', () => {
		expect(es.users_delete_quick_scan(1, 1)).toContain('1 foto sin recoger, de 1 captura rápida');
		expect(es.users_delete_quick_scan(7, 1)).toContain('7 fotos sin recoger, de 1 captura rápida');
		expect(es.users_delete_quick_scan(7, 3)).toContain('de 3 capturas rápidas');
		expect(en.users_delete_quick_scan(1, 1)).toContain(
			'1 uncollected picture on the unit, from 1 quick scan.'
		);
		expect(en.users_delete_quick_scan(7, 3)).toContain(
			'7 uncollected pictures on the unit, from 3 quick scans.'
		);
	});
});

describe('the camera kind while a quick scan copy runs', () => {
	it('has a sentence of its own in both languages', () => {
		expect(kindRefusalText('usb_copy_running', en)).toBe(en.camera_kind_refused_usb_copy_running);
		expect(kindRefusalText('usb_copy_running', es)).toBe(es.camera_kind_refused_usb_copy_running);
	});
});

describe('collectAddresses, field by field', () => {
	it('trims the name, and reads no name and no interfaces as none', () => {
		expect(collectAddresses({ hostname: '  captua  ' })).toEqual(['http://captua.local']);
		expect(collectAddresses({ hostname: null })).toEqual([]);
		expect(collectAddresses({})).toEqual([]);
		expect(collectAddresses(undefined)).toEqual([]);
	});

	it('reads an interface without addresses as none, and an address without a prefix as it is', () => {
		expect(
			collectAddresses({
				interfaces: [
					{ state: 'connected' },
					{ ipv4: ['10.0.0.1/8'] },
					{ state: 'connected', ipv4: ['10.0.0.2', '1.2.3/8', '1.2.3.4.5/8'] }
				]
			})
		).toEqual(['http://10.0.0.2']);
	});
});
