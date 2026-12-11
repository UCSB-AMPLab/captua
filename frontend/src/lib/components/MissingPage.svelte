<script lang="ts">
	// The page of a dual opening that only one camera photographed (0.3.2,
	// `missing_side` on the record): an empty frame, dashed and muted, that
	// says the page was not captured. It fills the box it is put in, which
	// stands where that side's image would, left before right; the image that
	// exists keeps its own side. The views that show a record's images (the
	// capture screen's modal, the gallery's modal, the spread and the grid
	// tile) draw it.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import type { MissingSide } from '$lib/api';

	let { side }: { side: MissingSide } = $props();
</script>

<div class="missing-page s-missing-page" data-missing-side={side}>
	<span class="missing-page-text s-missing-page">{$m.missing_page}</span>
</div>
