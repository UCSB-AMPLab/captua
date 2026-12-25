<script lang="ts">
	// The guided tour overlay (NEH-95): it darkens the screen, leaves a hole
	// over the current step's control, and places a box beside it with the
	// text, the counter and the Back and Next buttons. It also mounts the
	// first-time dialog (TourInvite).
	//
	// The root layout mounts it once. It opens a screen's tour by itself when
	// that tour is due (tourDue, $lib/tour), and ends an open one when the
	// page changes.
	//
	// Three rules hold:
	// 1. The hole can be touched. The dark layer is a huge box-shadow on an
	//    element with pointer-events:none, not a covering background; if it
	//    covered the control, the operator could not do the step being
	//    explained.
	// 2. The box never leaves the screen and never covers the capture button
	//    (NEVER_COVERED), at 800x480 included.
	// 3. A step is shown only while its control is on the page; the counter
	//    counts those steps. With none there the tour shows nothing and waits.
	//
	// Version: 0.5.1

	import { onDestroy, tick } from 'svelte';
	import { page } from '$app/stores';
	import { m } from '$lib/i18n';
	import { authStore } from '$lib/stores/auth';
	import {
		NEVER_COVERED,
		currentTourSteps,
		markTourShown,
		tour,
		tourDue,
		tourKeys,
		tourPosition,
		tourScreenOf
	} from '$lib/tour';
	import { placeTourBox, type TourRect } from '$lib/tour-position';
	import TourInvite from './TourInvite.svelte';

	const BOX_W = 420;
	// On the unit's own screen (800x480) and other narrow ones.
	const BOX_W_NARROW = 360;
	const NARROW = 1000;
	const GAP = 12;

	let box = $state<HTMLDivElement | undefined>(undefined);

	// Rectangle of the highlighted control, in viewport coordinates.
	let rect = $state<TourRect | null>(null);
	// Rectangle of the capture button, which the box must not cover.
	let avoid = $state<TourRect | null>(null);
	// The targets of the open tour's steps that are on the page.
	let present = $state<string[]>([]);

	// A modal dialog (approve confirmation, export chooser, send for review)
	// sits below the tour's z-index, so with the veil on top the operator
	// could not answer it. While one is open the tour hides and waits; the
	// step resumes when the dialog closes.
	let modalOpen = $state(false);

	// The same for a panel the highlighted control opens in place: the Fisqua
	// line's details (VolumeFisquaLine) open below the line, at the left of
	// the volume's top bar, where every side the box could take is the
	// panel's or the screen's edge. Read from the control's own aria-expanded,
	// so the tour needs nothing from the component.
	let targetExpanded = $state(false);
	let paused = $derived(modalOpen || targetExpanded);

	// The catalogue is typed with literal keys; the steps build theirs at
	// runtime (tour_cameras_title…), so here it is read as a map.
	let textos = $derived($m as unknown as Record<string, string>);

	let steps = $derived($currentTourSteps.filter((s) => present.includes(s.target)));
	let index = $derived(tourPosition($currentTourSteps, steps, $tour.lesson));
	let lastIndex = $derived(steps.length - 1);
	let step = $derived(steps[index]);
	let keys = $derived(step ? tourKeys(step) : { title: '', body: '' });

	let innerW = $state(0);
	let innerH = $state(0);
	let boxH = $state(180);
	let boxW = $derived(Math.min(innerW < NARROW ? BOX_W_NARROW : BOX_W, innerW - 2 * GAP));

	let pos = $derived(
		placeTourBox(
			rect,
			step?.side ?? 'bottom',
			{ width: boxW, height: boxH },
			{ width: innerW, height: innerH },
			GAP,
			avoid
		)
	);

	// The highlight: 4px outside the control, and far enough from the screen's
	// edges for the whole outline to show.
	const EDGE = 6;
	let spot = $derived.by(() => {
		if (!rect) return { top: 0, left: 0, width: 0, height: 0 };
		const top = Math.max(EDGE, rect.top - 4);
		const left = Math.max(EDGE, rect.left - 4);
		return {
			top,
			left,
			width: Math.min(innerW - EDGE, rect.left + rect.width + 4) - left,
			height: Math.min(innerH - EDGE, rect.top + rect.height + 4) - top
		};
	});

	// Scroll a control into view once per step, not on every measurement:
	// repeating it would pull a list back each time the operator scrolls it.
	let scrolledTo: Element | null = null;

	function sameRect(a: TourRect | null, b: TourRect | null) {
		return (
			a === b ||
			(!!a &&
				!!b &&
				a.top === b.top &&
				a.left === b.left &&
				a.width === b.width &&
				a.height === b.height)
		);
	}

	// The step's control is open, or holds one that is (a menu, a disclosure).
	function isExpanded(el: HTMLElement): boolean {
		return (
			el.matches('[aria-expanded="true"]') || el.querySelector('[aria-expanded="true"]') !== null
		);
	}

	// A control inside a collapsed or hidden panel has no boxes.
	function visibleTarget(target: string): HTMLElement | null {
		const all = document.querySelectorAll<HTMLElement>(`[data-tour="${target}"]`);
		return [...all].find((el) => el.getClientRects().length > 0) ?? null;
	}

	function rectOf(el: HTMLElement | null): TourRect | null {
		if (!el) return null;
		const r = el.getBoundingClientRect();
		// The part of the control on the screen: the page list runs past it.
		const top = Math.max(0, r.top);
		const left = Math.max(0, r.left);
		return {
			top,
			left,
			width: Math.max(0, Math.min(innerWidth, r.right) - left),
			height: Math.max(0, Math.min(innerHeight, r.bottom) - top)
		};
	}

	function measure() {
		modalOpen = document.querySelector('[aria-modal="true"]') !== null;
		if (!$tour.active) {
			present = [];
			rect = null;
			targetExpanded = false;
			return;
		}
		const found = $currentTourSteps.map((s) => s.target).filter((t) => visibleTarget(t));
		// Assign only on change: the tour's own re-render is a DOM mutation too.
		if (found.join() !== present.join()) present = found;
		const el = step ? visibleTarget(step.target) : null;
		targetExpanded = !!el && isExpanded(el);
		if (el && scrolledTo !== el) {
			scrolledTo = el;
			el.scrollIntoView({ block: 'nearest', inline: 'nearest' });
		}
		const next = rectOf(el);
		if (!sameRect(rect, next)) rect = next;
		const button = rectOf(visibleTarget(NEVER_COVERED));
		if (!sameRect(avoid, button)) avoid = button;
	}

	let frame = 0;
	function schedule() {
		if (frame) return;
		frame = requestAnimationFrame(() => {
			frame = 0;
			measure();
		});
	}

	// A tour belongs to the page it was opened on: another page ends it, and
	// opens its own when that is due.
	let pathname = $derived($page.url.pathname);
	let volumeChosen = $derived($page.url.searchParams.has('volumeId'));
	let userId = $derived($authStore.user?.id ?? null);
	let openedOn: string | null = null;
	$effect(() => {
		const here = pathname;
		const screen = tourScreenOf(here);
		if ($tour.active) {
			if (openedOn === null) openedOn = here;
			if (openedOn === here) return;
			tour.stop();
		}
		openedOn = null;
		// The capture screen without a volume has no capture button to explain.
		if (!screen || screen === 'overview' || (screen === 'capture' && !volumeChosen)) return;
		if (tourDue(userId, screen)) tour.start(screen);
	});

	// Stored once the box is on the page, not when the tour starts: a dialog
	// can keep it waiting until the operator leaves.
	$effect(() => {
		if ($tour.active && step && !paused) markTourShown(userId, $tour.screen);
	});

	function back() {
		if (index > 0) tour.goTo(steps[index - 1].lesson);
	}

	function next() {
		if (index >= lastIndex) tour.stop();
		else tour.goTo(steps[index + 1].lesson);
	}

	// Measure again when the step, the route or the window size changes.
	$effect(() => {
		void [$tour.active, step, pathname, innerW, innerH];
		scrolledTo = null;
		tick().then(measure);
	});

	// The control of a step often appears after the tour opens: the page list
	// is read from the backend, and Send for review exists only once there are
	// captures. While the tour is open, watch the page and measure again
	// whenever it changes. Style attributes are left out because the tour
	// writes its own on each render.
	$effect(() => {
		if (!$tour.active) return;
		const observer = new MutationObserver(schedule);
		observer.observe(document.body, {
			childList: true,
			subtree: true,
			attributes: true,
			attributeFilter: ['class', 'hidden', 'aria-modal', 'aria-expanded', 'open', 'disabled']
		});
		// Panels slide open with a CSS transition; measure once it ends.
		document.addEventListener('transitionend', schedule, true);
		// Lists scroll inside their own panels, which window scroll never sees.
		document.addEventListener('scroll', schedule, { capture: true, passive: true });
		return () => {
			observer.disconnect();
			document.removeEventListener('transitionend', schedule, true);
			document.removeEventListener('scroll', schedule, true);
		};
	});

	// The box grows with the text of each step.
	$effect(() => {
		if (!box) return;
		const el = box;
		boxH = el.offsetHeight;
		const observer = new ResizeObserver(() => {
			boxH = el.offsetHeight;
		});
		observer.observe(el);
		return () => observer.disconnect();
	});

	onDestroy(() => {
		if (frame) cancelAnimationFrame(frame);
	});

	function onKey(event: KeyboardEvent) {
		// Keys belong to the open dialog or panel, not to the tour hidden behind it.
		if (!$tour.active || !step || paused) return;
		if (event.key === 'Escape') tour.stop();
		if (event.key === 'ArrowRight') next();
		if (event.key === 'ArrowLeft') back();
	}
