<script lang="ts">
	// One camera's live picture on the quick scan screen (NEH-354), labelled
	// with the camera's name. On a unit with a continuous preview it asks
	// GET /cameras/preview/{n} for a frame every POLL_MS while it is not
	// paused (the screen pauses it while a picture is being taken); on a unit
	// without one it asks for a frame only when the person presses Refresh
	// preview. A frame that does not arrive leaves the last one, or the empty
	// pane, as it was. A camera Captua did not find (index null) shows the
	// label only.
	//
	// Version: 0.5.0

	import { onDestroy } from 'svelte';
	import { camerasApi } from '$lib/api';
	import { m } from '$lib/i18n';

	let {
		cameraIndex,
		label,
		continuous,
		paused
	}: {
		cameraIndex: number | null;
		label: string;
		continuous: boolean;
		paused: boolean;
	} = $props();

	const POLL_MS = 1500;

	let frameUrl = $state<string | null>(null);
	let fetching = false;
	let timer: ReturnType<typeof setTimeout> | null = null;
	let destroyed = false;

	async function fetchFrame() {
		if (cameraIndex === null || fetching || destroyed) return;
		fetching = true;
		try {
			const blob = await camerasApi.previewFrame(cameraIndex);
			if (destroyed) return;
			const url = URL.createObjectURL(blob);
			if (frameUrl) URL.revokeObjectURL(frameUrl);
			frameUrl = url;
		} catch {
			// No frame this time: the pane keeps what it shows.
		} finally {
			fetching = false;
		}
	}

	function schedule() {
		if (timer) clearTimeout(timer);
		timer = null;
		if (!continuous || paused || cameraIndex === null || destroyed) return;
		timer = setTimeout(async () => {
			await fetchFrame();
			schedule();
		}, POLL_MS);
	}

	$effect(() => {
		void cameraIndex;
		void continuous;
		void paused;
		if (continuous && !paused) void fetchFrame();
		schedule();
		return () => {
			if (timer) clearTimeout(timer);
			timer = null;
		};
	});

	onDestroy(() => {
		destroyed = true;
		if (frameUrl) URL.revokeObjectURL(frameUrl);
	});
</script>

<div class="qs-pane">
	{#if frameUrl}
		<img class="qs-pane-frame" src={frameUrl} alt={label} />
	{/if}
	<span class="qs-pane-label">{label}</span>
	{#if !continuous && cameraIndex !== null}
		<button class="btn btn-ghost qs-pane-refresh" onclick={fetchFrame} disabled={paused}>
			{$m.lv_refresh_preview}
		</button>
	{/if}
</div>
