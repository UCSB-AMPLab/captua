<script lang="ts">
	// A quick-scan-only account (NEH-354) opens the quick scan screen and the
	// sign-in pages only (opensPage): on any other page nothing of the page is
	// rendered and the browser is sent to /quick-scan, so the account never
	// sees the navigation, a project, a volume, Settings or the capture
	// screen, whatever address it opens. The backend refuses it those routes
	// besides (app/core/space_routes.py).
	//
	// Version: 0.5.0

	import '../app.css';
	import favicon from '$lib/assets/brand/captua-favicon.svg';
	import GuidedTour from '$lib/components/GuidedTour.svelte';
	import { locale } from '$lib/i18n';
	import { onMount } from 'svelte';
	import { browser } from '$app/environment';
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { initErrorCapture } from '$lib/bug-report/error-capture';
	import { authApi, healthApi } from '$lib/api';
	import { authStore } from '$lib/stores/auth';
	import { startSessionKeepalive } from '$lib/session-keepalive';
	import { startUnitWatch } from '$lib/unit-watch';
	import UnitNotAnswering from '$lib/components/UnitNotAnswering.svelte';
	import BackendChangedNotice from '$lib/components/BackendChangedNotice.svelte';
	import { homeFor, opensPage } from '$lib/unit-mode';

	let { children, data } = $props();

	// The signed-in role may not open this page: nothing of it is rendered.
	let refused = $derived(browser && !opensPage($authStore.user?.role, $page.url.pathname));
	$effect(() => {
		if (refused) goto(homeFor($authStore.user), { replaceState: true });
	});

	// Syncs the locale store with the cookie the server read. The language
	// changes only on a full reload (see `setLanguage` in `$lib/i18n`), so
	// setting it once per load is enough.
	locale.set(data.locale);
	onMount(() => {
		initErrorCapture();
	});

	// Renews the session while someone uses the interface (NEH-355). Here
	// rather than in the dashboard layout so that every signed-in page has it,
	// the capture screen (/live-preview) included, which is outside that layout.
	onMount(() =>
		startSessionKeepalive({
			target: window,
			renew: () => authApi.refreshSession(),
			isSignedIn: () => authStore.isAuthenticated()
		})
	);

	// Watches whether the unit answers (NEH-186, lib/unit-watch.ts), on every
	// page, the login and set-up pages included: neither keeps asking for the
	// health itself (the login page asks once, for its connection line). The
	// update page's own answer reloads the page; any other failure only
	// raises the banner below.
	onMount(() =>
		startUnitWatch({
			probe: (signal) => healthApi.probe(signal),
			reload: () => window.location.reload(),
			doc: document
		})
	);
</script>

<svelte:head>
	<!-- Green on a light browser theme, ivory on a dark one (the SVG's own
       prefers-color-scheme rule). -->
	<link rel="icon" type="image/svg+xml" href={favicon} />
</svelte:head>

<!-- First in the page flow, above every page, while the unit is not
     answering (NEH-186). -->
<UnitNotAnswering />

{#if !refused}
	{@render children?.()}
{/if}

<!-- Over every page once an answer of another release of Captua has been
     refused (lib/backend-version.ts): the page sends nothing more, and its one
     button reloads it. -->
<BackendChangedNotice />

<!-- The guided tour is mounted here, once, so that it survives route
     changes: its steps live on three different screens (NEH-95). -->
<GuidedTour />
