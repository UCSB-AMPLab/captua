// Where Tab and Shift+Tab move the focus in a dialog that keeps the keyboard
// with a handler of its own on the window, whose Tab stops are its enabled
// buttons (HandoverControls, VolumeOffsiteActions). Used by tests only.
//
// buttonDialogTabCases(open) defines the cases inside the caller's describe
// block. `open` mounts the component, opens a dialog with two enabled
// buttons and returns the card and those buttons. The cases cover the wrap
// at either end, the dialog itself, a focus that has left the dialog, the
// controls marked `data-always-reachable` outside it, a disabled one of
// them, keys other than Tab, and the presses left to the browser.
//
// Version: 0.5.0

import { afterEach, expect, it } from 'vitest';

export interface OpenButtonDialog {
	card: HTMLElement;
	first: HTMLElement;
	last: HTMLElement;
}

const added: HTMLElement[] = [];

/** A button on the page outside the dialog; `reachable` marks it data-always-reachable. */
export function outsideButton(label: string, reachable = false, disabled = false) {
	const b = document.createElement('button');
	b.textContent = label;
	b.disabled = disabled;
	if (reachable) b.dataset.alwaysReachable = '';
	document.body.append(b);
	added.push(b);
	return b;
}

/** Presses a key on the element that has the focus, as the browser sends it. */
export function press(key: string, shiftKey = false) {
	const event = new KeyboardEvent('keydown', { key, shiftKey, bubbles: true, cancelable: true });
	(document.activeElement ?? document.body).dispatchEvent(event);
	return event;
}

export function buttonDialogTabCases(open: () => Promise<OpenButtonDialog>) {
	afterEach(() => {
		while (added.length) added.pop()!.remove();
	});

	it('Tab wraps from the last button to the first and Shift+Tab back; the other presses are left to the browser', async () => {
		const { first, last } = await open();
		last.focus();
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(first);
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(last);
		expect(press('Tab', true).defaultPrevented).toBe(false);
		expect(document.activeElement).toBe(last);
		first.focus();
		expect(press('Tab').defaultPrevented).toBe(false);
		expect(document.activeElement).toBe(first);
	});

	it('Shift+Tab on the dialog itself goes to the last button', async () => {
		const { card, last } = await open();
		card.focus();
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(last);
	});

	it('a focus that has left the dialog comes back to its first or last button', async () => {
		const { first, last } = await open();
		const elsewhere = outsideButton('elsewhere');
		elsewhere.focus();
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(first);
		elsewhere.focus();
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(last);
	});

	it('ignores every key but Tab', async () => {
		const { last } = await open();
		last.focus();
		expect(press('ArrowDown').defaultPrevented).toBe(false);
		expect(press('Enter').defaultPrevented).toBe(false);
		expect(document.activeElement).toBe(last);
	});

	it('takes the controls always reachable outside it into the Tab order, before the first button', async () => {
		const { card, first, last } = await open();
		const r1 = outsideButton('r1', true);
		outsideButton('off', true, true);
		const r2 = outsideButton('r2', true);
		const plain = outsideButton('plain');
		last.focus();
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(r1);
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(r2);
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(first);
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(r2);
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(r1);
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(last);
		card.focus();
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(r2);
		plain.focus();
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(first);
		plain.focus();
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(last);
	});
}
