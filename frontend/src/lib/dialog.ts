// Closing a modal dialog by Escape and by a click on its backdrop.
//
// Apply `dismissible` to the backdrop element. One listener on the window
// serves every open dialog and hands Escape only to the most recently opened
// one: with a listener per dialog, the dialog underneath would see the same
// keypress once the top one had gone, and close as well.
//
// The listener runs in the capture phase so that the dialog gets Escape
// before page-level handlers (the guided tour, the capture key), and it marks
// the event handled with preventDefault.
//
// Both helpers also register the dialog they are attached to (NEH-339):
// `openDialogCount` and the `dialogOpen` store say whether any dialog is open
// anywhere, so that something that opens by itself (the capture screen's
// focus check) can wait until none is, without a list of which ones to wait
// for. A dialog that uses both helpers counts once. `dialogsAbove` says
// how many were opened over a given one, so that a screen's capture key acts
// only while nothing covers it.
//
// Version: 0.5.0

import { writable, type Readable } from 'svelte/store';

export interface DismissOptions {
	/** Called on Escape or a click on the backdrop. */
	onDismiss: () => void;
	/**
	 * False while closing would lose something, such as a job in progress. A
	 * function decides for each Escape press: false leaves that press to the
	 * page (the Refocus dialog leaves it to an Escape capture key).
	 */
	escape?: boolean | ((event: KeyboardEvent) => boolean);
	/** False for dialogs that a stray tap outside should not close. */
	backdrop?: boolean;
}

interface Entry {
	node: HTMLElement;
	options: DismissOptions;
	/** When it opened, in the order of both stacks together. */
	order: number;
}

const open: Entry[] = [];
// Counts the dialogs opened by either helper, so that each one knows which
// opened after it (`dialogsAbove`).
let opened = 0;

function onKeydown(event: KeyboardEvent) {
	if (event.key !== 'Escape' || event.defaultPrevented) return;
	const top = open[open.length - 1];
	// A top dialog that refuses Escape keeps it from the dialogs underneath.
	if (!top) return;
	const escape = top.options.escape;
	if (escape === false || (typeof escape === 'function' && !escape(event))) return;
	event.preventDefault();
	top.options.onDismiss();
}

export function dismissible(node: HTMLElement, options: DismissOptions) {
	const entry: Entry = { node, options, order: ++opened };
	open.push(entry);
	if (open.length === 1) window.addEventListener('keydown', onKeydown, true);
	publish();

	// Only a click on the backdrop itself: clicks inside the card bubble up
	// to it too.
	function onClick(event: MouseEvent) {
		if (event.target !== node || entry.options.backdrop === false) return;
		entry.options.onDismiss();
	}
	node.addEventListener('click', onClick);

	return {
		update(next: DismissOptions) {
			entry.options = next;
		},
		destroy() {
			node.removeEventListener('click', onClick);
			const i = open.indexOf(entry);
			if (i !== -1) open.splice(i, 1);
			if (open.length === 0) window.removeEventListener('keydown', onKeydown, true);
			publish();
		}
	};
}

// Moves a dialog to <body>. A `position: fixed` dialog rendered inside a
// stacking context (an element with a z-index, a transform or a filter) is
// painted at that context's level, so the page around it can cover it.
// Moving an element drops the focus of a control inside it to <body>, and
// Svelte runs a card's `trapFocus` before its backdrop's `toBody`, so the
// control inside that had the focus gets it back once the node is moved
// (NEH-423).
export function toBody(node: HTMLElement) {
	const active = document.activeElement;
	const held = active instanceof HTMLElement && node.contains(active) ? active : null;
	document.body.appendChild(node);
	if (held && document.activeElement !== held) held.focus();
	return {
		destroy() {
			node.remove();
		}
	};
}

