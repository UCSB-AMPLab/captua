// This suite pins where Tab and Shift+Tab move the focus inside a
// `trapFocus` dialog: around its own controls, out to the controls marked
// `data-always-reachable` outside it and back, from a focus that has left
// it, and in a dialog with no control of its own; and which presses the
// trap leaves to the browser.
//
// Version: 0.5.0
import { afterEach, describe, expect, it } from 'vitest';
import { trapFocus } from './dialog';

const cleanup: (() => void)[] = [];

afterEach(() => {
	while (cleanup.length) cleanup.pop()!();
});

function button(label: string, parent: HTMLElement = document.body, reachable = false) {
	const b = document.createElement('button');
	b.textContent = label;
	if (reachable) b.dataset.alwaysReachable = '';
	parent.append(b);
	cleanup.push(() => b.remove());
	return b;
}

function dialog(labels: string[]) {
	const node = document.createElement('div');
	node.tabIndex = -1;
	node.textContent = '';
	document.body.append(node);
	for (const label of labels) button(label, node);
	const trap = trapFocus(node);
	cleanup.push(() => {
		trap.destroy();
		node.remove();
	});
	return node;
}

function press(key: string, shiftKey = false) {
	const event = new KeyboardEvent('keydown', { key, shiftKey, bubbles: true, cancelable: true });
	(document.activeElement ?? document.body).dispatchEvent(event);
	return event;
}

const focused = () => document.activeElement;
const label = () => document.activeElement?.textContent;

function focusOn(text: string) {
	const el = [...document.querySelectorAll('button')].find((b) => b.textContent === text)!;
	el.focus();
}

describe('trapFocus, Tab among its own controls', () => {
	it('wraps from the last control to the first and back, and leaves the middle to the browser', () => {
		dialog(['a', 'b', 'c']);
		focusOn('c');
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(label()).toBe('a');
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(label()).toBe('c');
		focusOn('b');
		expect(press('Tab').defaultPrevented).toBe(false);
		expect(press('Tab', true).defaultPrevented).toBe(false);
		expect(label()).toBe('b');
	});

	it('takes Shift+Tab on the dialog itself to the last control', () => {
		const node = dialog(['a', 'b']);
		node.focus();
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(label()).toBe('b');
	});

	it('brings a focus that has left the dialog back to its first or last control', () => {
		dialog(['a', 'b']);
		button('outside');
		focusOn('outside');
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(label()).toBe('a');
		focusOn('outside');
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(label()).toBe('b');
	});

	it('ignores every key but Tab', () => {
		dialog(['a', 'b']);
		focusOn('b');
		expect(press('Enter').defaultPrevented).toBe(false);
		expect(press('ArrowDown').defaultPrevented).toBe(false);
		expect(label()).toBe('b');
	});
});

describe('trapFocus, Tab with controls always reachable outside it', () => {
	function setUp() {
		const node = dialog(['a', 'b']);
		button('r1', document.body, true);
		button('r2', document.body, true);
		// One inside the dialog is one of its own controls, not an extra stop.
		button('inner', node, true);
		return node;
	}

	it('goes from the last control to the first one outside, and through them back to the first', () => {
		setUp();
		focusOn('inner');
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(label()).toBe('r1');
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(label()).toBe('r2');
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(label()).toBe('a');
	});

	it('goes back with Shift+Tab from the first control to the last one outside, and through them', () => {
		setUp();
		focusOn('a');
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(label()).toBe('r2');
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(label()).toBe('r1');
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(label()).toBe('inner');
	});

	it('takes Shift+Tab on the dialog itself to the last control outside', () => {
		const node = setUp();
		node.focus();
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(label()).toBe('r2');
	});

	it('brings a focus elsewhere on the page to the first or last control of the dialog', () => {
		setUp();
		button('elsewhere');
		focusOn('elsewhere');
		press('Tab');
		expect(label()).toBe('a');
		focusOn('elsewhere');
		press('Tab', true);
		expect(label()).toBe('inner');
	});

	it('leaves the middle of the dialog to the browser', () => {
		setUp();
		focusOn('b');
		expect(press('Tab').defaultPrevented).toBe(false);
		expect(press('Tab', true).defaultPrevented).toBe(false);
	});

	it('leaves out a disabled control', () => {
		setUp();
		const r2 = [...document.querySelectorAll('button')].find((b) => b.textContent === 'r2')!;
		r2.disabled = true;
		focusOn('inner');
		press('Tab');
		expect(label()).toBe('r1');
		press('Tab');
		expect(label()).toBe('a');
	});
});

describe('trapFocus, a dialog with no control of its own', () => {
	it('moves Tab through the controls outside, then to the dialog', () => {
		const node = dialog([]);
		button('r1', document.body, true);
		button('r2', document.body, true);
		expect(focused()).toBe(node);
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(label()).toBe('r1');
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(label()).toBe('r2');
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(focused()).toBe(node);
	});

	it('moves Shift+Tab through the controls outside the other way, then to the dialog', () => {
		const node = dialog([]);
		button('r1', document.body, true);
		button('r2', document.body, true);
		expect(focused()).toBe(node);
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(label()).toBe('r2');
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(label()).toBe('r1');
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(focused()).toBe(node);
	});

	it('keeps the focus on the dialog when nothing outside is always reachable', () => {
		const node = dialog([]);
		expect(press('Tab').defaultPrevented).toBe(true);
		expect(focused()).toBe(node);
		expect(press('Tab', true).defaultPrevented).toBe(true);
		expect(focused()).toBe(node);
	});
});
