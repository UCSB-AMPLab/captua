<script lang="ts">
	// Top bar of the capture page: the back button and the project / volume
	// breadcrumb on the left, the go-to-review button and the user menu on the
	// right. The breadcrumb mirrors the volume view's on purpose, so the
	// operator can see where the images are being stored while capturing.
	// projectName and volumeName are '' while they load. With
	// onCheckCameras, "Check cameras" opens the camera check (NEH-339), in the
	// review button's shape, outlined so that it reads as secondary to Review;
	// below 600px wide it shows its icon only. Without onGoToReview (the
	// testing account, NEH-391) there is no review button, and `testing`
	// puts the Testing marker beside the breadcrumb.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import UserMenu from '$lib/components/UserMenu.svelte';
	import TestingBadge from '$lib/components/TestingBadge.svelte';

	let {
		hint,
		onBack,
		onGoToReview,
		onCheckCameras,
		checkCamerasDisabled = false,
		projectName = '',
		volumeName = '',
		testing = false
	}: {
		hint?: string;
		onBack: () => void;
		onGoToReview?: () => void;
		// The signed-in account is the testing account.
		testing?: boolean;
		onCheckCameras?: () => void;
		checkCamerasDisabled?: boolean;
		projectName?: string;
		volumeName?: string;
	} = $props();
</script>

<div class="topbar s-routes-live-preview-top-bar">
	<div class="topbar-left s-routes-live-preview-top-bar">
		<button
			class="btn-circle s-routes-live-preview-top-bar"
			onclick={onBack}
			aria-label={$m.tb_back}
		>
			<svg
				class="s-routes-live-preview-top-bar"
				width="20"
				height="20"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
				stroke-linecap="round"
				stroke-linejoin="round"
			>
				<path class="s-routes-live-preview-top-bar" d="M19 12H5M12 5l-7 7 7 7" />
			</svg>
		</button>

		{#if hint}<span class="capture-hint s-routes-live-preview-top-bar">{hint}</span>{/if}
		{#if projectName || volumeName}
			<nav class="breadcrumb s-routes-live-preview-top-bar" aria-label={$m.tb_breadcrumb_nav}>
				{#if projectName}
					<span class="bc-item bc-project s-routes-live-preview-top-bar">{projectName}</span>
				{/if}
				{#if projectName && volumeName}
					<span class="bc-item bc-sep s-routes-live-preview-top-bar" aria-hidden="true">/</span>
				{/if}
				{#if volumeName}
					<span class="bc-item bc-volume s-routes-live-preview-top-bar">{volumeName}</span>
				{/if}
			</nav>
		{/if}
		{#if testing}
			<TestingBadge />
		{/if}
	</div>

	<div class="topbar-right s-routes-live-preview-top-bar">
		{#if onCheckCameras}
			<button
				class="btn-review is-quiet s-routes-live-preview-top-bar"
				data-tour="revisar-camaras"
				onclick={onCheckCameras}
				disabled={checkCamerasDisabled}
				aria-label={$m.camcheck_open}
				title={$m.camcheck_open}
			>
				<span
					class="material-symbols-outlined s-routes-live-preview-top-bar"
					style="font-size:18px"
					aria-hidden="true">photo_camera</span
				>
				<span class="tb-check-label s-routes-live-preview-top-bar">{$m.camcheck_open}</span>
			</button>
		{/if}

		<!-- Symmetric with the volume view's go-to-capture button: same
         corner, same style, opposite direction. -->
		{#if onGoToReview}
			<button
				class="btn-review s-routes-live-preview-top-bar"
				data-tour="ir-a-revisar"
				onclick={onGoToReview}
				title={$m.tb_go_to_review_title}
			>
				<span
					class="material-symbols-outlined s-routes-live-preview-top-bar"
					style="font-size:18px"
					aria-hidden="true">rate_review</span
				>
				<span class="s-routes-live-preview-top-bar">{$m.tb_go_to_review}</span>
			</button>
		{/if}

		<!-- Identity and sign-out. The avatar opens the menu (NEH-234). -->
		<UserMenu label={$m.tb_current_user} />
	</div>
</div>
