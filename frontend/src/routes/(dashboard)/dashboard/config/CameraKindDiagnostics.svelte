<script lang="ts">
	// Settings > Diagnostics, the camera kind (NEH-252, NEH-348): the kind in
	// effect with its driver name, the source the backend reports and its
	// sentence, the stored choice, the cameras connected of each kind and the
	// drivers the unit has, then the notice for cameras of another kind or of
	// two kinds. Driver names are shown here, beside the names, because
	// supporting a unit in the field needs them. Read from the shared store
	// (lib/camera-kind.ts) each time Diagnostics is opened. A backend without
	// the route (404), or a failed read, shows nothing here; the capture
	// system row above it stays.

	import { onMount } from 'svelte';
	import { m } from '$lib/i18n';
	import CameraKindNotice from '$lib/components/CameraKindNotice.svelte';
	import { CAMERA_KINDS, cameraKind, kindName, loadCameraKind, sourceText } from '$lib/camera-kind';

	let report = $derived($cameraKind.status === 'ready' ? $cameraKind.report : null);
	let drivers = $derived(report ? CAMERA_KINDS.filter((k) => report.available[k]) : []);

	onMount(() => {
		loadCameraKind();
	});
</script>

{#if report}
	<div class="diag s-routes-dashboard-config-camera-kind-diagnostics" data-camera-kind-diagnostics>
		<div class="diag-row s-routes-dashboard-config-camera-kind-diagnostics">
			<span class="diag-label s-routes-dashboard-config-camera-kind-diagnostics"
				>{$m.diag_camera_kind}</span
			>
			<span class="diag-value s-routes-dashboard-config-camera-kind-diagnostics"
				>{kindName(report.configured, $m)}
				<code class="s-routes-dashboard-config-camera-kind-diagnostics">{report.configured}</code
				></span
			>
		</div>
		<div class="diag-row s-routes-dashboard-config-camera-kind-diagnostics">
			<span class="diag-label s-routes-dashboard-config-camera-kind-diagnostics"
				>{$m.diag_camera_kind_source}</span
			>
			<span class="diag-value s-routes-dashboard-config-camera-kind-diagnostics"
				><code class="s-routes-dashboard-config-camera-kind-diagnostics">{report.source}</code>
				{sourceText(report.source, $m) ?? ''}</span
			>
		</div>
		<div class="diag-row s-routes-dashboard-config-camera-kind-diagnostics">
			<span class="diag-label s-routes-dashboard-config-camera-kind-diagnostics"
				>{$m.diag_camera_kind_stored}</span
			>
			<span class="diag-value s-routes-dashboard-config-camera-kind-diagnostics">
				{#if report.stored}
					{kindName(report.stored, $m)}
					<code class="s-routes-dashboard-config-camera-kind-diagnostics">{report.stored}</code>
				{:else}
					{$m.diag_camera_kind_stored_none}
				{/if}
			</span>
		</div>
		<div class="diag-row s-routes-dashboard-config-camera-kind-diagnostics">
			<span class="diag-label s-routes-dashboard-config-camera-kind-diagnostics"
				>{$m.diag_camera_kind_connected}</span
			>
			<ul class="diag-list s-routes-dashboard-config-camera-kind-diagnostics">
				{#each CAMERA_KINDS as kind (kind)}
					<li class="s-routes-dashboard-config-camera-kind-diagnostics">
						{kindName(kind, $m)}
						<code class="s-routes-dashboard-config-camera-kind-diagnostics">{kind}</code>:
						<strong class="s-routes-dashboard-config-camera-kind-diagnostics"
							>{report.connected[kind] ?? $m.camera_kind_count_unknown}</strong
						>
					</li>
				{/each}
			</ul>
		</div>
		<div class="diag-row s-routes-dashboard-config-camera-kind-diagnostics">
			<span class="diag-label s-routes-dashboard-config-camera-kind-diagnostics"
				>{$m.diag_camera_kind_available}</span
			>
			<span class="diag-value s-routes-dashboard-config-camera-kind-diagnostics">
				{#if drivers.length === 0}
					{$m.diag_camera_kind_available_none}
				{:else}
					{#each drivers as kind, i (kind)}{i > 0 ? ', ' : ''}<code
							class="s-routes-dashboard-config-camera-kind-diagnostics">{kind}</code
						>{/each}
				{/if}
			</span>
		</div>
		<CameraKindNotice />
	</div>
{/if}