// Keeps the keyboard in a modal dialog, the way HandoverControls does with
// keepTabInButtons. Apply it to the card of every modal dialog. aria-modal tells
// assistive technology the rest is inert, but does not stop Tab leaving.
//
// On mount the focus moves into the dialog (NEH-433): to the enabled control
// marked `autofocus` or `data-autofocus` (a form's first field, say, rather
// than the Close button in its header), or else to the first enabled control,
// or else to the node, which then needs tabindex="-1". Svelte applies
// `autofocus` alone only when nothing else has the focus, so a dialog cannot
// rely on it. Tab and Shift+Tab wrap inside the dialog.
//
// On destroy the focus goes back to the opener, the control that had it
// when the dialog opened, with one rule for an opener that cannot take it:
// - the opener takes it at once when it is on the page and enabled;
// - otherwise the choice waits until the update that closed the dialog has
//   been applied (an opener disabled while its dialog was open may be enabled
//   again by it), and is made only while nothing else has the focus: the
//   opener if it can take the focus now, or else the control the dialog
//   names with `returnTo`, under the same conditions; with neither, the focus
//   stays where it is.
// `returnTo` is for a dialog whose opener disables itself before the dialog
// opens (the browser then moves the focus to the page body, so no opener is
// known) or is removed (a menu item, once the menu has closed).
// A dialog closed while one opened after it is still open moves no focus:
// the dialog on top keeps it. A dialog opened from inside it, whose opener
// goes with it, takes over its opener, and so does one opened after it while
// nothing had the focus (its control removed by the same update).
// With one dialog open over another (the camera check's details, viewer and
// Refocus dialog, NEH-339), only the most recently opened one handles Tab,
// as `dismissible` does with Escape; the one underneath takes it back once
// the top one has gone.
// Controls marked `data-always-reachable` (the Reload button of the banner
// for a unit that is not answering) stay in every trap's Tab order, before
// the dialog's first control: Tab from the dialog's last control goes to the
// first of them, Tab from the last of them goes to the dialog's first
// control, and Shift+Tab the other way round. Without such a control on the
// page the trap behaves exactly as before.
const ALWAYS_REACHABLE = '[data-always-reachable]';

/** The enabled controls on the page marked `data-always-reachable`, in page order. */
export function alwaysReachable(): HTMLElement[] {
	return [...document.querySelectorAll<HTMLElement>(ALWAYS_REACHABLE)].filter(
		(el) => el.isConnected && !(el as HTMLButtonElement).disabled
	);
}

const FOCUSABLE =
	'button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), a[href], [tabindex]:not([tabindex="-1"])';

export interface TrapOptions {
	/**
	 * The control that takes the focus back on close when the opener cannot
	 * (disabled, removed, or not known because it lost the focus before the
	 * dialog opened). Read when the dialog closes.
	 */
	returnTo?: () => HTMLElement | null | undefined;
}

const traps: HTMLElement[] = [];
const trapOrder = new Map<HTMLElement, number>();
// The opener of each open trap, which a trap closed under it can change.
const openers = new Map<HTMLElement, HTMLElement | null>();

const AUTOFOCUS = '[autofocus], [data-autofocus]';

// Whether a control can take the focus back.
function canTakeFocus(el: HTMLElement | null | undefined): el is HTMLElement {
	return !!el && el !== document.body && el.isConnected && !(el as HTMLButtonElement).disabled;
}

/**
 * Where Tab or Shift+Tab goes in a trap with no control of its own: Tab
 * through the controls always reachable outside it (`extra`), first to
 * last, then to the dialog itself; Shift+Tab through them last to first,
 * then to the dialog.
 */
function tabWithoutControls(
	node: HTMLElement,
	extra: HTMLElement[],
	active: Element | null,
	shift: boolean
) {
	const at = extra.indexOf(active as HTMLElement);
	if (shift) return (at === -1 ? extra[extra.length - 1] : extra[at - 1]) ?? node;
	return (at === -1 ? extra[0] : extra[at + 1]) ?? node;
}

/**
 * Where Tab or Shift+Tab goes from a control always reachable outside the
 * trap: to the next or previous one, and past the last or first to the
 * dialog's first or last control.
 */
function tabFromExtra(
	extra: HTMLElement[],
	at: number,
	list: HTMLElement[],
	shift: boolean
): HTMLElement {
	if (shift) return at > 0 ? extra[at - 1] : list[list.length - 1];
	return at < extra.length - 1 ? extra[at + 1] : list[0];
}

