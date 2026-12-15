<script lang="ts">
	// The capture instruction (0.2.0): the notes of the volume's item on its
	// digitisation list ("117r, 116v; 193r, 192v", "from folio 49r to the
	// end"), labelled with the item's action, so that the operator has them in
	// view while shooting. A band in the page flow between the top bar and the
	// capture area: it takes its own height and never lies over the preview or
	// the controls.
	//
	// Collapsed, the notes show at most two lines and the band stays under
	// 15vh, so on the 800x480 kiosk the preview keeps nearly all its room.
	// When the notes run longer, "Mostrar todo" opens the whole text and
	// "Mostrar menos" closes it again. Open, the band scrolls inside a cap
	// that leaves the top bar, a minimum preview height, the capture button
	// and the thumbnail strip on screen (--ci-expanded-max). Without an
	// instruction, nothing is drawn.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { actionLabel } from '$lib/queue-labels';
	import type { CaptureInstruction } from '$lib/queue';

	let { instruction }: { instruction: CaptureInstruction | null } = $props();

	let label = $derived(
		instruction
			? instruction.action
				? actionLabel($m, instruction.action)
				: $m.lv_instruction_label
			: ''
	);

	let expanded = $state(false);
	// Whether the collapsed notes are cut, so that the toggle is worth showing.
	let overflows = $state(false);
	let notesEl = $state<HTMLParagraphElement | null>(null);

	// A new instruction starts collapsed.
	$effect(() => {
		void instruction;
		expanded = false;
	});

	// Measured while collapsed, and again whenever the band's width changes.
	$effect(() => {
		const el = notesEl;
		void instruction;
		if (!el) {
			overflows = false;
			return;
		}
		const measure = () => {
			if (!expanded) overflows = el.scrollHeight > el.clientHeight + 1;
		};
		measure();
		const observer = new ResizeObserver(measure);
		observer.observe(el);
		return () => observer.disconnect();
	});
</script>

{#if instruction}
	<div
		class="capture-instruction s-routes-live-preview-capture-instruction"
		class:expanded
		role="note"
		aria-labelledby="capture-instruction-label"
	>
		<div class="ci-body s-routes-live-preview-capture-instruction">
			<span
				id="capture-instruction-label"
				class="ci-label s-routes-live-preview-capture-instruction">{label}</span
			>
			{#if instruction.notes}
				<p
					bind:this={notesEl}
					id="capture-instruction-notes"
					class="ci-notes s-routes-live-preview-capture-instruction"
					class:clamped={!expanded}
				>
					{instruction.notes}
				</p>
			{/if}
		</div>
		{#if instruction.notes && (overflows || expanded)}
			<button
				type="button"
				class="ci-toggle s-routes-live-preview-capture-instruction"
				aria-expanded={expanded}
				aria-controls="capture-instruction-notes"
				onclick={() => (expanded = !expanded)}
			>
				{expanded ? $m.lv_instruction_show_less : $m.lv_instruction_show_all}
			</button>
		{/if}
	</div>
{/if}