</script>

<svelte:window bind:innerWidth={innerW} bind:innerHeight={innerH} onkeydown={onKey} />

{#if $tour.offeredTo !== null}
	<TourInvite />
{/if}

{#if $tour.active && step && rect && !paused}
	<!-- Highlight. pointer-events:none on purpose: the control underneath has
       to stay pressable while the tour is open. -->
	<div
		class="tour-spot s-guided-tour"
		style="top:{spot.top}px; left:{spot.left}px; width:{spot.width}px; height:{spot.height}px"
	></div>

	<div
		class="tour-box s-guided-tour"
		bind:this={box}
		style="left:{pos.left}px; top:{pos.top}px; width:{boxW}px"
		role="dialog"
		aria-modal="false"
		aria-label={$m.tour_aria}
	>
		<div class="tour-head s-guided-tour">
			<h3 class="s-guided-tour">{textos[keys.title]}</h3>
			<span class="tour-count s-guided-tour">{index + 1} / {steps.length}</span>
		</div>
		<p class="s-guided-tour">{textos[keys.body]}</p>

		<div class="tour-foot s-guided-tour">
			<button class="tour-skip s-guided-tour" onclick={() => tour.stop()}>{$m.tour_skip}</button>
			<div class="tour-nav s-guided-tour">
				{#if index > 0}
					<button class="btn btn-ghost s-guided-tour" onclick={back}>{$m.tour_prev}</button>
				{/if}
				<button class="btn btn-primary s-guided-tour" onclick={next}
					>{index === lastIndex ? $m.tour_finish : $m.tour_next}</button
				>
			</div>
		</div>
	</div>
{/if}
