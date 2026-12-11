<script lang="ts">
	// The notice for the unit's cameras (NEH-252, NEH-348): one sentence when
	// cameras of another kind than the one in effect are connected, naming
	// both kinds; when the unit lacks the driver for the kind connected,
	// that instead; and its own sentence for cameras of two or three kinds.
	// A count that could not be measured never makes a notice
	// (lib/camera-kind.ts, kindNotice). Shown on the capture screen under the
	// top bar (`band`), in the "Which camera is this?" step, in Settings >
	// Cameras and in Diagnostics. It reads the shared store only; each of
	// those screens reads the kind again when it opens.
	//
	// A CAMERA_BACKEND the backend set aside at its start because it names no
	// driver (NEH-405) has a notice of its own, after the one about the
	// cameras when both apply. The notices are lib/camera-kind.ts's
	// kindNotices, the list the Overview shows too.
	//
	// With `action`, the administrator gets a link to Settings > Cameras and
	// every other role is told to tell the administrator; without it (in
	// Settings > Cameras itself), the sentence alone.

	import { m } from '$lib/i18n';
	import { authStore } from '$lib/stores/auth';
	import { opensUnitSettings } from '$lib/unit-mode';
	import { cameraKind, kindNotices, noticeText } from '$lib/camera-kind';

	let { action = true, band = false }: { action?: boolean; band?: boolean } = $props();

	let report = $derived($cameraKind.status === 'ready' ? $cameraKind.report : null);
	let notices = $derived(kindNotices(report));
	let isAdmin = $derived(opensUnitSettings($authStore.user?.role ?? null));
</script>

{#if report}
	{#each notices as notice (notice.kind)}
		<div
			class="kind-notice s-camera-kind-notice"
			class:band
			role="status"
			data-camera-kind-notice={notice.kind}
		>
			<span class="kind-notice-text s-camera-kind-notice">{noticeText(notice, report, $m)}</span>
			{#if action}
				{#if isAdmin}
					<a class="kind-notice-link s-camera-kind-notice" href="/dashboard/config?section=cameras"
						>{$m.camera_kind_notice_link}</a
					>
				{:else}
					<span class="kind-notice-text s-camera-kind-notice"
						>{$m.camera_kind_notice_tell_admin}</span
					>
				{/if}
			{/if}
		</div>
	{/each}
{/if}
