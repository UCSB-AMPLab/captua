<script lang="ts">
	// Settings > Cameras, "Exposure" (NEH-346), for the administrator only;
	// other roles get nothing and nothing is read for them. The white balance,
	// ISO, shutter speed and aperture Captua sets on both cameras when it
	// opens them ($lib/exposure). It reads GET /cameras/exposure on mounting.
	//
	// - Each setting Captua sets on this kind of camera has a list: "Left to
	//   the camera", then the choices every open camera offers, as the cameras
	//   name them. A unit whose cameras take no choice says so and offers no
	//   list; one whose cameras have not been opened yet says to open the
	//   capture screen first.
	// - "Save" sends PUT /cameras/exposure with the four values and shows the
	//   answer, which becomes the report on screen. A refusal says why.
	// - Under the lists, each open camera: the values read from it, the
	//   settings that are not the unit's choice and those Captua could not
	//   set.
	// - Beside "Save", the white balance and ISO that stay automatic, so each
	//   camera chooses its own for every picture (NEH-513): one chosen as
	//   automatic ("Auto", a Canon "AWB" choice), and one left to the camera
	//   while an open camera reads it as automatic. It follows the lists and
	//   the report on screen, before and after saving, and saving stays
	//   allowed. Shutter speed and aperture on automatic are not named.
	// An answer acts on this card only while its operation is current
	// ($lib/page-life).
	//
	// A save refused because another person's quick scan holds the cameras
	// (NEH-354) names that person.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { cameraHoldText } from '$lib/quick-scan';
	import { camerasApi } from '$lib/api';
	import { authStore } from '$lib/stores/auth';
	import { pageLife } from '$lib/page-life';
	import { opensUnitSettings } from '$lib/unit-mode';
	import {
		automaticLeft,
		cameraName,
		readExposureReport,
		exposureChoiceBody,
		exposureSaveFailure,
		readValues,
		settingName,
		settingNames,
		type ExposureKey,
		type ExposureReport
	} from '$lib/exposure';

	let isAdmin = $derived(opensUnitSettings($authStore.user?.role ?? null));
	let report = $state<ExposureReport | null>(null);
	let failedRead = $state(false);
	// The values on screen: the report's, until the administrator changes one.
	let chosen = $state<Record<ExposureKey, string>>({
		white_balance: '',
		iso: '',
		shutter_speed: '',
		aperture: ''
	});
	let saving = $state(false);
	let outcome = $state<'saved' | 'failed' | 'refused' | 'no_choices' | null>(null);
	const life = pageLife();

	function take(next: ExposureReport | null) {
		report = next;
		const values = next?.values;
		chosen = {
			white_balance: values?.white_balance ?? '',
			iso: values?.iso ?? '',
			shutter_speed: values?.shutter_speed ?? '',
			aperture: values?.aperture ?? ''
		};
	}

	async function read() {
		const op = life.begin('exposure-read');
		try {
			const next = readExposureReport(await camerasApi.getExposure());
			if (!op.current()) return;
			take(next);
			failedRead = next === null;
		} catch (error) {
			if (!op.current()) return;
			console.error('[Settings] The exposure could not be read:', error);
			failedRead = true;
		}
	}

	$effect(() => {
		if (isAdmin) void read();
	});

	// A value the report holds that the cameras no longer offer stays listed,
	// so the list shows what is stored.
	function options(key: ExposureKey): string[] {
		const offered = report?.choices[key] ?? [];
		const stored = report?.values?.[key];
		return stored && !offered.includes(stored) ? [stored, ...offered] : offered;
	}

	let anyChoices = $derived(
		!!report && report.settable.some((k) => (report?.choices[k] ?? []).length > 0)
	);

	// White balance and ISO that stay on automatic with the lists as they are.
	let staysAutomatic = $derived(automaticLeft(report, chosen));

	// The refusal's message when another person's quick scan holds the cameras.
	let held = $state<string | null>(null);

	// A save stops being current only when the card is destroyed: the card
	// starts one only while none is running (`saving`) and stops none. The two
	// returns for a save that is no longer current leave `saving` set on a
	// card that is no longer on screen.
	async function save() {
		if (saving || !report) return;
		const op = life.begin('exposure-save');
		saving = true;
		outcome = null;
		held = null;
		try {
			const next = readExposureReport(await camerasApi.setExposure(exposureChoiceBody(chosen)));
			if (!op.current()) return;
			take(next);
			outcome = 'saved';
		} catch (error) {
			if (!op.current()) return;
			outcome = exposureSaveFailure(error);
			held = cameraHoldText(error, $m);
			console.error('[Settings] The exposure was not saved:', error);
		}
		saving = false;
	}
