<script lang="ts">
	// The flags of a record whose latest capture raised a NEH-302 warning
	// ($lib/focal-length). A focal length that changed: "Focal lengths
	// differ", with one line per warning as its title, naming the cameras. A
	// picture markedly less sharp than its camera's earlier pictures in the
	// volume: "Less sharp", with one line per camera as its title. Both in
	// sand, as a missing record's pill; a record with both kinds shows both.
	// A page that reaches the edge of its photo has a third, "Check framing".
	// Nothing for a record without warnings, or from a backend before 0.5.0.
	// The grid tile, the spread and the gallery's modal draw it, beside
	// MissingPill.
	//
	// Version: 0.5.2

	import { m } from '$lib/i18n';
	import type { Record } from '$lib/api';
	import { cameraOfRole, focalLengthWarnings } from '$lib/focal-length';

	let { record }: { record: Pick<Record, 'focal_length_warnings'> } = $props();

	let all = $derived(focalLengthWarnings(record.focal_length_warnings));
	// The left page's camera is the right camera, in both flags.
	let focalTitle = $derived(
		all
			.map((w) =>
				w.kind === 'pair'
					? $m.pill_focal_pair(w.right, w.left)
					: w.kind === 'volume'
						? $m.pill_focal_volume(cameraOfRole(w.role), w.start, w.now)
						: ''
			)
			.filter(Boolean)
			.join(' ')
	);
	let sharpTitle = $derived(
		all
			.map((w) => (w.kind === 'sharpness' ? $m.pill_sharpness_tip(cameraOfRole(w.role)) : ''))
			.filter(Boolean)
			.join(' ')
	);
	let edgeTitle = $derived(
		all
			.map((w) => (w.kind === 'page_edge' ? $m.pill_edge_tip(cameraOfRole(w.role), w.edges) : ''))
			.filter(Boolean)
			.join(' ')
	);
</script>

{#if focalTitle}
	<span class="status-badge focal-pill" data-focal-length-flag title={focalTitle}
		>{$m.pill_focal_length}</span
	>
{/if}
{#if sharpTitle}
	<span class="status-badge focal-pill" data-sharpness-flag title={sharpTitle}
		>{$m.pill_sharpness}</span
	>
{/if}
{#if edgeTitle}
	<span class="status-badge focal-pill" data-page-edge-flag title={edgeTitle}>{$m.pill_edge}</span>
{/if}
