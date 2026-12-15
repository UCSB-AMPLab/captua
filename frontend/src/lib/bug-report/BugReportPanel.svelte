<script lang="ts">
	// Version: 0.5.0

	import { onMount } from 'svelte';
	import { m } from '$lib/i18n';
	import { dismissible } from '$lib/dialog';
	import { captureContext } from './context';
	import { getRecentErrors } from './error-capture';
	import { buildIssueBody, type BugReportForm, type AttachOptions } from './build-issue-body';
	import { buildIssueUrl } from './build-issue-url';

	let { onClose }: { onClose: () => void } = $props();

	let whatHappened = $state('');
	let expected = $state('');
	let steps = $state('');
	let attachContext = $state(true);
	let attachErrors = $state(true);
	let showAttach = $state(false);
	let triedSubmit = $state(false);

	// Captured once, when the panel opens.
	const ctx = captureContext();
	const errors = getRecentErrors();

	let whatValid = $derived(whatHappened.trim().length >= 10);

	function submit() {
		triedSubmit = true;
		if (!whatValid) return;
		const form: BugReportForm = { whatHappened, expected, steps };
		const attach: AttachOptions = { context: attachContext, errors: attachErrors };
		const body = buildIssueBody(form, ctx, errors, attach);
		const title = whatHappened.trim().slice(0, 80);
		const url = buildIssueUrl(title, body);
		const win = window.open(url, '_blank');
		if (!win) window.location.href = url;
		onClose();
	}

	// NEH-220: role="dialog" promises the focus lives in here, so move it in on
	// open and hand it back to whatever opened the modal on close.
	let dialogEl = $state<HTMLDivElement | null>(null);

	onMount(() => {
		const previouslyFocused = document.activeElement as HTMLElement | null;
		dialogEl?.focus();
		return () => previouslyFocused?.focus();
	});
</script>

<!-- Escape and a click on the backdrop close the panel (dismissible). -->
<div
	class="bug-backdrop s-lib-bug-report-bug-report-panel"
	use:dismissible={{ onDismiss: onClose }}
>
	<div
		class="bug-card s-lib-bug-report-bug-report-panel"
		bind:this={dialogEl}
		role="dialog"
		aria-modal="true"
		aria-labelledby="bug-report-title"
		tabindex="-1"
	>
		<div class="bug-header s-lib-bug-report-bug-report-panel">
			<h3 class="bug-title s-lib-bug-report-bug-report-panel" id="bug-report-title">
				{$m.bug_report_title}
			</h3>
			<button
				class="bug-close s-lib-bug-report-bug-report-panel"
				onclick={onClose}
				aria-label={$m.common_close}
			>
				<span class="material-symbols-outlined icon-md s-lib-bug-report-bug-report-panel"
					>close</span
				>
			</button>
		</div>
		<p class="bug-desc s-lib-bug-report-bug-report-panel">{$m.bug_report_desc}</p>

		<label class="bug-label s-lib-bug-report-bug-report-panel" for="bug-what"
			>{$m.bug_field_what} *</label
		>
		<textarea
			id="bug-what"
			class="bug-input s-lib-bug-report-bug-report-panel"
			rows="3"
			bind:value={whatHappened}
			placeholder={$m.bug_field_what_ph}
		></textarea>
		{#if triedSubmit && !whatValid}
			<p class="bug-error s-lib-bug-report-bug-report-panel">{$m.bug_min_chars}</p>
		{/if}

		<label class="bug-label s-lib-bug-report-bug-report-panel" for="bug-expected"
			>{$m.bug_field_expected}
			<span class="bug-optional s-lib-bug-report-bug-report-panel">({$m.bug_field_optional})</span
			></label
		>
		<textarea
			id="bug-expected"
			class="bug-input s-lib-bug-report-bug-report-panel"
			rows="2"
			bind:value={expected}
		></textarea>

		<label class="bug-label s-lib-bug-report-bug-report-panel" for="bug-steps"
			>{$m.bug_field_steps}
			<span class="bug-optional s-lib-bug-report-bug-report-panel">({$m.bug_field_optional})</span
			></label
		>
		<textarea
			id="bug-steps"
			class="bug-input s-lib-bug-report-bug-report-panel"
			rows="2"
			bind:value={steps}
		></textarea>

		<button
			type="button"
			class="bug-attach-toggle s-lib-bug-report-bug-report-panel"
			onclick={() => (showAttach = !showAttach)}
		>
			<span class="material-symbols-outlined icon-sm s-lib-bug-report-bug-report-panel"
				>{showAttach ? 'expand_less' : 'expand_more'}</span
			>
			{$m.bug_attach_title}
		</button>
		{#if showAttach}
			<div class="bug-attach s-lib-bug-report-bug-report-panel">
				<label class="bug-check s-lib-bug-report-bug-report-panel"
					><input
						class="s-lib-bug-report-bug-report-panel"
						type="checkbox"
						bind:checked={attachContext}
					/>
					{$m.bug_attach_context}</label
				>
				<label class="bug-check s-lib-bug-report-bug-report-panel"
					><input
						class="s-lib-bug-report-bug-report-panel"
						type="checkbox"
						bind:checked={attachErrors}
					/>
					{$m.bug_attach_errors}</label
				>
			</div>
		{/if}

		<div class="bug-actions s-lib-bug-report-bug-report-panel">
			<button class="btn btn-secondary s-lib-bug-report-bug-report-panel" onclick={onClose}
				>{$m.common_cancel}</button
			>
			<button class="btn btn-primary s-lib-bug-report-bug-report-panel" onclick={submit}>
				<span class="material-symbols-outlined icon-sm s-lib-bug-report-bug-report-panel"
					>open_in_new</span
				>
				{$m.bug_submit}
			</button>
		</div>
	</div>
</div>
