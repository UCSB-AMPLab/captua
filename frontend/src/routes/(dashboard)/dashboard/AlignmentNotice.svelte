<script lang="ts">
	// The cameras' alignment in the Overview's "Needs attention" block
	// (NEH-462), administrators only. It reads the recorded alignment once,
	// when the page opens (GET /cameras/alignment), and shows one notice:
	// - a camera recorded in the band adjust: Captua refuses captures into
	//   volumes until it is recorded again within the limits;
	// - otherwise, the step never done for a camera, or recorded for another
	//   pair of cameras: the step is due. A unit where it was never done
	//   captures as before; this notice is how Captua asks for it.
	// Its button opens the capture screen with the alignment step open
	// (/live-preview?alignment=1). A read that fails shows nothing.
	//
	// Version: 0.5.0

	import { onMount } from 'svelte';
	import { camerasApi, type AlignmentStatus } from '$lib/api';
	import { m } from '$lib/i18n';
	import { authStore } from '$lib/stores/auth';
	import AttentionNotice from './AttentionNotice.svelte';

	let isAdmin = $derived($authStore.user?.role === 'admin');
	let status = $state<AlignmentStatus | null>(null);
	let alive = true;

	onMount(() => {
		if (isAdmin) {
			camerasApi
				.getAlignment()
				.then((answer) => {
					if (alive) status = answer;
				})
				.catch((err) => console.error('[Overview] Could not read the cameras alignment:', err));
		}
		return () => (alive = false);
	});

	// Every stale camera was recorded with an earlier card, not for another pair.
	let staleByCard = $derived(
		!!status &&
			status.cameras.some((c) => c.state === 'stale') &&
			status.cameras.filter((c) => c.state === 'stale').every((c) => c.stale_reason === 'card')
	);

	let kind = $derived.by((): 'adjust' | 'missing' | 'stale' | null => {
		if (!isAdmin || !status) return null;
		if (status.cameras.some((c) => c.state === 'recorded' && c.band === 'adjust')) return 'adjust';
		if (!status.step_due) return null;
		return status.cameras.some((c) => c.state === 'missing') ? 'missing' : 'stale';
	});
</script>

{#if kind}
	<AttentionNotice icon="warn">
		<p class="notice-title" data-alignment-notice={kind}>
			{kind === 'adjust' ? $m.dash_align_adjust_title : $m.dash_align_title}
		</p>
		<p class="notice-body">
			{kind === 'adjust'
				? $m.dash_align_adjust
				: kind === 'missing'
					? $m.dash_align_missing
					: staleByCard
						? $m.dash_align_stale_card
						: $m.dash_align_stale}
		</p>
		<div class="notice-actions">
			<a class="btn btn-primary" href="/live-preview?alignment=1">{$m.dash_align_go}</a>
		</div>
	</AttentionNotice>
{/if}
