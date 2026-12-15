<script lang="ts">
	// The question the capture screen asks when the backend refused a capture
	// because a lens reads AF (NEH-335, src/lib/lens-af.ts): which camera
	// reads AF, why that matters, how to set it right, and the two answers.
	// "Capture anyway" sends the same capture again, allowed; "Cancel",
	// Escape and a click on the backdrop send nothing more. Every path that
	// captures (the capture button, a retake, "Retake the last opening" and
	// "Capture another here") opens this one dialog, over anything open on
	// the screen, the image window included.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
	import type { LensAfSide } from '$lib/lens-af';

	let { side, onAnswer }: { side: LensAfSide; onAnswer: (anyway: boolean) => void } = $props();

	let both = $derived(side === 'both');
</script>

<div
	class="af-backdrop s-routes-live-preview-lens-af-dialog"
	data-lens-af
	use:toBody
	use:dismissible={{ onDismiss: () => onAnswer(false) }}
>
	<div
		class="af-confirm dialog-fit s-routes-live-preview-lens-af-dialog"
		role="dialog"
		aria-modal="true"
		tabindex="-1"
		aria-labelledby="lens-af-title"
		aria-describedby="lens-af-body"
		use:trapFocus
	>
		<h3 class="af-title s-routes-live-preview-lens-af-dialog" id="lens-af-title">
			{$m.lv_af_title(both)}
		</h3>
		<div class="s-routes-live-preview-lens-af-dialog" id="lens-af-body">
			<p class="af-body s-routes-live-preview-lens-af-dialog">{$m.lv_af_body(side)}</p>
			<p class="af-body s-routes-live-preview-lens-af-dialog">{$m.lv_af_fix(both)}</p>
		</div>
		<div class="af-actions s-routes-live-preview-lens-af-dialog">
			<button
				class="btn btn-ghost s-routes-live-preview-lens-af-dialog"
				onclick={() => onAnswer(false)}>{$m.common_cancel}</button
			>
			<button
				class="btn btn-primary s-routes-live-preview-lens-af-dialog"
				onclick={() => onAnswer(true)}>{$m.lv_af_capture_anyway}</button
			>
		</div>
	</div>
</div>