</script>

{#if isAdmin && report}
	<div class="exposure-setting" data-exposure-setting>
		<div class="exposure-head">
			<span class="exposure-title" id="exposure-title">{$m.exposure_setting_title}</span>
			<span class="exposure-desc">{$m.exposure_setting_desc}</span>
		</div>
		{#if report.state === 'unsupported'}
			<p class="exposure-line" data-exposure-unsupported>{$m.exposure_unsupported}</p>
		{:else}
			{#if report.state === 'not_set'}
				<p class="exposure-line">{$m.exposure_setting_not_set}</p>
			{/if}
			{#if !anyChoices}
				<p class="exposure-line" data-exposure-no-choices>{$m.exposure_no_choices}</p>
			{:else}
				<div class="exposure-fields">
					{#each report.settable as key (key)}
						<label class="exposure-field">
							<span class="input-label">{settingName($m, key)}</span>
							<select class="input" bind:value={chosen[key]} disabled={saving}>
								<option value="">{$m.exposure_left_to_camera}</option>
								{#each options(key) as value (value)}
									<option {value}>{value}</option>
								{/each}
							</select>
						</label>
					{/each}
				</div>
				<div class="exposure-actions">
					<button class="btn btn-primary" onclick={save} disabled={saving}
						>{$m.exposure_save}</button
					>
					{#if outcome === 'saved'}
						<span class="exposure-outcome" role="status">{$m.exposure_saved}</span>
					{:else if outcome}
						<span class="exposure-outcome is-error" role="alert"
							>{held ??
								(outcome === 'refused'
									? $m.exposure_refused
									: outcome === 'no_choices'
										? $m.exposure_no_choices
										: $m.exposure_save_failed)}</span
						>
					{/if}
				</div>
				{#if staysAutomatic.length}
					<p class="exposure-line exposure-mark" data-exposure-automatic>
						{$m.exposure_stays_automatic(settingNames($m, staysAutomatic), staysAutomatic.length)}
					</p>
				{/if}
			{/if}
			{#if report.cameras.length}
				<ul class="exposure-cameras">
					{#each report.cameras as cam (cam.index)}
						{@const values = readValues($m, cam)}
						<li data-exposure-camera={cam.index}>
							<span class="exposure-cam-name">{cameraName($m, cam.role, cam.index)}</span>
							<span>{values.length ? values.join(' · ') : $m.exposure_camera_not_read}</span>
							{#if cam.differs.length}
								<span class="exposure-mark" data-exposure-differs
									>{$m.exposure_camera_differs(settingNames($m, cam.differs))}</span
								>
							{/if}
							{#if cam.unconfirmed.length}
								<span class="exposure-mark is-error" data-exposure-unconfirmed
									>{$m.exposure_camera_unconfirmed(settingNames($m, cam.unconfirmed))}</span
								>
							{/if}
						</li>
					{/each}
				</ul>
			{/if}
		{/if}
	</div>
{:else if isAdmin && failedRead}
	<div class="exposure-setting">
		<p class="exposure-line is-error" role="alert">{$m.exposure_read_failed}</p>
	</div>
{/if}
