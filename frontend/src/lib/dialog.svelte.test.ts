// `dismissible`: Escape goes to the most recently opened dialog only, a
// dialog can refuse it while closing would lose something, and only a click
// on the backdrop itself counts. `toBody`: a dialog moved to <body> leaves
// the focus on the control inside it that had it. `trapFocus`: where the
// focus goes when a dialog opens and when it closes.
//
// Version: 0.5.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import { get } from 'svelte/store';
import {
	dialogOpen,
	dialogsAbove,
	dismissible,
	openDialogCount,
	openDialogsOutside,
	toBody,
	trapFocus,
	type DismissOptions
} from './dialog';

const opened: { destroy: () => void }[] = [];

function openDialog(options: Partial<DismissOptions> = {}) {
	const backdrop = document.createElement('div');
	const card = document.createElement('div');
	backdrop.append(card);
	document.body.append(backdrop);
	const onDismiss = vi.fn();
	const action = dismissible(backdrop, { onDismiss, ...options });
	const handle = {
		backdrop,
		card,
		onDismiss,
		update: (next: Partial<DismissOptions>) => action.update({ onDismiss, ...next }),
		destroy: () => {
			action.destroy();
			backdrop.remove();
		}
	};
	opened.push(handle);
	return handle;
}

function pressEscape() {
	const event = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
	document.body.dispatchEvent(event);
	return event;
}

afterEach(() => {
	while (opened.length) opened.pop()!.destroy();
});

describe('dismissible', () => {
	it('gives Escape to the top dialog only, and marks it handled', () => {
		const lower = openDialog();
		const upper = openDialog();
		const event = pressEscape();
		expect(upper.onDismiss).toHaveBeenCalledTimes(1);
		expect(lower.onDismiss).not.toHaveBeenCalled();
		expect(event.defaultPrevented).toBe(true);
	});

	it('gives Escape to the dialog underneath once the top one is gone', () => {
		const lower = openDialog();
		const upper = openDialog();
		upper.destroy();
		pressEscape();
		expect(lower.onDismiss).toHaveBeenCalledTimes(1);
	});

	it('lets a dialog refuse Escape without passing it to the one underneath', () => {
		const lower = openDialog();
		const upper = openDialog({ escape: false });
		const event = pressEscape();
		expect(upper.onDismiss).not.toHaveBeenCalled();
		expect(lower.onDismiss).not.toHaveBeenCalled();
		expect(event.defaultPrevented).toBe(false);

		upper.update({ escape: true });
		pressEscape();
		expect(upper.onDismiss).toHaveBeenCalledTimes(1);
	});

	it('ignores an Escape that something else has already handled, and other keys', () => {
		const dialog = openDialog();
		const handled = new KeyboardEvent('keydown', {
			key: 'Escape',
			bubbles: true,
			cancelable: true
		});
		handled.preventDefault();
		document.body.dispatchEvent(handled);
		document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		expect(dialog.onDismiss).not.toHaveBeenCalled();
	});

	it('closes on a click on the backdrop, not on one inside the card', () => {
		const dialog = openDialog();
		dialog.card.click();
		expect(dialog.onDismiss).not.toHaveBeenCalled();
		dialog.backdrop.click();
		expect(dialog.onDismiss).toHaveBeenCalledTimes(1);
	});

	it('keeps the backdrop inert when asked to', () => {
		const dialog = openDialog({ backdrop: false });
		dialog.backdrop.click();
		expect(dialog.onDismiss).not.toHaveBeenCalled();
	});
});

