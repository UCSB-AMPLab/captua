<script lang="ts">
	// The grid settings of the capture screen's viewport (LiveViewport): the
	// grid and the framing guides, each on or off. LiveViewport opens it from
	// the floating controls and draws what it turns on; `gridBackdrop` tells
	// LiveViewport which open dialog is its own.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { dismissible, trapFocus } from '$lib/dialog';

	let {
		closeGridModal,
		showGrid = $bindable(),
		showGuides = $bindable(),
		gridBackdrop = $bindable()
	}: {
		closeGridModal: () => void;
		showGrid: boolean;
		showGuides: boolean;
		gridBackdrop: HTMLElement | null;
	} = $props();
</script>

<div
	class="modal-backdrop s-routes-live-preview-live-viewport"
	bind:this={gridBackdrop}
	use:dismissible={{ onDismiss: closeGridModal }}
>
	<div
		class="modal-card dialog-fit s-routes-live-preview-live-viewport"
		role="dialog"
		aria-modal="true"
		aria-labelledby="grid-modal-title"
		use:trapFocus
	>
		<h3 class="modal-title s-routes-live-preview-live-viewport" id="grid-modal-title">
			{$m.lv_grid_modal_title}
		</h3>
		<p class="modal-subtitle s-routes-live-preview-live-viewport">{$m.lv_grid_modal_subtitle}</p>
		<div class="modal-body s-routes-live-preview-live-viewport">
			<div class="modal-toggle-row s-routes-live-preview-live-viewport">
				<div class="s-routes-live-preview-live-viewport">
					<p class="modal-toggle-title s-routes-live-preview-live-viewport">{$m.lv_grid}</p>
					<p class="modal-toggle-sub s-routes-live-preview-live-viewport">{$m.lv_grid_desc}</p>
				</div>
				<button
					class="toggle-btn s-routes-live-preview-live-viewport"
					class:on={showGrid}
					onclick={() => (showGrid = !showGrid)}
					aria-label={$m.lv_grid}
					aria-pressed={showGrid}
				>
					<div class="toggle-thumb s-routes-live-preview-live-viewport" class:on={showGrid}></div>
				</button>
			</div>
			<div class="modal-toggle-row s-routes-live-preview-live-viewport">
				<div class="s-routes-live-preview-live-viewport">
					<p class="modal-toggle-title s-routes-live-preview-live-viewport">{$m.lv_guides}</p>
					<p class="modal-toggle-sub s-routes-live-preview-live-viewport">{$m.lv_guides_desc}</p>
				</div>
				<button
					class="toggle-btn s-routes-live-preview-live-viewport"
					class:on={showGuides}
					onclick={() => (showGuides = !showGuides)}
					aria-label={$m.lv_guides}
					aria-pressed={showGuides}
				>
					<div class="toggle-thumb s-routes-live-preview-live-viewport" class:on={showGuides}></div>
				</button>
			</div>
		</div>
		<div class="modal-actions s-routes-live-preview-live-viewport">
			<button class="modal-btn confirm s-routes-live-preview-live-viewport" onclick={closeGridModal}
				>{$m.common_close}</button
			>
		</div>
	</div>
</div>
