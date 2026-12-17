<script lang="ts">
	// Login page. Before it opens a session it validates the role that
	// `/users/me` returns (NEH-117), and it tells bad credentials, a login
	// lockout, a deactivated account and an unreachable backend apart, so each
	// gets its own message, shown in the page's current language. The message
	// that the backend is unreachable is cleared when the unit's status is
	// answered.
	// The footer shows whether the backend answers: a health check on
	// arrival, and any answer to the unit's status (NEH-511), set it.
	// A saved user is sent on at once. With none, the page asks `/users/me`
	// once on arrival, with the cookie the browser has (stores/session.ts,
	// NEH-415): a 200 opens the session and sends the person on; a 401, or no
	// answer, leaves the form. After a sign-out in this browser, until the
	// next sign-in, nothing is asked and the form stays (the sign-out mark,
	// stores/signed-out.ts). A sign-in stops that check.
	// The page has no language picker: it is shown in the unit's language
	// (hooks.server.ts renders it so; on a client-side visit, after a sign-out,
	// the store is set from `/auth/setup/status`). A unit with no account yet
	// goes to the first-run wizard. While the backend gives no answer (a
	// failed request, a time limit, a 5xx from the backend or from nginx),
	// `/auth/setup/status` is asked again every 3 s until an answer arrives,
	// the page is left or a sign-in starts, so a kiosk that opens this page
	// before the backend is up still reaches the wizard (NEH-511). A sign-in
	// that ends without a session shows the form again and starts the asking
	// again. After a 4xx, an answer of another release, or an answer with
	// nothing in it, nothing more is asked. After sign-in, a person's stored
	// language is written to the cookie, and the dashboard is loaded in it; a
	// person with none is asked once, on this page, and the choice is stored
	// with PUT /users/me/language (NEH-336). A failure to store it does not
	// hold the sign-in back: the person goes on in the language chosen and is
	// asked again at the next sign-in. While a sign-in runs, and once it has
	// opened a session, the unit's language is never applied: its request is
	// aborted and its answer ignored, also after the page is gone. The
	// dashboard is loaded anew in the person's language only when this
	// browser kept the signed-in user (read back from storage); otherwise the
	// cookie and the language are set and the page goes on without a reload
	// (lib/language-switch.ts). The footer links to the credits page.
	// After a person's own password change the app ends the session and opens
	// this page with loginNotice set: the confirmation is shown above the form,
	// as a status region, and the notice is cleared when the page is left, so
	// it is shown for that one visit.
	// A quick-scan-only account (NEH-354) goes to the quick scan screen
	// instead of the dashboard (homeFor).
	//
	// Version: 0.5.0

	import { onDestroy, onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { ApiError, authApi, healthApi, usersApi, type User } from '$lib/api';
	import { classifyLoginError, describeLockout } from '$lib/login-error';
	import { authStore } from '$lib/stores/auth';
	import { checkSession, savedUser } from '$lib/stores/session';
	import { get } from 'svelte/store';
	import { m, locale, storeLanguage, isLocale, type Locale, type Messages } from '$lib/i18n';
	import { switchLanguage } from '$lib/language-switch';
	import { homeFor } from '$lib/unit-mode';
	import { pageLife, type Operation } from '$lib/page-life';
	import { dismissible, trapFocus } from '$lib/dialog';
	import { loginNotice } from '$lib/stores/login-notice';
	// The logo's descriptor follows the locale inside CaptuaLogo.
	import CaptuaLogo from '$lib/components/CaptuaLogo.svelte';

	let username = $state('');
	let password = $state('');
	let showPassword = $state(false);

	let isLoading = $state(false);
	// The message under the form, kept as a function of the catalogue so that
	// it follows the page's language (the unit's language can be applied
	// after a failed sign-in). `unavailable` marks the message that the
	// backend did not answer, which an answer to the unit's status clears.
	let shownError = $state<{ text: (msgs: Messages) => string; unavailable: boolean } | null>(null);
	const errorMessage = $derived(shownError ? shownError.text($m) : ''); // empty = no error
	function showError(text: (msgs: Messages) => string, unavailable = false) {
		shownError = { text, unavailable };
	}
	let isConnected = $state(false);

	let showForgotPopup = $state(false);

	// The question for a person with no language yet. Each name is in its own
	// language, whatever the page's.
	const LANGUAGES: { code: Locale; label: string }[] = [
		{ code: 'es', label: 'Español' },
		{ code: 'en', label: 'English' }
	];
	let askLanguage = $state(false);
	let savingLanguage = $state(false);

	// Each request's answer acts only while its operation is current
	// ($lib/page-life): the page is mounted and no newer one of its kind has
	// started. A sign-in stops the unit's status read.
	const life = pageLife();

	// The wait between two reads of the unit's status while the backend gives
	// no answer.
	const UNIT_RETRY_MS = 3_000;

	onDestroy(() => loginNotice.set(null));

	onMount(async () => {
		// A signed-in user has no reason to see the login form. A user saved
		// beside the sign-out mark is not one (stores/session.ts).
		if (savedUser()) {
			goto('/');
			return;
		}
		void followSession();
		void followUnit();
		await checkConnection();
	});

	// With no saved user, the cookie the browser has may still hold a session
	// (NEH-415): /users/me is asked once, and a 200 opens the session and
	// sends the person on, as for a saved user. A 401, or no answer, leaves the
	// form. A sign-in stops the check, so its answer cannot set a session or
	// navigate during the sign-in.
	async function followSession() {
		const op = life.begin('session');
		const outcome = await checkSession({ wait: false, signal: op.signal });
		if (op.current() && outcome.kind === 'valid') goto('/');
	}
	$effect(() => {
		if (isLoading) life.stop('session');
	});

	// A unit with no account goes to the wizard; otherwise the page takes the
	// unit's language. While the backend gives no answer (NEH-511) the status
	// is asked again every UNIT_RETRY_MS, until an answer arrives, the page is
	// left or a sign-in starts; handleLogin calls this again when a sign-in
	// ends without a session. An answer also marks the backend as connected in
	// the footer and clears a message that the backend is unavailable. Any
	// other failure of the request, and an answer with nothing in it (an empty
	// body, null), change nothing and end the asking.
	async function followUnit() {
		const op = life.begin('unit');
		let status: Awaited<ReturnType<typeof authApi.setupStatus>> | undefined;
		for (;;) {
			try {
				status = await authApi.setupStatus(op.signal);
				break;
			} catch (error) {
				// The page stays in the language the server rendered.
				if (!op.current() || !backendSilent(error)) return;
			}
			if (!(await pause(UNIT_RETRY_MS, op))) return;
		}
		if (!op.current()) return;
		// The backend answers: the footer says so, and a health check still
		// unanswered no longer decides it.
		life.stop('health');
		isConnected = true;
		if (shownError?.unavailable) shownError = null;
		if (typeof status !== 'object' || status === null) return;
		if (status.needs_setup) {
			goto('/setup');
			return;
		}
		const unitLanguage = status.default_language;
		if (isLocale(unitLanguage) && unitLanguage !== get(locale)) {
			locale.set(unitLanguage);
			document.documentElement.lang = unitLanguage;
		}
	}

	// No answer from the backend: the request failed or reached its time
	// limit, or the backend, or nginx in front of it, answered with a 5xx. A
	// 4xx is an answer, and so is one of another release (BackendChangedError,
	// which is no ApiError): neither is asked again.
	function backendSilent(error: unknown): boolean {
		if (error instanceof ApiError) return (error.status ?? 0) >= 500;
		if (error instanceof DOMException) return error.name === 'TimeoutError';
		return error instanceof TypeError;
	}

	// Resolves true after `ms`, or false as soon as `op` is no longer current.
	function pause(ms: number, op: Operation): Promise<boolean> {
		return new Promise((resolve) => {
			const onAbort = () => {
				clearTimeout(timer);
				resolve(false);
			};
			const timer = setTimeout(() => {
				op.signal.removeEventListener('abort', onAbort);
				resolve(op.current());
			}, ms);
			op.signal.addEventListener('abort', onAbort, { once: true });
		});
	}

	// Into the dashboard in `language`: the cookie is written, and the page
	// is loaded anew when it is not the language already shown.
	function enterIn(language: Locale) {
		const home = homeFor(authStore.getUser());
		if (language !== get(locale)) {
			switchLanguage(language, home);
			return;
		}
		storeLanguage(language);
		goto(home);
	}

	async function chooseLanguage(language: Locale) {
		if (savingLanguage) return;
		const op = life.begin('language');
		savingLanguage = true;
		try {
			const user = await usersApi.setMyLanguage(language);
			if (!op.current()) return;
			// Refused, and nothing changed, when the role is unknown.
			authStore.setSession(user);
		} catch (error) {
			if (!op.current()) return;
			console.error('[Login] Could not store the language:', error);
		}
		enterIn(language);
	}

	async function checkConnection() {
		const op = life.begin('health');
		try {
			await healthApi.check();
			if (!op.current()) return;
			isConnected = true;
		} catch {
			if (!op.current()) return;
			isConnected = false;
		}
	}

	// authStore.setSession checks the role before it opens a session, on
	// this path and every other (NEH-434). Without the check, a role the
	// frontend does not know gets in anyway and ends up deciding
	// navigation and camera permissions (NEH-117).
	//
	// A refused session has to be closed: the backend has already set the
	// cookie, and leaving it means a half-open session with a role the
	// app does not handle. `authApi.logout()` asks the backend to clear
	// the cookie and also removes any `auth_user` left over from an
	// earlier session. Resolves whether the session was opened.
	async function openSession(userData: User, op: Operation): Promise<boolean> {
		if (authStore.setSession(userData, { signIn: true })) return true;
		await authApi.logout();
		if (!op.current()) return false;
		console.error('[Login] Unrecognized role:', userData.role);
		showError((msgs) => msgs.login_error_unknown_role);
		return false;
	}

	// Bad credentials, a lockout, a deactivated account and an unreachable
	// backend each get their own message. The credentials message stays
	// generic, and it does not cover connection failures.
	async function showLoginFailure(error: unknown, credentialsChecked: boolean) {
		const failure = classifyLoginError(error, { credentialsChecked });
		if (failure === 'credentials') {
			showError((msgs) => msgs.login_error_bad_credentials);
		} else if (failure === 'throttled') {
			// The backend locks the account or this device after repeated
			// failures, says which in the detail code, and says for how long
			// in Retry-After (seconds).
			showError((msgs) => describeLockout(error, msgs).text);
		} else if (failure === 'inactive') {
			// The right password of an account an administrator set to Inactive.
			showError((msgs) => msgs.login_error_account_inactive);
		} else {
			showError((msgs) => msgs.login_error_backend_unavailable, true);
			// Keep the footer's connection dot consistent with the message.
			await checkConnection();
		}
	}

	async function handleLogin() {
		shownError = null;

		if (!username.trim() || !password.trim()) {
			showError((msgs) => msgs.login_error_fill_all_fields);
			return;
		}

		isLoading = true;
		life.stop('unit');
		const op = life.begin('signin');

		// Flipped once /auth/login returns 200, so a later failure can't be
		// reported as a bad password.
		let credentialsChecked = false;
		// A sign-in that ends without a session shows the form again, and the
		// unit's status is asked again (followUnit).
		let sessionOpened = false;

		try {
			// The backend answers with the httpOnly session cookie, which no
			// script reads; the browser sends it with every request after this.
			await authApi.login({
				username: username.trim(),
				password
			});
			if (!op.current()) return;
			credentialsChecked = true;

			// The role `/users/me` returns has to be in `USER_ROLES`
			// (stores/auth.ts). If the backend adds roles, that list is the only
			// place to add them — the role check validates against it.
			const userData = await usersApi.me();
			if (!op.current()) return;

			if (!(await openSession(userData, op))) return;
			sessionOpened = true;

			if (isLocale(userData.language)) enterIn(userData.language);
			else askLanguage = true;
		} catch (error) {
			if (!op.current()) return;
			await showLoginFailure(error, credentialsChecked);
			console.error('[Login] Error:', error);
		} finally {
			if (op.current()) {
				isLoading = false;
				if (!sessionOpened) void followUnit();
			}
		}
	}

	function handleForgotPassword() {
		showForgotPopup = true;
	}

	function closeForgotPopup() {
		showForgotPopup = false;
	}

	function handleKeydown(event: KeyboardEvent) {
		// The fields are not in a <form>, so Enter submits here, while the popup is closed.
		if (event.key === 'Enter' && !isLoading && !showForgotPopup && !askLanguage) {
			handleLogin();
		}
	}

	function togglePassword() {
		showPassword = !showPassword;
	}
</script>

<div class="login-wrapper s-routes-login-page" onkeydown={handleKeydown} role="main">
	<div class="login-card s-routes-login-page" class:is-loading={isLoading}>
		<div class="card-logo-area s-routes-login-page">
			<CaptuaLogo wordmark="descriptor" class="brand-logo" />
		</div>

		{#if $loginNotice === 'password_changed'}
			<div class="notice s-routes-login-page" role="status">
				<p class="notice-title s-routes-login-page">{$m.account_password_done_title}</p>
				<p class="notice-text s-routes-login-page">{$m.account_password_done}</p>
			</div>
		{/if}

		{#if askLanguage}
			<div class="form-area language-question s-routes-login-page">
				<h1 class="question-title s-routes-login-page">{$m.login_language_title}</h1>
				<p class="question-text s-routes-login-page">{$m.login_language_desc}</p>
				<div class="question-options s-routes-login-page">
					{#each LANGUAGES as lang (lang.code)}
						<button
							type="button"
							class="btn-login s-routes-login-page"
							lang={lang.code}
							onclick={() => chooseLanguage(lang.code)}
							disabled={savingLanguage}
						>
							{lang.label}
						</button>
					{/each}
				</div>
			</div>
		{:else}
			<div class="form-area s-routes-login-page">
				<div class="field-group s-routes-login-page">
					<label class="field-label s-routes-login-page" for="username"
						>{$m.common_username_label}</label
					>
					<div class="input-wrapper s-routes-login-page">
						<svg
							class="input-icon s-routes-login-page"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2"
						>
							<path class="s-routes-login-page" d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
							<circle class="s-routes-login-page" cx="12" cy="7" r="4" />
						</svg>
						<input
							id="username"
							type="text"
							class="input s-routes-login-page"
							class:input-error={errorMessage}
							placeholder={$m.login_username_placeholder}
							bind:value={username}
							disabled={isLoading}
							autocomplete="username"
							autocapitalize="none"
							autocorrect="off"
						/>
					</div>
				</div>

				<div class="field-group s-routes-login-page">
					<label class="field-label s-routes-login-page" for="password"
						>{$m.common_password_label}</label
					>
					<div class="input-wrapper s-routes-login-page">
						<svg
							class="input-icon s-routes-login-page"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2"
						>
							<rect class="s-routes-login-page" x="3" y="11" width="18" height="11" rx="2" ry="2" />
							<path class="s-routes-login-page" d="M7 11V7a5 5 0 0 1 10 0v4" />
						</svg>
						<input
							id="password"
							type={showPassword ? 'text' : 'password'}
							class="input input-with-action s-routes-login-page"
							class:input-error={errorMessage}
							placeholder={$m.login_password_placeholder}
							bind:value={password}
							disabled={isLoading}
							autocomplete="current-password"
						/>
						<button
							type="button"
							class="input-action-btn s-routes-login-page"
							onclick={togglePassword}
							aria-label={showPassword ? $m.common_hide_password : $m.common_show_password}
						>
							{#if showPassword}
								<!-- Crossed-out eye: the password is visible -->
								<svg
									class="s-routes-login-page"
									viewBox="0 0 24 24"
									fill="none"
									stroke="currentColor"
									stroke-width="2"
								>
									<path
										class="s-routes-login-page"
										d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"
									/>
									<path
										class="s-routes-login-page"
										d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"
									/>
									<line class="s-routes-login-page" x1="1" y1="1" x2="23" y2="23" />
								</svg>
							{:else}
								<!-- Open eye: the password is hidden -->
								<svg
									class="s-routes-login-page"
									viewBox="0 0 24 24"
									fill="none"
									stroke="currentColor"
									stroke-width="2"
								>
									<path
										class="s-routes-login-page"
										d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"
									/>
									<circle class="s-routes-login-page" cx="12" cy="12" r="3" />
								</svg>
							{/if}
						</button>
					</div>
				</div>

				<div class="row-options s-routes-login-page">
					<button
						type="button"
						class="forgot-link s-routes-login-page"
						onclick={handleForgotPassword}
						disabled={isLoading}
					>
						{$m.login_forgot_link}
					</button>
				</div>

				{#if errorMessage}
					<div class="alert alert-error s-routes-login-page" role="alert" aria-live="polite">
						<svg
							class="alert-icon s-routes-login-page"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2"
						>
							<circle class="s-routes-login-page" cx="12" cy="12" r="10" />
							<line class="s-routes-login-page" x1="4.93" y1="4.93" x2="19.07" y2="19.07" />
						</svg>
						<span class="s-routes-login-page">{errorMessage}</span>
					</div>
				{/if}

				<button
					type="button"
					class="btn-login s-routes-login-page"
					onclick={handleLogin}
					disabled={isLoading}
					aria-busy={isLoading}
				>
					<!-- The loading label is uppercase in the i18n catalogues, as in the design -->
					{isLoading ? $m.login_submit_loading : $m.login_submit}
				</button>
			</div>
			<!-- /form-area -->
		{/if}

		<div class="card-footer s-routes-login-page">
			<div class="connection-status s-routes-login-page">
				<span
					class="status-dot s-routes-login-page"
					class:success={isConnected}
					class:error={!isConnected}
				></span>
				<span class="status-text s-routes-login-page"
					>{isConnected ? $m.login_connected : $m.login_offline}</span
				>
			</div>
			<!-- Bilingual whatever the page's language, as in the first-run wizard. -->
			<a href="/credits?from=login" class="credits-link s-routes-login-page"
				>Credits / <span class="s-routes-login-page" lang="es">Créditos</span></a
			>
		</div>

		{#if isLoading}
			<div class="loading-overlay s-routes-login-page" aria-label={$m.common_loading} role="status">
				<div class="spinner s-routes-login-page"></div>
				<p class="loading-text s-routes-login-page">{$m.common_loading}</p>
			</div>
		{/if}
	</div>
	<!-- /login-card -->
</div>
<!-- /login-wrapper -->

<!-- The popup closes on its Close button, Escape, or a click outside the modal. -->
{#if showForgotPopup}
	<div
		class="popup-backdrop s-routes-login-page"
		use:dismissible={{ onDismiss: closeForgotPopup }}
		role="dialog"
		aria-modal="true"
		aria-label={$m.login_forgot_dialog_aria}
	>
		<div class="popup-card dialog-fit s-routes-login-page" use:trapFocus>
			<div class="popup-icon-wrapper s-routes-login-page">
				<svg
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
					class="popup-icon s-routes-login-page"
				>
					<circle class="s-routes-login-page" cx="12" cy="12" r="10" />
					<line class="s-routes-login-page" x1="12" y1="8" x2="12" y2="12" />
					<line class="s-routes-login-page" x1="12" y1="16" x2="12.01" y2="16" />
				</svg>
			</div>

			<h3 class="popup-title s-routes-login-page">{$m.login_forgot_title}</h3>

			<p class="popup-message s-routes-login-page">{$m.login_forgot_message}</p>

			<button type="button" class="popup-close-btn s-routes-login-page" onclick={closeForgotPopup}>
				{$m.common_close}
			</button>
		</div>
	</div>
{/if}
