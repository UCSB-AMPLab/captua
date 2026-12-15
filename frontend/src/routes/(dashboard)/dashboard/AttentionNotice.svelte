<script lang="ts">
	// One notice of the Overview's "Needs attention" block (NEH-350): a
	// bordered box in the error colours, or in sand for the retakes, with an
	// icon and the notice's own content. The content's parts take the classes
	// styled here: `notice-title` (with `plain` for a sentence that is not a
	// title), `notice-body`, `notice-meta`, `notice-actions`, and
	// `alert-link` (with `on-own-line` for a link on a line of its own, 44 px
	// high). `data-attention-notice` is what the block looks for to show its
	// title: a notice that draws nothing leaves the block hidden.

	import type { Snippet } from 'svelte';

	let {
		tone = 'error',
		icon,
		labelledby,
		children,
		class: extra = ''
	}: {
		tone?: 'error' | 'retake';
		icon: 'warn' | 'camera-off' | 'retake';
		labelledby?: string;
		children: Snippet;
		class?: string;
	} = $props();
</script>

{#snippet glyph()}
	<svg
		class="s-routes-dashboard-attention-notice"
		width="22"
		height="22"
		viewBox="0 0 24 24"
		fill="none"
		stroke="currentColor"
		stroke-width="2"
		stroke-linecap="round"
		stroke-linejoin="round"
		aria-hidden="true"
	>
		{#if icon === 'warn'}
			<path
				class="s-routes-dashboard-attention-notice"
				d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"
			/>
			<line class="s-routes-dashboard-attention-notice" x1="12" y1="9" x2="12" y2="13" />
			<line class="s-routes-dashboard-attention-notice" x1="12" y1="17" x2="12.01" y2="17" />
		{:else if icon === 'camera-off'}
			<path
				class="s-routes-dashboard-attention-notice"
				d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"
			/>
			<circle class="s-routes-dashboard-attention-notice" cx="12" cy="13" r="4" />
			<line class="s-routes-dashboard-attention-notice" x1="1" y1="1" x2="23" y2="23" />
		{:else}
			<path class="s-routes-dashboard-attention-notice" d="M3 12a9 9 0 1 0 3-6.7" /><path
				class="s-routes-dashboard-attention-notice"
				d="M3 4v5h5"
			/>
		{/if}
	</svg>
{/snippet}

{#if labelledby}
	<section
		class="notice tone-{tone} {extra} s-routes-dashboard-attention-notice"
		aria-labelledby={labelledby}
		data-attention-notice
	>
		<span class="notice-icon s-routes-dashboard-attention-notice">{@render glyph()}</span>
		<div class="notice-main s-routes-dashboard-attention-notice">{@render children()}</div>
	</section>
{:else}
	<div
		class="notice tone-{tone} {extra} s-routes-dashboard-attention-notice"
		role="status"
		data-attention-notice
	>
		<span class="notice-icon s-routes-dashboard-attention-notice">{@render glyph()}</span>
		<div class="notice-main s-routes-dashboard-attention-notice">{@render children()}</div>
	</div>
{/if}
