<script lang="ts">
	// The camera check's top bar (NEH-339): its title and the breadcrumb of
	// the project and volume, a chip for each camera by the page it takes
	// (connected, not reachable, or not answering, NEH-418), and "Back to
	// capturing". The chips are a tight place: the camera symbol, its letter
	// and the page term; the full label rides in the title and the accessible
	// name. Pressing a chip opens the camera details (onDetails). CameraCheck
	// holds the devices and passes its readings of them.
	//
	// Version: 0.5.0

	import type { CameraDevice } from '$lib/api';
	import { m } from '$lib/i18n';
	import { SIDES, type Side } from './camera-check';

	let {
		projectName = '',
		volumeName = '',
		reach,
		notAnswering,
		deviceOf,
		sideLabel,
		operating,
		onDetails,
		close
	}: {
		projectName?: string;
		volumeName?: string;
		// 'unknown' while the device list has not been read.
		reach: (side: Side) => 'ok' | 'down' | 'unknown';
		notAnswering: (side: Side) => boolean;
		deviceOf: (side: Side) => CameraDevice | null;
		sideLabel: (side: Side) => string;
		// The cameras are working: "Back to capturing" waits.
		operating: boolean;
		onDetails: () => void;
		close: () => void;
	} = $props();

	function chipCamera(side: Side): string {
		return side === 'left' ? $m.badge_cam_right : $m.badge_cam_left;
	}
	function chipTerm(side: Side): string {
		return side === 'left' ? $m.page_term_even : $m.page_term_odd;
	}
</script>

<div class="topbar s-routes-live-preview-camera-check">
	<div class="topbar-left s-routes-live-preview-camera-check">
		<div class="topbar-title s-routes-live-preview-camera-check">
			<span class="ck-name s-routes-live-preview-camera-check" id="ck-title"
				>{$m.camcheck_title}</span
			>
			{#if projectName || volumeName}
				<nav
					class="breadcrumb s-routes-live-preview-camera-check"
					aria-label={$m.tb_breadcrumb_nav}
				>
					{#if projectName}<span class="bc-item s-routes-live-preview-camera-check"
							>{projectName}</span
						>{/if}
					{#if projectName && volumeName}<span
							class="bc-item bc-sep s-routes-live-preview-camera-check"
							aria-hidden="true">/</span
						>{/if}
					{#if volumeName}<span class="bc-item bc-volume s-routes-live-preview-camera-check"
							>{volumeName}</span
						>{/if}
				</nav>
			{/if}
		</div>
	</div>

	<div
		class="ck-status s-routes-live-preview-camera-check"
		role="group"
		aria-label={$m.camcheck_details_title}
	>
		{#each SIDES as side (side)}
			{@const conn = reach(side)}
			<button
				class="cs-btn s-routes-live-preview-camera-check"
				data-chip={side}
				aria-label={$m.camcheck_chip_aria(side)}
				title={sideLabel(side)}
				onclick={onDetails}
			>
				<span
					class="cam-badge s-routes-live-preview-camera-check"
					class:ok={conn === 'ok' && !notAnswering(side)}
					class:err={conn === 'down' || notAnswering(side)}
				>
					{#if conn === 'ok' && !notAnswering(side)}
						<span
							class="material-symbols-outlined s-routes-live-preview-camera-check"
							aria-hidden="true">check_circle</span
						>
					{:else if conn === 'down' || notAnswering(side)}
						<span
							class="material-symbols-outlined s-routes-live-preview-camera-check"
							aria-hidden="true">error</span
						>
					{/if}
					<span class="s-routes-live-preview-camera-check"
						><span
							class="material-symbols-outlined cs-cam s-routes-live-preview-camera-check"
							aria-hidden="true">photo_camera</span
						>{chipCamera(side)} · {chipTerm(side)}</span
					>
					{#if conn === 'ok' && notAnswering(side)}
						<span class="s-routes-live-preview-camera-check">· {$m.camcheck_not_answering}</span>
					{:else if conn === 'ok' && deviceOf(side)?.model}
						<span class="cs-model s-routes-live-preview-camera-check"
							>· {deviceOf(side)?.model}</span
						>
					{:else if conn === 'down'}
						<span class="s-routes-live-preview-camera-check">· {$m.camcheck_not_reachable}</span>
					{/if}
					<span
						class="material-symbols-outlined cs-more s-routes-live-preview-camera-check"
						aria-hidden="true">expand_more</span
					>
				</span>
			</button>
		{/each}
	</div>

	<div class="topbar-right s-routes-live-preview-camera-check">
		<button
			class="btn-review s-routes-live-preview-camera-check"
			onclick={close}
			disabled={operating}
		>
			<span class="material-symbols-outlined s-routes-live-preview-camera-check" aria-hidden="true"
				>arrow_back</span
			>
			<span class="s-routes-live-preview-camera-check">{$m.camcheck_back}</span>
		</button>
	</div>
</div>
