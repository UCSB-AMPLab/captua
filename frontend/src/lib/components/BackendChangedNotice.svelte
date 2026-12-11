<script lang="ts">
	// The notice for a page whose unit now runs another release of Captua: an
	// answer that does not state this build's release has been refused
	// (lib/backend-version.ts, `backendChanged`), and the page sends nothing
	// more until it is reloaded. It covers the whole page, above dialogs and
	// above the banner for a unit that is not answering, which stays away
	// meanwhile, and offers one button, which reloads the page. Nothing else
	// closes it: neither Escape nor a click outside it.
	//
	// The root layout renders it, so it shows on every page: the dashboard,
	// the capture screen, the quick scan screen on the kiosk, the sign-in and
	// set-up pages. It is moved to <body>, as the other blocking states are,
	// so that no stacking context of the page can cover it. It uses the
	// blocking-dialog classes of src/styles (the export progress dialog's).
	//
	// While it shows, every other child of <body> is inert: the page's root,
	// the dialogs moved to <body>, and whatever is added there meanwhile. A
	// dialog left open underneath keeps its own Tab handler on the window
	// (keepTabInButtons, trapFocus), and the browser ignores that handler's
	// focus() on an inert control, so the focus stays on Reload, and Enter
	// and clicks reach nothing else. Children that were inert before stay so
	// when the notice goes; the others are made interactive again.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { backendChanged } from '$lib/backend-version';
	import { toBody, trapFocus } from '$lib/dialog';

	let { onReload = () => window.location.reload() }: { onReload?: () => void } = $props();

	// Makes every other child of <body> inert while `node`, a child of <body>
	// itself, is on the page.
	function inertRest(node: HTMLElement) {
		const made: HTMLElement[] = [];
		const cover = (el: Element) => {
			if (el === node || !(el instanceof HTMLElement) || el.inert) return;
			el.inert = true;
			made.push(el);
		};
		for (const el of document.body.children) cover(el);
		const watch = new MutationObserver((changes) => {
			for (const change of changes)
				change.addedNodes.forEach((n) => n instanceof Element && cover(n));
		});
		watch.observe(document.body, { childList: true });
		return {
			destroy() {
				watch.disconnect();
				for (const el of made) el.inert = false;
			}
		};
	}
</script>

{#if $backendChanged}
	<div
		class="export-modal-backdrop backend-changed-backdrop"
		data-backend-changed
		use:toBody
		use:inertRest
	>
		<div
			class="export-modal-card dialog-fit"
			role="alertdialog"
			aria-modal="true"
			aria-labelledby="backend-changed-title"
			aria-describedby="backend-changed-body"
			use:trapFocus
		>
			<h3 class="export-modal-title" id="backend-changed-title">{$m.backend_changed_title}</h3>
			<p class="export-modal-subtitle" id="backend-changed-body">{$m.backend_changed_body}</p>
			<div class="export-modal-actions">
				<button type="button" class="btn btn-primary" onclick={() => onReload()}
					>{$m.unit_not_answering_reload}</button
				>
			</div>
		</div>
	</div>
{/if}
