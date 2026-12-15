<script lang="ts">
	// Settings > Cameras, "Ask for colour card shots" (NEH-340): one row with
	// a switch, under the camera kind card, for the administrator only; other
	// roles get nothing and nothing is read for them. On mounting it reads
	// the unit's state afresh (reloadUnit). The switch shows the unit's state (`colourCardShots` in GET /system/unit) and sends PUT
	// /system/unit {colourCardShots} through writeUnit, the serial queue of
	// every read and write of the unit's state ($lib/unit-mode), whose answer
	// becomes that state. While the state is not known, or comes from a
	// backend without the setting, the switch is disabled. A failure leaves
	// the switch as the unit has it, with one line saying so. An answer acts
	// on this row only while its operation is current ($lib/page-life).
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { systemApi } from '$lib/api';
	import { authStore } from '$lib/stores/auth';
	import { pageLife } from '$lib/page-life';
	import { opensUnitSettings, reloadUnit, unitState, writeUnit } from '$lib/unit-mode';

	let isAdmin = $derived(opensUnitSettings($authStore.user?.role ?? null));
	let on = $derived($unitState?.colourCardShots);
	let saving = $state(false);
	let failed = $state(false);
	const life = pageLife();

	$effect(() => {
		// Read afresh: the setting may have been changed from another browser.
		if (isAdmin) reloadUnit();
	});

	async function change(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		// The switch shows the unit's state; it moves once the answer is in.
		input.checked = on === true;
		if (saving || on === undefined) return;
		// The value chosen now, not one recomputed when the queued write runs:
		// a read answered in between may have changed the state.
		const chosen = !on;
		const op = life.begin('colour-card');
		saving = true;
		failed = false;
		try {
			await writeUnit(() => systemApi.setUnit({ colourCardShots: chosen }));
			if (!op.current()) return;
		} catch (error) {
			if (!op.current()) return;
			console.error('[Settings] The colour card setting was not saved:', error);
			failed = true;
		}
		saving = false;
	}
</script>

{#if isAdmin}
	<div
		class="config-card cc-setting s-routes-dashboard-config-colour-card-setting"
		data-colour-card-setting
	>
		<div class="config-row s-routes-dashboard-config-colour-card-setting">
			<div class="row-info s-routes-dashboard-config-colour-card-setting">
				<span class="row-label s-routes-dashboard-config-colour-card-setting" id="cc-setting-label"
					>{$m.cc_setting_label}</span
				>
				<span class="row-desc s-routes-dashboard-config-colour-card-setting" id="cc-setting-desc"
					>{$m.cc_setting_desc}</span
				>
				{#if failed}
					<span class="row-error s-routes-dashboard-config-colour-card-setting" role="alert"
						>{$m.cc_setting_error}</span
					>
				{/if}
			</div>
			<label class="cc-switch s-routes-dashboard-config-colour-card-setting">
				<input
					class="s-routes-dashboard-config-colour-card-setting"
					type="checkbox"
					role="switch"
					aria-labelledby="cc-setting-label"
					aria-describedby="cc-setting-desc"
					checked={on === true}
					disabled={saving || on === undefined}
					onchange={change}
				/>
				<span class="toggle s-routes-dashboard-config-colour-card-setting" aria-hidden="true"
					><span class="toggle-slider s-routes-dashboard-config-colour-card-setting"></span></span
				>
			</label>
		</div>
	</div>
{/if}
