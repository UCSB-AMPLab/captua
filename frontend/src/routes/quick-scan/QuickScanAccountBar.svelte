<script lang="ts">
	// The quick scan screen's header controls for a quick-scan-only account
	// (NEH-354), which has no dashboard to go back to: the person's language,
	// and the account menu (UserMenu) with Change password and Sign out. The
	// menu offers no Help and no Shut down or Restart to this account
	// (AccountMenu, hasPowerControl).
	//
	// A language is stored with the account (PUT /users/me/language) and
	// applied as Settings > Language applies it (switchLanguage): the page is
	// loaded again in it, or set in place when this browser could not keep
	// the signed-in user. A refusal or a failure leaves the language as it
	// was, with one line saying so.
	//
	// Version: 0.5.0

	import { m, locale, type Locale } from '$lib/i18n';
	import { usersApi } from '$lib/api';
	import { authStore, isUserRole } from '$lib/stores/auth';
	import { switchLanguage } from '$lib/language-switch';
	import UserMenu from '$lib/components/UserMenu.svelte';

	// Each name is in its own language, whatever the page's.
	const LANGUAGES: { code: Locale; label: string }[] = [
		{ code: 'es', label: 'Español' },
		{ code: 'en', label: 'English' }
	];

	let saving = $state(false);
	let failed = $state(false);

	async function choose(code: Locale) {
		if (saving || code === $locale) return;
		saving = true;
		failed = false;
		try {
			const user = await usersApi.setMyLanguage(code);
			const current = authStore.getUser();
			if (current) {
				authStore.setSession({
					...current,
					...(isUserRole(user?.role) ? user : {}),
					language: code
				});
			}
			switchLanguage(code);
		} catch {
			failed = true;
		} finally {
			saving = false;
		}
	}
</script>

<div class="qs-account">
	<div class="qs-languages" role="group" aria-label={$m.qs_language}>
		{#each LANGUAGES as lang (lang.code)}
			<button
				type="button"
				class="qs-language"
				lang={lang.code}
				class:active={$locale === lang.code}
				aria-pressed={$locale === lang.code}
				disabled={saving}
				onclick={() => choose(lang.code)}
			>
				{lang.label}
			</button>
		{/each}
	</div>
	<UserMenu label={$m.qs_account} />
</div>
{#if failed}
	<p class="qs-message" role="alert">{$m.config_language_error}</p>
{/if}
