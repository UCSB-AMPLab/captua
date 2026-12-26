<script lang="ts">
	// The Overview's exposure notice in "Needs attention" (NEH-346), for
	// administrators only; nothing is read for other roles. It reads GET
	// /cameras/exposure on mount ($lib/exposure, exposureAttention) and shows:
	// - while no administrator has chosen the unit's exposure, on a unit whose
	//   cameras take a choice: that each camera chooses its own, with a link
	//   to Settings > Cameras;
	// - once chosen, each open camera that did not take a chosen value, with
	//   the settings it did not take, and that captures go on with the
	//   cameras' own settings;
	// - once chosen, when every camera took the chosen values: each open
	//   camera that chooses its own white balance or ISO for every picture,
	//   because the unit's value is left to it and it reads that setting as
	//   automatic, or because the unit's value is itself automatic; with
	//   those settings, and a link to Settings > Cameras (NEH-513). A setting
	//   the unit chose with another value, and shutter speed and aperture,
	//   are not named.
	// Nothing for a unit whose cameras take no choice from Captua (the device
	// rows say so), and nothing when the read fails.
	//
	// Version: 0.5.0

	import { onMount } from 'svelte';
	import { camerasApi } from '$lib/api';
	import { m } from '$lib/i18n';
	import { authStore } from '$lib/stores/auth';
	import { opensUnitSettings } from '$lib/unit-mode';
	import {
		cameraName,
		exposureAttention,
		readExposureReport,
		settingNames,
		type ExposureAttention
	} from '$lib/exposure';
	import AttentionNotice from './AttentionNotice.svelte';

	let attention = $state<ExposureAttention>(null);
	let isAdmin = $derived(opensUnitSettings($authStore.user?.role ?? null));

	onMount(() => {
		let alive = true;
		if (opensUnitSettings($authStore.user?.role ?? null)) {
			camerasApi
				.getExposure()
				.then((raw) => {
					if (alive) attention = exposureAttention(readExposureReport(raw));
				})
				.catch(() => {
					if (alive) attention = null;
				});
		}
		return () => {
			alive = false;
		};
	});
</script>

{#if isAdmin && attention?.kind === 'not_set'}
	<AttentionNotice icon="warn">
		<p class="notice-title" data-exposure-notice="not_set">{$m.dash_exposure_not_set_title}</p>
		<p class="notice-body">{$m.dash_exposure_not_set_body}</p>
		<p class="notice-body">
			<a class="alert-link on-own-line" href="/dashboard/config?section=cameras"
				>{$m.dash_exposure_link}</a
			>
		</p>
	</AttentionNotice>
{:else if isAdmin && attention?.kind === 'unconfirmed'}
	<AttentionNotice icon="warn">
		<p class="notice-title" data-exposure-notice="unconfirmed">
			{$m.dash_exposure_unconfirmed_title}
		</p>
		{#each attention.cameras as cam (cam.index)}
			<p class="notice-body">
				{$m.dash_exposure_unconfirmed_camera(
					cameraName($m, cam.role, cam.index),
					settingNames($m, cam.unconfirmed)
				)}
			</p>
		{/each}
		<p class="notice-body">{$m.dash_exposure_unconfirmed_body}</p>
		<p class="notice-body">
			<a class="alert-link on-own-line" href="/dashboard/config?section=cameras"
				>{$m.dash_exposure_link}</a
			>
		</p>
	</AttentionNotice>
{:else if isAdmin && attention?.kind === 'automatic'}
	<AttentionNotice icon="warn">
		<p class="notice-title" data-exposure-notice="automatic">
			{$m.dash_exposure_automatic_title}
		</p>
		{#each attention.cameras as cam (cam.index)}
			<p class="notice-body">
				{$m.dash_exposure_automatic_camera(
					cameraName($m, cam.role, cam.index),
					settingNames($m, cam.warned),
					cam.warned.length
				)}
			</p>
		{/each}
		<p class="notice-body">{$m.dash_exposure_automatic_body}</p>
		<p class="notice-body">
			<a class="alert-link on-own-line" href="/dashboard/config?section=cameras"
				>{$m.dash_exposure_link}</a
			>
		</p>
	</AttentionNotice>
{/if}
