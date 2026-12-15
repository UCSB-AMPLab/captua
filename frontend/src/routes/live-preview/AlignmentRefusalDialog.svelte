<script lang="ts">
	// The answer the capture screen gives when the backend refused a capture
	// because a camera's recorded alignment needs adjusting (NEH-462,
	// src/lib/alignment.ts): which camera, by the page it takes, and what to
	// do. An administrator (`mayOverride`, the refusal's may_override) is
	// offered "Capture anyway", which sends the same capture again with
	// allow_misaligned_camera; everyone else is told that only an
	// administrator can capture meanwhile. "Cancel", Escape and a click on the
	// backdrop send nothing more. Every path that captures opens this one
	// dialog, as it opens the lens on AF question (LensAfDialog), whose look
	// it shares.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
	import type { LensAfSide } from '$lib/lens-af';

	let {
		side,
		mayOverride,
		onAnswer
	}: { side: LensAfSide; mayOverride: boolean; onAnswer: (anyway: boolean) => void } = $props();

	let both = $derived(side === 'both');
</script>

<div
	class="fl-backdrop"
	data-alignment-refusal
	use:toBody
	use:dismissible={{ onDismiss: () => onAnswer(false) }}
>
	<div
		class="fl-notice dialog-fit"
		role="dialog"
		aria-modal="true"
		tabindex="-1"
		aria-labelledby="alignment-refusal-title"
		aria-describedby="alignment-refusal-body"
		use:trapFocus
	>
		<h3 class="fl-title" id="alignment-refusal-title">{$m.lv_align_title(both)}</h3>
		<div id="alignment-refusal-body">
			<p class="fl-body">{$m.lv_align_body(side)}</p>
			<p class="fl-body">{$m.lv_align_fix(both)}</p>
			<p class="fl-body">{mayOverride ? $m.lv_align_admin : $m.lv_align_ask_admin}</p>
		</div>
		<div class="fl-actions">
			{#if mayOverride}
				<button class="btn btn-ghost" onclick={() => onAnswer(false)}>{$m.common_cancel}</button>
				<button class="btn btn-primary" onclick={() => onAnswer(true)}
					>{$m.lv_af_capture_anyway}</button
				>
			{:else}
				<button class="btn btn-primary" onclick={() => onAnswer(false)}>{$m.common_close}</button>
			{/if}
		</div>
	</div>
</div>