// NEH-339: the camera check is a dialog that opens others over it (the
// details, the full-size viewer, the Refocus dialog). Tab belongs to the top
// one only; the one underneath gets it back once the top one has gone.
describe('trapFocus, one dialog over another', () => {
	function card(labels: string[]) {
		const node = document.createElement('div');
		node.tabIndex = -1;
		for (const label of labels) {
			const b = document.createElement('button');
			b.textContent = label;
			node.append(b);
		}
		document.body.append(node);
		return node;
	}
	const pressTab = (shiftKey = false) => {
		const event = new KeyboardEvent('keydown', {
			key: 'Tab',
			shiftKey,
			bubbles: true,
			cancelable: true
		});
		document.activeElement?.dispatchEvent(event);
		return event;
	};
	const focused = () => document.activeElement?.textContent;

	it('moves Tab inside the top dialog only, without the one underneath pulling it back', () => {
		const lower = card(['a', 'b']);
		const lowerTrap = trapFocus(lower);
		const upper = card(['x', 'y', 'z']);
		const upperTrap = trapFocus(upper);
		expect(focused()).toBe('x');
		// The middle of the upper dialog: the browser moves the focus.
		(upper.children[1] as HTMLElement).focus();
		const middle = pressTab();
		expect(middle.defaultPrevented).toBe(false);
		expect(focused()).toBe('y');
		// The last one wraps to the first of the upper dialog.
		(upper.children[2] as HTMLElement).focus();
		pressTab();
		expect(focused()).toBe('x');
		pressTab(true);
		expect(focused()).toBe('z');

		upperTrap.destroy();
		upper.remove();
		(lower.children[1] as HTMLElement).focus();
		pressTab();
		expect(focused()).toBe('a');
		lowerTrap.destroy();
		lower.remove();
	});
});

// NEH-339: Escape refused key by key. The Refocus dialog leaves to the capture
// key a press that matches it, modifiers included, and closes on any other
// Escape.
describe('dismissible, Escape decided per key press', () => {
	it('asks the predicate for each Escape; a refusal keeps it from the dialog underneath', () => {
		const lower = openDialog();
		const escape = vi.fn((event: KeyboardEvent) => !event.ctrlKey);
		const upper = openDialog({ escape });
		const ctrl = new KeyboardEvent('keydown', {
			key: 'Escape',
			ctrlKey: true,
			bubbles: true,
			cancelable: true
		});
		document.body.dispatchEvent(ctrl);
		expect(escape).toHaveBeenCalledWith(ctrl);
		expect(upper.onDismiss).not.toHaveBeenCalled();
		expect(lower.onDismiss).not.toHaveBeenCalled();
		expect(ctrl.defaultPrevented).toBe(false);

		const plain = pressEscape();
		expect(upper.onDismiss).toHaveBeenCalledTimes(1);
		expect(lower.onDismiss).not.toHaveBeenCalled();
		expect(plain.defaultPrevented).toBe(true);
	});

	it('does not ask the predicate about other keys', () => {
		const escape = vi.fn(() => true);
		openDialog({ escape });
		document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		expect(escape).not.toHaveBeenCalled();
	});
});