/**
 * Where Tab or Shift+Tab moves the focus in the top trap `node`, whose Tab
 * stops are `list`, with `extra` the controls always reachable outside it;
 * null leaves the key to the browser. From a control outside: the next or
 * previous one, or the dialog's first or last control. Past the dialog's
 * last control (or its first, or the dialog itself, with Shift): the first
 * (last) control outside, or, with none, the dialog's first (last) control.
 * A focus elsewhere on the page goes to the dialog's first (last) control.
 */
function tabTarget(
	node: HTMLElement,
	list: HTMLElement[],
	extra: HTMLElement[],
	active: Element | null,
	shift: boolean
): HTMLElement | null {
	if (list.length === 0) return tabWithoutControls(node, extra, active, shift);
	const first = list[0];
	const last = list[list.length - 1];
	const at = extra.indexOf(active as HTMLElement);
	if (at !== -1) return tabFromExtra(extra, at, list, shift);
	const outside = !node.contains(active);
	if (shift)
		return pastEdge(active === first || active === node, outside, extra[extra.length - 1], last);
	return pastEdge(active === last, outside, extra[0], first);
}

/**
 * Where a Tab at the dialog's edge (`atEdge`) or from outside it goes: from
 * the edge, to the control outside next in that direction (`extraStop`) when
 * there is one, otherwise round to the dialog's control at the other end
 * (`own`); from outside, to `own`. Null inside the dialog, away from its
 * edge.
 */
function pastEdge(
	atEdge: boolean,
	outside: boolean,
	extraStop: HTMLElement | undefined,
	own: HTMLElement
): HTMLElement | null {
	if (!atEdge && !outside) return null;
	return extraStop && !outside ? extraStop : own;
}

/**
 * Tab and Shift+Tab in a dialog that keeps the keyboard with a keydown
 * handler of its own on the window instead of `trapFocus`, and whose Tab
 * stops are its enabled buttons (HandoverControls, VolumeOffsiteActions).
 * The caller calls it only while its dialog is open; the focus moves as in
 * `trapFocus`, with the controls always reachable outside the card in the
 * Tab order. Keys other than Tab, and a Tab the browser can take, are left
 * alone.
 */
export function keepTabInButtons(event: KeyboardEvent, card: HTMLElement) {
	if (event.key !== 'Tab') return;
	const buttons = [...card.querySelectorAll<HTMLElement>('button:not(:disabled)')];
	const extra = alwaysReachable().filter((el) => !card.contains(el));
	const target = tabTarget(card, buttons, extra, document.activeElement, event.shiftKey);
	if (target === null) return;
	event.preventDefault();
	target.focus();
}

// A dialog opened from inside the closing `node`, or opened after it (its
// place in the order is `order`) while nothing had the focus, takes over
// its opener.
function handOverOpener(node: HTMLElement, opener: HTMLElement | null, order: number) {
	for (const [other, from] of openers) {
		const after = (trapOrder.get(other) ?? 0) > order;
		if (from ? node.contains(from) : after) openers.set(other, opener);
	}
}

