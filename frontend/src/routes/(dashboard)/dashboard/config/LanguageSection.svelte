<script lang="ts">
	// Settings > Language (NEH-336). Every role changes their own language:
	// PUT /users/me/language stores it with the account, so it follows the
	// person to any device they sign in from, and `switchLanguage` writes the
	// cookie and reloads the page in it, or applies it in place when this
	// browser could not keep the signed-in user ($lib/language-switch.ts); the
	// session stays open. An
	// administrator also sets the unit's language, the one the sign-in page is
	// shown in, with PUT /system/unit; the answer replaces the unit's state and
	// nothing reloads. A refusal or a failure leaves the choice as it was, with
	// one line saying so.

	import { m, locale, type Locale } from '$lib/i18n';
	import { pageLife } from '$lib/page-life';
	import { switchLanguage } from '$lib/language-switch';
	import { usersApi, systemApi } from '$lib/api';
	import { authStore, isUserRole } from '$lib/stores/auth';
	import { ensureUnit, opensUnitSettings, unitState, writeUnit } from '$lib/unit-mode';

	let { role }: { role: string | null } = $props();

	// Each name is in its own language, whatever the page's.
	const LANGUAGES: { code: Locale; label: string }[] = [
		{ code: 'es', label: 'Español' },
		{ code: 'en', label: 'English' }
	];

	let isAdmin = $derived(opensUnitSettings(role));
	let unitLanguage = $derived($unitState?.defaultLanguage ?? null);

	let savingMine = $state(false);
	let savingUnit = $state(false);
	let mineError = $state(false);
	let unitError = $state(false);
	// An answer acts on the page only while its operation is current
	// ($lib/page-life): not after the section is gone. The unit's state takes a
	// PUT's answer in the store (writeUnit), whatever the page does.
	const life = pageLife();

	$effect(() => {
		if (isAdmin) ensureUnit();
	});

	async function chooseMine(code: Locale) {
		if (savingMine || code === $locale) return;
		const op = life.begin('mine');
		savingMine = true;
		mineError = false;
		try {
			const user = await usersApi.setMyLanguage(code);
			if (!op.current()) return;
			const current = authStore.getUser();
			if (current) {
				authStore.setSession({
					...current,
					...(isUserRole(user?.role) ? user : {}),
					language: code
				});
			}
			switchLanguage(code);
			savingMine = false;
		} catch {
			if (!op.current()) return;
			mineError = true;
			savingMine = false;
		}
	}

	async function chooseUnit(code: Locale) {
		if (savingUnit || code === unitLanguage) return;
		const op = life.begin('unit');
		savingUnit = true;
		unitError = false;
		try {
			await writeUnit(() => systemApi.setUnit({ defaultLanguage: code }));
			if (!op.current()) return;
		} catch {
			if (!op.current()) return;
			unitError = true;
		}
		savingUnit = false;
	}
</script>

<div class="config-section s-routes-dashboard-config-language-section">
	<h2 class="section-title s-routes-dashboard-config-language-section">
		{$m.config_section_language}
	</h2>
	<div class="config-card s-routes-dashboard-config-language-section">
		<div class="config-row s-routes-dashboard-config-language-section">
			<div class="row-info s-routes-dashboard-config-language-section">
				<span class="row-label s-routes-dashboard-config-language-section" id="language-mine-label"
					>{$m.config_language_mine_label}</span
				>
				<span class="row-desc s-routes-dashboard-config-language-section"
					>{$m.config_language_mine_desc}</span
				>
				{#if mineError}
					<span class="row-error s-routes-dashboard-config-language-section" role="alert"
						>{$m.config_language_error}</span
					>
				{/if}
			</div>
			<div
				class="lang-options s-routes-dashboard-config-language-section"
				role="group"
				aria-labelledby="language-mine-label"
			>
				{#each LANGUAGES as lang (lang.code)}
					<button
						type="button"
						class="lang-option s-routes-dashboard-config-language-section"
						lang={lang.code}
						class:active={$locale === lang.code}
						aria-pressed={$locale === lang.code}
						disabled={savingMine}
						onclick={() => chooseMine(lang.code)}
					>
						{lang.label}
					</button>
				{/each}
			</div>
		</div>

		{#if isAdmin}
			<div class="config-row s-routes-dashboard-config-language-section">
				<div class="row-info s-routes-dashboard-config-language-section">
					<span
						class="row-label s-routes-dashboard-config-language-section"
						id="language-unit-label">{$m.config_language_unit_label}</span
					>
					<span class="row-desc s-routes-dashboard-config-language-section"
						>{$m.config_language_unit_desc}</span
					>
					{#if unitError}
						<span class="row-error s-routes-dashboard-config-language-section" role="alert"
							>{$m.config_language_error}</span
						>
					{/if}
				</div>
				<div
					class="lang-options s-routes-dashboard-config-language-section"
					role="group"
					aria-labelledby="language-unit-label"
				>
					{#each LANGUAGES as lang (lang.code)}
						<button
							type="button"
							class="lang-option s-routes-dashboard-config-language-section"
							lang={lang.code}
							class:active={unitLanguage === lang.code}
							aria-pressed={unitLanguage === lang.code}
							disabled={savingUnit || unitLanguage === null}
							onclick={() => chooseUnit(lang.code)}
						>
							{lang.label}
						</button>
					{/each}
				</div>
			</div>
		{/if}
	</div>
</div>