// NEH-339: the registry of open dialogs. Both helpers register the dialog
// they are attached to, so the capture screen can wait until none is open
// without listing them.
describe('the open-dialog registry', () => {
	function trapped(withBackdrop: boolean) {
		const backdrop = document.createElement('div');
		const card = document.createElement('div');
		card.tabIndex = -1;
		card.append(document.createElement('button'));
		backdrop.append(card);
		document.body.append(backdrop);
		const trap = trapFocus(card);
		const dismiss = withBackdrop ? dismissible(backdrop, { onDismiss: () => {} }) : null;
		return {
			backdrop,
			destroy() {
				dismiss?.destroy();
				trap.destroy();
				backdrop.remove();
			}
		};
	}

	it('counts a dialog when its action mounts and stops when it is destroyed', () => {
		expect(openDialogCount()).toBe(0);
		const dialog = openDialog();
		expect(openDialogCount()).toBe(1);
		dialog.destroy();
		opened.pop();
		expect(openDialogCount()).toBe(0);
	});

	it('counts nested dialogs one by one, down to none', () => {
		const lower = openDialog();
		const upper = openDialog();
		const third = trapped(false);
		expect(openDialogCount()).toBe(3);
		third.destroy();
		expect(openDialogCount()).toBe(2);
		upper.destroy();
		expect(openDialogCount()).toBe(1);
		lower.destroy();
		expect(openDialogCount()).toBe(0);
		opened.length = 0;
	});

	it('counts once a dialog that uses both helpers, in either order of destruction', () => {
		const one = trapped(true);
		expect(openDialogCount()).toBe(1);
		one.destroy();
		expect(openDialogCount()).toBe(0);
		const two = trapped(true);
		expect(openDialogCount()).toBe(1);
		two.destroy();
		expect(openDialogCount()).toBe(0);
	});

	it('publishes "any dialog open" to subscribers as dialogs open and close', () => {
		const seen: boolean[] = [];
		const stop = dialogOpen.subscribe((value) => seen.push(value));
		expect(get(dialogOpen)).toBe(false);
		const lower = openDialog();
		const upper = trapped(true);
		expect(get(dialogOpen)).toBe(true);
		upper.destroy();
		expect(get(dialogOpen)).toBe(true);
		lower.destroy();
		opened.length = 0;
		expect(get(dialogOpen)).toBe(false);
		stop();
		expect(seen).toEqual([false, true, false]);
	});

	it("counts the dialogs outside the given elements: those that are not the caller's own", () => {
		const mine = openDialog();
		expect(openDialogsOutside([mine.backdrop])).toBe(0);
		const other = trapped(true);
		expect(openDialogsOutside([mine.backdrop])).toBe(1);
		expect(openDialogsOutside([mine.backdrop, other.backdrop])).toBe(0);
		expect(openDialogsOutside([null, undefined])).toBe(2);
		other.destroy();
	});

	it('counts the dialogs opened above a given one, wherever they sit in the page, and none below it', () => {
		const lower = openDialog();
		const mine = trapped(true);
		expect(dialogsAbove(mine.backdrop)).toBe(0);
		// An element inside a dialog belongs to that dialog.
		expect(dialogsAbove(mine.backdrop.firstElementChild as HTMLElement)).toBe(0);
		expect(dialogsAbove(lower.backdrop)).toBe(1);
		// A dialog opened later is above, whether it is a sibling in <body> ...
		const sibling = trapped(false);
		expect(dialogsAbove(mine.backdrop)).toBe(1);
		// ... or nested inside this one.
		const nestedBackdrop = document.createElement('div');
		mine.backdrop.firstElementChild!.append(nestedBackdrop);
		const nested = dismissible(nestedBackdrop, { onDismiss: () => {} });
		expect(dialogsAbove(mine.backdrop)).toBe(2);
		expect(dialogsAbove(nestedBackdrop)).toBe(0);
		nested.destroy();
		sibling.destroy();
		expect(dialogsAbove(mine.backdrop)).toBe(0);
		mine.destroy();
		// An element in no open dialog has every open dialog above it.
		expect(dialogsAbove(document.body)).toBe(1);
	});
});

describe('toBody (NEH-423)', () => {
	it('moves the node to <body> and leaves the focus on the control inside that had it', () => {
		const host = document.createElement('div');
		const backdrop = document.createElement('div');
		const input = document.createElement('input');
		backdrop.append(input);
		host.append(backdrop);
		document.body.append(host);
		input.focus();
		expect(document.activeElement).toBe(input);

		const moved = toBody(backdrop);
		expect(backdrop.parentElement).toBe(document.body);
		expect(document.activeElement).toBe(input);

		moved.destroy();
		host.remove();
	});
});

