<script lang="ts">
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	// Toolbar on the right edge of the volume gallery, shown in every view mode.
	// It holds the view-mode switch (list, spread, grid); the zoom controls appear
	// only in spread view, and the BagIt export button only when the parent passes
	// `onExport`. With `onDownloadPictures` (the testing account, NEH-391) a
	// "Download pictures" button takes the place of the export button and
	// downloads the volume's pictures as a ZIP at once. With `onCopyToUsb` (a
	// testing volume, for the testing account and the administrator) a button
	// opens the copy to a USB drive. With `onExchangePages` (the
	// administrator, NEH-408) a button opens the exchange of the volume's odd
	// and even pages.

	import { stepZoom } from '$lib/pan-zoom';

	let {
		viewMode,
		zoom,
		oneToOne = 1,
		canExport = false,
		onViewModeChange,
		onZoomChange,
		onExport,
		onDownloadPictures,
		onCopyToUsb,
		onExchangePages
	}: {
		viewMode: 'list' | 'spread' | 'grid';
		zoom: number;
		oneToOne?: number;
		canExport?: boolean;
		onViewModeChange: (mode: 'list' | 'spread' | 'grid') => void;
		onZoomChange: (zoom: number) => void;
		onExport?: () => void;
		onDownloadPictures?: () => void;
		onCopyToUsb?: () => void;
		onExchangePages?: () => void;
	} = $props();

	function handleZoomIn() {
		onZoomChange(stepZoom(zoom, 1, oneToOne));
	}
	function handleZoomOut() {
		onZoomChange(stepZoom(zoom, -1, oneToOne));
	}
	function handleFitScreen() {
		onZoomChange(1);
	}
	function handleActualSize() {
		onZoomChange(oneToOne);
	}
</script>

<div class="right-toolbar s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar">
	<button
		class="tool-btn s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
		class:active={viewMode === 'list'}
		onclick={() => onViewModeChange('list')}
		title={$m.vol_view_list}
		aria-label={$m.vol_view_list}
	>
		{#if viewMode === 'list'}
			<div
				class="active-indicator s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			></div>
		{/if}
		<span
			class="material-symbols-outlined icon-md s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			>view_list</span
		>
	</button>

	<button
		class="tool-btn s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
		class:active={viewMode === 'spread'}
		onclick={() => onViewModeChange('spread')}
		title={$m.vol_view_spread}
		aria-label={$m.vol_view_spread_aria}
	>
		{#if viewMode === 'spread'}
			<div
				class="active-indicator s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			></div>
		{/if}
		<!-- Book icon -->
		<svg
			class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			width="24"
			height="24"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
		>
			<path
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"
			/>
			<path
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"
			/>
		</svg>
	</button>

	<button
		class="tool-btn s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
		class:active={viewMode === 'grid'}
		onclick={() => onViewModeChange('grid')}
		title={$m.vol_view_grid}
		aria-label={$m.vol_view_grid}
	>
		{#if viewMode === 'grid'}
			<div
				class="active-indicator s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			></div>
		{/if}
		<!-- Grid icon -->
		<svg
			class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			width="24"
			height="24"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
		>
			<rect
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				x="3"
				y="3"
				width="7"
				height="7"
			/>
			<rect
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				x="14"
				y="3"
				width="7"
				height="7"
			/>
			<rect
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				x="14"
				y="14"
				width="7"
				height="7"
			/>
			<rect
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				x="3"
				y="14"
				width="7"
				height="7"
			/>
		</svg>
	</button>

	{#if viewMode === 'spread'}
		<div
			class="divider s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
		></div>

		<!-- Zoom in -->
		<button
			class="tool-btn s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			onclick={handleZoomIn}
			title={$m.vol_zoom_in}
			aria-label={$m.vol_zoom_in}
		>
			<svg
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				width="24"
				height="24"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<circle
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
					cx="11"
					cy="11"
					r="8"
				/>
				<line
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
					x1="21"
					y1="21"
					x2="16.65"
					y2="16.65"
				/>
				<line
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
					x1="11"
					y1="8"
					x2="11"
					y2="14"
				/>
				<line
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
					x1="8"
					y1="11"
					x2="14"
					y2="11"
				/>
			</svg>
		</button>

		<!-- Zoom out -->
		<button
			class="tool-btn s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			onclick={handleZoomOut}
			title={$m.vol_zoom_out}
			aria-label={$m.vol_zoom_out}
		>
			<svg
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				width="24"
				height="24"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<circle
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
					cx="11"
					cy="11"
					r="8"
				/>
				<line
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
					x1="21"
					y1="21"
					x2="16.65"
					y2="16.65"
				/>
				<line
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
					x1="8"
					y1="11"
					x2="14"
					y2="11"
				/>
			</svg>
		</button>

		<!-- Fit to screen -->
		<button
			class="tool-btn s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			onclick={handleFitScreen}
			title={$m.vol_fit_screen}
			aria-label={$m.vol_fit_screen_aria}
		>
			<svg
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				width="24"
				height="24"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<path
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
					d="M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3"
				/>
			</svg>
		</button>

		<button
			class="tool-btn s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			onclick={handleActualSize}
			title={$m.vol_zoom_actual}
			aria-label={$m.vol_zoom_actual_aria}
		>
			<span
				class="one-to-one-glyph s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				>1:1</span
			>
		</button>
	{/if}

	{#if onExport}
		<div
			class="divider s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
		></div>
		<button
			class="tool-btn s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			class:export-ready={canExport}
			data-tour="exportar"
			onclick={onExport}
			title={canExport ? $m.vol_export_available : $m.vol_export_unavailable}
			aria-label={$m.vol_export}
		>
			<span
				class="material-symbols-outlined icon-md s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				>archive</span
			>
		</button>
	{/if}

	{#if onDownloadPictures}
		<div
			class="divider s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
		></div>
		<button
			class="tool-btn s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			onclick={onDownloadPictures}
			title={$m.testing_download_pictures}
			aria-label={$m.testing_download_pictures}
		>
			<span
				class="material-symbols-outlined icon-md s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				>download</span
			>
		</button>
	{/if}

	{#if onCopyToUsb}
		{#if !onDownloadPictures}<div
				class="divider s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			></div>{/if}
		<button
			class="tool-btn s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			onclick={onCopyToUsb}
			title={$m.testing_usb_copy}
			aria-label={$m.testing_usb_copy}
		>
			<span
				class="material-symbols-outlined icon-md s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				>usb</span
			>
		</button>
	{/if}

	{#if onExchangePages}
		{#if !onExport && !onDownloadPictures && !onCopyToUsb}<div
				class="divider s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			></div>{/if}
		<button
			class="tool-btn s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
			data-exchange-pages
			onclick={onExchangePages}
			title={$m.pgx_action}
			aria-label={$m.pgx_action}
			aria-haspopup="dialog"
		>
			<span
				class="material-symbols-outlined icon-md s-routes-dashboard-projects-project-id-volumes-volume-id-right-toolbar"
				>swap_horiz</span
			>
		</button>
	{/if}
</div>