export function trapFocus(node: HTMLElement, initial: TrapOptions = {}) {
	let options = initial;
	traps.push(node);
	trapOrder.set(node, ++opened);
	publish();
	const active = document.activeElement;
	openers.set(node, active instanceof HTMLElement && active !== document.body ? active : null);
	// The Tab stops: of a radio group, only the checked radio (or the first
	// when none is), as the browser does.
	const items = () =>
		[...node.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => {
			if (!(el instanceof HTMLInputElement) || el.type !== 'radio' || !el.name) return true;
			const group = [
				...node.querySelectorAll<HTMLInputElement>(
					`input[type="radio"][name="${CSS.escape(el.name)}"]`
				)
			];
			const checked = group.find((r) => r.checked);
			return checked ? el === checked : el === group[0];
		});

	const start = [...node.querySelectorAll<HTMLElement>(AUTOFOCUS)].find(
		(el) => !(el as HTMLButtonElement).disabled
	);
	(start ?? items()[0] ?? node).focus();

	function onKeydown(event: KeyboardEvent) {
		if (event.key !== 'Tab' || traps[traps.length - 1] !== node) return;
		const extra = alwaysReachable().filter((el) => !node.contains(el));
		const target = tabTarget(node, items(), extra, document.activeElement, event.shiftKey);
		if (target === null) return;
		event.preventDefault();
		target.focus();
	}
	// On the window, so that a focus that has escaped is brought back too.
	window.addEventListener('keydown', onKeydown, true);

	return {
		update(next: TrapOptions = {}) {
			options = next;
		},
		destroy() {
			window.removeEventListener('keydown', onKeydown, true);
			const opener = openers.get(node) ?? null;
			const order = trapOrder.get(node) ?? 0;
			const i = traps.lastIndexOf(node);
			const onTop = i === traps.length - 1;
			if (i !== -1) traps.splice(i, 1);
			if (!traps.includes(node)) {
				trapOrder.delete(node);
				openers.delete(node);
			}
			publish();
			handOverOpener(node, opener, order);
			if (!onTop) return;
			if (canTakeFocus(opener)) {
				opener.focus();
				return;
			}
			const returnTo = options.returnTo;
			// After the update that closed the dialog, and its follow-ups.
			setTimeout(() => {
				const now = document.activeElement;
				if (now && now !== document.body && now.isConnected) return;
				const target = canTakeFocus(opener) ? opener : returnTo?.();
				if (canTakeFocus(target)) target.focus();
			}, 0);
		}
	};
}

// ---------------------------------------------------------------------------
// The registry of open dialogs (NEH-339)
// ---------------------------------------------------------------------------
// Read from the two stacks above: every `dismissible` backdrop, and every
// `trapFocus` card that is not inside one of those backdrops (a card inside
// a backdrop is the same dialog).
interface OpenDialog {
	node: HTMLElement;
	order: number;
}

function openDialogs(): OpenDialog[] {
	return [
		...open.map((entry) => ({ node: entry.node, order: entry.order })),
		...traps
			.filter((card) => !open.some((entry) => entry.node.contains(card)))
			.map((card) => ({ node: card, order: trapOrder.get(card) ?? 0 }))
	];
}

function openDialogNodes(): HTMLElement[] {
	return openDialogs().map((dialog) => dialog.node);
}

/** How many dialogs are open now, nested ones included. */
export function openDialogCount(): number {
	return openDialogNodes().length;
}

/**
 * How many open dialogs lie outside the given elements: with a component's
 * own dialogs passed, the dialogs that are not its own.
 */
export function openDialogsOutside(own: readonly (Node | null | undefined)[]): number {
	return openDialogNodes().filter((dialog) => !own.some((mine) => mine?.contains(dialog))).length;
}

/**
 * How many open dialogs were opened after the dialog that holds `node` (the
 * innermost open dialog that is or contains it), wherever they sit in the
 * page: zero means that dialog is the top one. For a node in no open dialog,
 * every open dialog counts.
 *
 * A screen's capture key acts only while this is zero for the screen's own
 * dialog, as Escape and Tab go only to the top dialog: whatever is opened
 * over a screen has the keyboard, so no handler underneath can take a
 * capture while a dialog covers it.
 */
export function dialogsAbove(node: Node): number {
	const dialogs = openDialogs();
	const holders = dialogs.filter((dialog) => dialog.node.contains(node));
	if (holders.length === 0) return dialogs.length;
	const mine = Math.max(...holders.map((dialog) => dialog.order));
	return dialogs.filter((dialog) => dialog.order > mine).length;
}

const anyOpen = writable(false);

function publish() {
	anyOpen.set(openDialogCount() > 0);
}

/**
 * True while any dialog is open. A store, as in src/lib/stores, so that a
 * component reads it as `$dialogOpen` in `$derived` and `$effect`.
 */
export const dialogOpen: Readable<boolean> = { subscribe: anyOpen.subscribe };