// NEH-433: every modal dialog takes the focus when it opens and gives it back
// on close. The focus goes to the control marked to start with (`autofocus`
// or `data-autofocus`), or else to the first control. On close it goes back
// to the opener once the update that closed the dialog has been applied; an
// opener that is disabled then, or gone, gives way to the control the dialog
// names (`returnTo`), and with neither the focus stays where it is. A dialog
// closed under another one moves no focus, and a dialog opened from inside
// it returns the focus to that dialog's opener.
describe('trapFocus: the focus on opening and on closing (NEH-433)', () => {
	const made: HTMLElement[] = [];
	function el<K extends keyof HTMLElementTagNameMap>(tag: K, text = '') {
		const node = document.createElement(tag);
		node.textContent = text;
		document.body.append(node);
		made.push(node);
		return node;
	}
	function card(...children: HTMLElement[]) {
		const node = el('div');
		node.tabIndex = -1;
		node.append(...children);
		return node;
	}
	const button = (text: string) => {
		const b = document.createElement('button');
		b.textContent = text;
		return b;
	};
	const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
	afterEach(() => {
		while (made.length) made.pop()!.remove();
	});

	it('starts on the control marked autofocus rather than the first one', () => {
		const close = button('close');
		const field = document.createElement('input');
		field.autofocus = true;
		const node = card(close, field);
		const trap = trapFocus(node);
		expect(document.activeElement).toBe(field);
		trap.destroy();
	});

	it('starts on the control marked data-autofocus', () => {
		const close = button('close');
		const cancel = button('cancel');
		cancel.dataset.autofocus = '';
		const node = card(close, cancel);
		const trap = trapFocus(node);
		expect(document.activeElement).toBe(cancel);
		trap.destroy();
	});

	it('gives the focus back to an opener re-enabled by the update that closed the dialog', async () => {
		const opener = el('button', 'save');
		opener.focus();
		const node = card(button('ok'));
		const trap = trapFocus(node);
		opener.disabled = true;
		trap.destroy();
		node.remove();
		// The same update enables it again, after the dialog's teardown.
		opener.disabled = false;
		await settle();
		expect(document.activeElement).toBe(opener);
	});

	it('gives the focus to the named control when the opener had lost it before the dialog opened', async () => {
		const save = el('button', 'save');
		save.focus();
		save.disabled = true;
		save.blur();
		const node = card(button('ok'));
		const trap = trapFocus(node, { returnTo: () => save });
		save.disabled = false;
		trap.destroy();
		node.remove();
		await settle();
		expect(document.activeElement).toBe(save);
	});

	it('gives the focus to the named control when the opener is gone', async () => {
		const trigger = el('button', 'menu');
		const item = el('button', 'power');
		item.focus();
		const node = card(button('cancel'));
		const trap = trapFocus(node, { returnTo: () => trigger });
		item.remove();
		trap.destroy();
		node.remove();
		await settle();
		expect(document.activeElement).toBe(trigger);
	});

	it('leaves the focus where it is with no usable opener and no named control', async () => {
		const item = el('button', 'power');
		item.focus();
		const node = card(button('cancel'));
		const trap = trapFocus(node);
		item.remove();
		trap.destroy();
		node.remove();
		await settle();
		expect(document.activeElement).toBe(document.body);
	});

	it('moves no focus when a dialog closes under another, and hands its opener to the one opened from it', async () => {
		const exportButton = el('button', 'export');
		exportButton.focus();
		const item = button('blocker');
		const list = card(item, button('close'));
		const listTrap = trapFocus(list);
		item.focus();
		// The item closes the list and opens the viewer, in one update.
		const viewer = card(button('viewer close'));
		const viewerTrap = trapFocus(viewer);
		listTrap.destroy();
		list.remove();
		await settle();
		expect(viewer.contains(document.activeElement)).toBe(true);

		viewerTrap.destroy();
		viewer.remove();
		await settle();
		expect(document.activeElement).toBe(exportButton);
	});

	it('hands its opener to a dialog opened over it while nothing had the focus', async () => {
		const exportButton = el('button', 'export');
		exportButton.focus();
		const confirm = button('delete');
		const viewer = card(confirm);
		const viewerTrap = trapFocus(viewer);
		confirm.focus();
		// The confirmation goes, then the failure notice opens and the viewer closes.
		confirm.remove();
		const notice = card(button('close'));
		const noticeTrap = trapFocus(notice);
		viewerTrap.destroy();
		viewer.remove();
		await settle();
		expect(notice.contains(document.activeElement)).toBe(true);

		noticeTrap.destroy();
		notice.remove();
		await settle();
		expect(document.activeElement).toBe(exportButton);
	});
});
