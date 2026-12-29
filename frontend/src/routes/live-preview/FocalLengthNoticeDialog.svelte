<script lang="ts">
	// The notice the capture screen shows after a capture taken at a changed
	// focal length (NEH-302, src/lib/focal-length.ts): which camera, at what
	// focal length then and now, and which zoom ring to check. The backend
	// refuses the volume's next capture until the notice is closed, so the
	// only answer is "Continue anyway", which closes it for the volume
	// (POST /cameras/focal-length-notice/dismiss); Escape and the backdrop
	// do not close it. A failed dismissal says so and keeps the notice open.
	// A picture markedly less sharp than its camera's earlier ones (kind
	// `sharpness`) is named in the same notice, with its own fix; the title
	// speaks of the focus when no focal length changed, and the zoom ring
	// line is left out then. A page that reaches the edge of its photo (kind
	// `page_edge`) is named there too, and gives the title when it is alone.
	//
	// The roles of the warnings are pages, and the text names cameras: the
	// left page is the right camera's, as lv_camera_in_sentence says.
	//
	// Version: 0.5.2

	import { m } from '$lib/i18n';
	import { toBody, trapFocus } from '$lib/dialog';
	import {
		camerasToCheck,
		cameraOfRole,
		hasFocalLengthWarning,
		type FocalLengthNotice
	} from '$lib/focal-length';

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

	let focal = $derived(hasFocalLengthWarning(notice.warnings));
	let sharp = $derived(notice.warnings.some((w) => w.kind === 'sharpness'));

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
		<h3 class="fl-title" id="focal-length-title">
			{focal ? $m.fl_title : sharp ? $m.fl_sharp_title : $m.fl_edge_title}
		</h3>
		<div id="focal-length-body">
			{#each notice.warnings as warning, i (i)}
				<p class="fl-body">
					{#if warning.kind === 'pair'}
						<!-- The left page's camera is the right camera. -->
						{$m.fl_pair(warning.right, warning.left)}
					{:else if warning.kind === 'volume'}
						{$m.fl_volume(cameraOfRole(warning.role), warning.start, warning.now)}
					{:else if warning.kind === 'sharpness'}
						{$m.fl_sharp(cameraOfRole(warning.role))}
					{:else}
						{$m.fl_edge(cameraOfRole(warning.role), warning.edges)}
					{/if}
				</p>
			{/each}
			{#if focal}
				<p class="fl-body">{$m.fl_fix(check)}</p>
			{/if}
		</div>
		{#if failed}
			<p class="fl-error" role="alert">{$m.fl_dismiss_failed}</p>
		{/if}
		<div class="fl-actions">
			<button class="btn btn-primary" disabled={busy} onclick={dismiss}>{$m.fl_continue}</button>
		</div>
	</div>
</div>
