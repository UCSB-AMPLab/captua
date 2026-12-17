<script lang="ts">
	// The floating controls of the capture screen's viewport (LiveViewport):
	// collapse and expand, the viewport's zoom (in, out, fit), the grid
	// settings, and in double mode, before the roles are saved, the swap of
	// the two cameras. LiveViewport holds the zoom and the swap.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';

	let {
		boardH,
		compact = false,
		cameraMode,
		swapLocked,
		zoomIn,
		zoomOut,
		resetZoom,
		onGridSettings,
		swapped = $bindable()
	}: {
		boardH: number;
		compact?: boolean;
		cameraMode: 'single' | 'double';
		swapLocked: boolean;
		zoomIn: () => void;
		zoomOut: () => void;
		resetZoom: () => void;
		onGridSettings: () => void;
		swapped: boolean;
	} = $props();

	// The floating controls are one column while it fits under the panel's
	// top offset; on a shorter viewport (the unit's 800x480 leaves this one
	// about 268px) they fold into a grid filled column by column. The height
	// (`boardH`) is that of `.mat-board`, the panel's positioned parent, which
	// sits inside `.viewport-outer`'s padding; LiveViewport keeps it current
	// with Svelte's `bind:clientHeight` (a ResizeObserver). 0 means not yet
	// measured.
	const PANEL_TOP = 75; // keep in step with `.floating-controls { top }`
	const PANEL_FRAME = 14; // 2 x 6px padding + 2 x 1px border
	const BTN = 44; // --touch-target-min
	const BTN_GAP = 4;
	// Collapsible controls panel, open by default; collapsing it gives the feed
	// back the space the panel covers. The collapse button is always visible:
	// the Pi's touchscreen has no hover that could reveal it.
	let controlsOpen = $state(true);
	let panelButtons = $derived(!controlsOpen ? 1 : cameraMode === 'double' ? 7 : 6);
	let panelDividers = $derived(!controlsOpen ? 0 : cameraMode === 'double' ? 3 : 2);
	let panelOneColumnH = $derived(
		panelButtons * BTN + panelDividers + (panelButtons + panelDividers - 1) * BTN_GAP + PANEL_FRAME
	);
	let panelAvailH = $derived(boardH - PANEL_TOP);
	let panelOneColumn = $derived(boardH === 0 || panelOneColumnH <= panelAvailH);
	// Compact keeps a single scrollable column. Reserve enough room for
	// all six controls plus separators before adding decorative spacing.
	let dividers = $derived(
		compact ? boardH - 110 >= 6 * BTN + 3 * (1 + 2 * BTN_GAP) + PANEL_FRAME + 16 : panelOneColumn
	);
	let panelRows = $derived(
		Math.max(1, Math.floor((panelAvailH - PANEL_FRAME + BTN_GAP) / (BTN + BTN_GAP)))
	);
</script>

<div
	class="floating-controls s-routes-live-preview-live-viewport"
	class:collapsed={!controlsOpen}
	class:folded={!panelOneColumn}
	style={panelOneColumn ? undefined : `grid-template-rows: repeat(${panelRows}, ${BTN}px);`}
>
	<button
		class="float-btn float-btn-toggle s-routes-live-preview-live-viewport"
		onclick={() => (controlsOpen = !controlsOpen)}
		aria-expanded={controlsOpen}
		aria-label={controlsOpen ? $m.lv_controls_collapse : $m.lv_controls_expand}
		title={controlsOpen ? $m.lv_controls_collapse : $m.lv_controls_expand}
	>
		<svg
			class="s-routes-live-preview-live-viewport"
			width="22"
			height="22"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
			stroke-linecap="round"
			stroke-linejoin="round"
		>
			{#if controlsOpen}
				<path class="s-routes-live-preview-live-viewport" d="M9 18l6-6-6-6" />
			{:else}
				<path class="s-routes-live-preview-live-viewport" d="M15 18l-6-6 6-6" />
			{/if}
		</svg>
	</button>
	{#if controlsOpen}
		{#if dividers}<div class="float-divider s-routes-live-preview-live-viewport"></div>{/if}
		<button
			class="float-btn s-routes-live-preview-live-viewport"
			onclick={zoomIn}
			aria-label={$m.lv_zoom_in}
			title={$m.lv_zoom_in}
		>
			<svg
				class="s-routes-live-preview-live-viewport"
				width="22"
				height="22"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<circle class="s-routes-live-preview-live-viewport" cx="11" cy="11" r="8" /><line
					class="s-routes-live-preview-live-viewport"
					x1="21"
					y1="21"
					x2="16.65"
					y2="16.65"
				/>
				<line class="s-routes-live-preview-live-viewport" x1="11" y1="8" x2="11" y2="14" /><line
					class="s-routes-live-preview-live-viewport"
					x1="8"
					y1="11"
					x2="14"
					y2="11"
				/>
			</svg>
		</button>
		<button
			class="float-btn s-routes-live-preview-live-viewport"
			onclick={zoomOut}
			aria-label={$m.lv_zoom_out}
			title={$m.lv_zoom_out}
		>
			<svg
				class="s-routes-live-preview-live-viewport"
				width="22"
				height="22"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<circle class="s-routes-live-preview-live-viewport" cx="11" cy="11" r="8" /><line
					class="s-routes-live-preview-live-viewport"
					x1="21"
					y1="21"
					x2="16.65"
					y2="16.65"
				/>
				<line class="s-routes-live-preview-live-viewport" x1="8" y1="11" x2="14" y2="11" />
			</svg>
		</button>
		<button
			class="float-btn s-routes-live-preview-live-viewport"
			onclick={resetZoom}
			aria-label={$m.vol_fit_screen_aria}
			title={$m.vol_fit_screen_aria}
		>
			<svg
				class="s-routes-live-preview-live-viewport"
				width="22"
				height="22"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<path
					class="s-routes-live-preview-live-viewport"
					d="M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3"
				/>
			</svg>
		</button>
		{#if dividers}<div class="float-divider s-routes-live-preview-live-viewport"></div>{/if}
		<button
			class="float-btn s-routes-live-preview-live-viewport"
			onclick={onGridSettings}
			aria-label={$m.lv_grid_settings}
			title={$m.lv_grid_settings}
		>
			<svg
				class="s-routes-live-preview-live-viewport"
				width="22"
				height="22"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<rect class="s-routes-live-preview-live-viewport" x="3" y="3" width="7" height="7" /><rect
					class="s-routes-live-preview-live-viewport"
					x="14"
					y="3"
					width="7"
					height="7"
				/>
				<rect class="s-routes-live-preview-live-viewport" x="14" y="14" width="7" height="7" /><rect
					class="s-routes-live-preview-live-viewport"
					x="3"
					y="14"
					width="7"
					height="7"
				/>
			</svg>
		</button>
		{#if cameraMode === 'double' && !swapLocked}
			{#if dividers}<div class="float-divider s-routes-live-preview-live-viewport"></div>{/if}
			<button
				class="float-btn s-routes-live-preview-live-viewport"
				class:float-btn-active={swapped}
				onclick={() => (swapped = !swapped)}
				aria-label={$m.lv_swap_orientation}
				title={swapped ? $m.lv_orientation_swapped : $m.lv_orientation_normal}
			>
				<span
					class="material-symbols-outlined s-routes-live-preview-live-viewport"
					style="font-size:22px"
					aria-hidden="true">swap_horiz</span
				>
			</button>
		{/if}
	{/if}
</div>
