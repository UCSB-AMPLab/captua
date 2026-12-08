<script lang="ts">
	// The flag of a record whose latest capture was taken at a changed focal
	// length (NEH-302, $lib/focal-length): "Focal lengths differ", in sand as
	// a missing record's pill, with one line per warning as its title, naming
	// the cameras. Nothing for a record without warnings, or from a backend
	// before 0.5.0, or for a sharpness warning alone. The grid tile, the spread and the gallery's modal draw it,
	// beside MissingPill.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import type { Record } from '$lib/api';
	import { cameraOfRole, focalLengthWarnings } from '$lib/focal-length';

	let { record }: { record: Pick<Record, 'focal_length_warnings'> } = $props();

	// A sharpness warning has no focal length, and no line here.
	let warnings = $derived(
		focalLengthWarnings(record.focal_length_warnings).filter((w) => w.kind !== 'sharpness')
	);
	let title = $derived(
		warnings
			.map((w) =>
				w.kind === 'pair'
					? // The left page's camera is the right camera.
						$m.pill_focal_pair(w.right, w.left)
					: w.kind === 'volume'
						? $m.pill_focal_volume(cameraOfRole(w.role), w.start, w.now)
						: ''
			)
			.join(' ')
	);
</script>

{#if warnings.length > 0}
	<span class="status-badge focal-pill" data-focal-length-flag {title}>{$m.pill_focal_length}</span>
{/if}
