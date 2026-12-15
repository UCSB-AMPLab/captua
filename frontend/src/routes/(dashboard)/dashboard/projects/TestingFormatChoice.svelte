<script lang="ts">
	// The choice of a testing project's capture format (NEH-391): "JPEG only"
	// or "RAW and JPEG", with the line on the size of RAW files and, when
	// given, one more line under it. The project form and the project page
	// show it only while the unit's cameras offer both formats. The radios
	// always show `value`, which the owner changes.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import type { CaptureFormat } from '$lib/api';

	let {
		value,
		onchange,
		disabled = false,
		hint
	}: {
		value: CaptureFormat;
		onchange: (format: CaptureFormat) => void;
		disabled?: boolean;
		hint?: string;
	} = $props();

	const name = `capture-format-${Math.random().toString(36).slice(2)}`;
	let group: HTMLFieldSetElement;

	// The radios show `value` only: a click asks the owner for the change and
	// the radios follow once `value` changes, so a refused change leaves the
	// format the project still has.
	function choose(format: CaptureFormat) {
		for (const r of group.querySelectorAll<HTMLInputElement>('input[type="radio"]'))
			r.checked = r.value === value;
		onchange(format);
	}
</script>

<fieldset class="format-choice s-routes-dashboard-projects-testing-format-choice" bind:this={group}>
	<legend class="field-label s-routes-dashboard-projects-testing-format-choice"
		>{$m.cam_format}</legend
	>
	{#each [['JPEG', $m.testing_format_jpeg], ['RAW+JPEG', $m.testing_format_raw]] as [format, label] (format)}
		<label class="format-option s-routes-dashboard-projects-testing-format-choice">
			<input
				class="s-routes-dashboard-projects-testing-format-choice"
				type="radio"
				{name}
				value={format}
				checked={value === format}
				{disabled}
				onchange={() => choose(format as CaptureFormat)}
			/>
			<span class="s-routes-dashboard-projects-testing-format-choice">{label}</span>
		</label>
	{/each}
	<p class="format-note s-routes-dashboard-projects-testing-format-choice">
		{$m.testing_format_note}
	</p>
	{#if hint}<p class="format-note s-routes-dashboard-projects-testing-format-choice">{hint}</p>{/if}
</fieldset>
