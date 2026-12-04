<script lang="ts">
	// The notice the capture screen shows after a capture taken at a changed
	// focal length (NEH-302, src/lib/focal-length.ts): which camera, at what
	// focal length then and now, and which zoom ring to check. The backend
	// refuses the volume's next capture until the notice is closed, so the
	// only answer is "Continue anyway", which closes it for the volume
	// (POST /cameras/focal-length-notice/dismiss); Escape and the backdrop
	// do not close it. A failed dismissal says so and keeps the notice open.
	//
	// The roles of the warnings are pages, and the text names cameras: the
	// left page is the right camera's, as lv_camera_in_sentence says.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { toBody, trapFocus } from '$lib/dialog';
	import { camerasToCheck, cameraOfRole, type FocalLengthNotice } from '$lib/focal-length';

	let {
		notice,
		single = false,
		onDismiss
	}: {
		notice: FocalLengthNotice;
		single?: boolean;
		// Resolves once the dismissal is saved; throws when it is not.
		onDismiss: () => Promise<void>;
	} = $props();

	let busy = $state(false);
	let failed = $state(false);

	let check = $derived.by((): 'left' | 'right' | 'single' | 'both' => {
		const cameras = camerasToCheck(notice.warnings);
		if (cameras === 'both') return single ? 'single' : 'both';
		return cameras.length === 1 ? cameras[0] : 'both';
	});

	async function dismiss() {
		if (busy) return;
		busy = true;
		failed = false;
		try {
			await onDismiss();
		} catch (error) {
			console.error('[LivePreview] Error closing the focal length notice:', error);
			failed = true;
		} finally {
			busy = false;
		}
	}
</script>

<div class="fl-backdrop" data-focal-length-notice use:toBody>
	<div
		class="fl-notice dialog-fit"
		role="alertdialog"
		aria-modal="true"
		tabindex="-1"
		aria-labelledby="focal-length-title"
		aria-describedby="focal-length-body"
		use:trapFocus
	>
		<h3 class="fl-title" id="focal-length-title">{$m.fl_title}</h3>
		<div id="focal-length-body">
			{#each notice.warnings as warning, i (i)}
				<p class="fl-body">
					{#if warning.kind === 'pair'}
						<!-- The left page's camera is the right camera. -->
						{$m.fl_pair(warning.right, warning.left)}
					{:else}
						{$m.fl_volume(cameraOfRole(warning.role), warning.start, warning.now)}
					{/if}
				</p>
			{/each}
			<p class="fl-body">{$m.fl_fix(check)}</p>
		</div>
		{#if failed}
			<p class="fl-error" role="alert">{$m.fl_dismiss_failed}</p>
		{/if}
		<div class="fl-actions">
			<button class="btn btn-primary" disabled={busy} onclick={dismiss}>{$m.fl_continue}</button>
		</div>
	</div>
</div>

<style>
	/* The lens on AF question's look (LensAfDialog.svelte). */
	.fl-backdrop {
		position: fixed;
		inset: 0;
		background-color: rgba(0, 0, 0, 0.6);
		display: flex;
		align-items: center;
		justify-content: center;
		z-index: 1010;
		padding: 24px;
	}
	.fl-notice {
		display: flex;
		flex-direction: column;
		gap: 12px;
		background-color: var(--color-surface-alt);
		border: 1px solid var(--border-color);
		border-radius: var(--radius-xl);
		padding: 20px 24px;
		width: 100%;
		max-width: 480px;
		box-shadow: var(--shadow-lg);
	}
	.fl-title {
		margin: 0;
		font-size: var(--text-h4);
		font-weight: var(--fw-bold);
		color: var(--color-light);
	}
	.fl-body {
		margin: 0 0 8px;
		font-size: var(--text-base);
		line-height: 1.45;
		color: var(--color-light);
	}
	.fl-body:last-child {
		margin-bottom: 0;
	}
	.fl-error {
		margin: 0;
		font-size: var(--text-base);
		color: var(--color-warning);
	}
	.fl-actions {
		display: flex;
		justify-content: flex-end;
		gap: 10px;
	}
	.fl-actions .btn {
		min-height: var(--touch-target-min);
	}
</style>
