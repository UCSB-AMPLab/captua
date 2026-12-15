<script lang="ts">
	// The left sidebar's Edit panel (LeftSidebar.svelte): rotation, and the
	// brightness, contrast and saturation preview sliders, each with a button
	// that sets it back to 0. The adjustments are bound to LeftSidebar, whose
	// parent owns them; they apply as a CSS filter on the image on screen and
	// do not modify the file. The elements keep LeftSidebar's scope class.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';

	let {
		brightness = $bindable(0),
		contrast = $bindable(0),
		saturation = $bindable(0),
		onRotateLeft,
		onRotateRight
	}: {
		// Preview adjustments, -100 to 100.
		brightness?: number;
		contrast?: number;
		saturation?: number;
		onRotateLeft: () => void;
		onRotateRight: () => void;
	} = $props();
</script>

<div class="panel-section s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar">
	<div class="preview-card s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar">
		<h3 class="panel-title s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar">
			{$m.vol_tab_edit}
		</h3>

		<div
			class="control-group s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
		>
			<label
				class="control-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				>{$m.vol_rotate}</label
			>
			<div class="rotate-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar">
				<button
					class="rotate-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					onclick={onRotateLeft}
				>
					<svg
						class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						width="16"
						height="16"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<path
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							d="M2.5 2v6h6M2.66 15.57a10 10 0 1 0 .57-8.38"
						/>
					</svg>
					<span class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>{$m.vol_rotate_left}</span
					>
				</button>
				<button
					class="rotate-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					onclick={onRotateRight}
				>
					<svg
						class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						width="16"
						height="16"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<path
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							d="M21.5 2v6h-6M21.34 15.57a10 10 0 1 1-.57-8.38"
						/>
					</svg>
					<span class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>{$m.vol_rotate_right}</span
					>
				</button>
			</div>
		</div>

		<!-- Brightness -->
		<div class="slider-group s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar">
			<div
				class="slider-header s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			>
				<div
					class="slider-label-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				>
					<svg
						class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						width="16"
						height="16"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<circle
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							cx="12"
							cy="12"
							r="5"
						/><line
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							x1="12"
							y1="1"
							x2="12"
							y2="3"
						/><line
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							x1="12"
							y1="21"
							x2="12"
							y2="23"
						/>
						<line
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							x1="4.22"
							y1="4.22"
							x2="5.64"
							y2="5.64"
						/><line
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							x1="18.36"
							y1="18.36"
							x2="19.78"
							y2="19.78"
						/>
						<line
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							x1="1"
							y1="12"
							x2="3"
							y2="12"
						/><line
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							x1="21"
							y1="12"
							x2="23"
							y2="12"
						/>
						<line
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							x1="4.22"
							y1="19.78"
							x2="5.64"
							y2="18.36"
						/><line
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							x1="18.36"
							y1="5.64"
							x2="19.78"
							y2="4.22"
						/>
					</svg>
					<span class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>{$m.vol_brightness}</span
					>
				</div>
				<button
					class="slider-val s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					class:is-set={brightness !== 0}
					disabled={brightness === 0}
					onclick={() => (brightness = 0)}
					title={$m.vol_slider_reset}
					aria-label={$m.vol_slider_reset}>{brightness > 0 ? `+${brightness}` : brightness}</button
				>
			</div>
			<!-- The track gradient fills up to the current value -->
			<input
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				type="range"
				min="-100"
				max="100"
				bind:value={brightness}
				style="background: linear-gradient(to right, var(--color-primary) 0%, var(--color-primary) {((brightness +
					100) /
					200) *
					100}%, var(--color-surface) {((brightness + 100) / 200) *
					100}%, var(--color-surface) 100%)"
			/>
		</div>

		<!-- Contrast -->
		<div class="slider-group s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar">
			<div
				class="slider-header s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			>
				<div
					class="slider-label-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				>
					<svg
						class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						width="16"
						height="16"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<circle
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							cx="12"
							cy="12"
							r="10"
						/><path
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							d="M12 2a10 10 0 0 1 0 20V2z"
						/>
					</svg>
					<span class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>{$m.vol_contrast}</span
					>
				</div>
				<button
					class="slider-val s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					class:is-set={contrast !== 0}
					disabled={contrast === 0}
					onclick={() => (contrast = 0)}
					title={$m.vol_slider_reset}
					aria-label={$m.vol_slider_reset}>{contrast > 0 ? `+${contrast}` : contrast}</button
				>
			</div>
			<input
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				type="range"
				min="-100"
				max="100"
				bind:value={contrast}
				style="background: linear-gradient(to right, var(--color-primary) 0%, var(--color-primary) {((contrast +
					100) /
					200) *
					100}%, var(--color-surface) {((contrast + 100) / 200) * 100}%, var(--color-surface) 100%)"
			/>
		</div>

		<!-- Saturation -->
		<div class="slider-group s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar">
			<div
				class="slider-header s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			>
				<div
					class="slider-label-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				>
					<svg
						class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						width="16"
						height="16"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<path
							class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"
						/>
					</svg>
					<span class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>{$m.vol_saturation}</span
					>
				</div>
				<button
					class="slider-val s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					class:is-set={saturation !== 0}
					disabled={saturation === 0}
					onclick={() => (saturation = 0)}
					title={$m.vol_slider_reset}
					aria-label={$m.vol_slider_reset}>{saturation > 0 ? `+${saturation}` : saturation}</button
				>
			</div>
			<input
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				type="range"
				min="-100"
				max="100"
				bind:value={saturation}
				style="background: linear-gradient(to right, var(--color-primary) 0%, var(--color-primary) {((saturation +
					100) /
					200) *
					100}%, var(--color-surface) {((saturation + 100) / 200) *
					100}%, var(--color-surface) 100%)"
			/>
		</div>
	</div>
</div>
