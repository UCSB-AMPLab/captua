<script lang="ts">
	// ============================================================================
	// Exchanging the odd and even pages of a volume (NEH-408): the dialog the
	// volume page opens from the administrator's button in its toolbar, beside
	// the export (RightToolbar), in two steps, as freeing space has. The page
	// calls open(); the focus goes back to the button that opened it. The first step says
	// what the exchange does and when to use it; the second reads the counts
	// (GET /collections/{id}/exchange-pages) and asks for the confirmation, or
	// shows the refusal the exchange would meet (a volume in review first of
	// all). The result gives the counts, says that the cameras may still be
	// assigned to the wrong pages, with a link to the camera check, and says
	// when Captua could not annotate the volume's manifest file.
	//
	// The page offers it to administrators only; the backend refuses both
	// routes to anyone else (allow_admin in app/api/collections.py). After an
	// exchange, onExchanged names the volume it was made on, and the page
	// reads its records again, so the pages are shown exchanged. Texts are in
	// page-exchange.ts.
	// ============================================================================
	//
	// Version: 0.5.0

	import { collectionsApi, type ExchangePagesPlan, type ExchangePagesResult } from '$lib/api';
	import { m } from '$lib/i18n';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
	import {
		countsText,
		exchangeErrorText,
		hasPagesToExchange,
		manifestNote,
		refusalText
	} from '$lib/page-exchange';

	let {
		collectionId,
		onExchanged,
		returnTo
	}: {
		collectionId: number;
		/** The control that takes the focus back when the one that opened the dialog cannot. */
		returnTo?: () => HTMLElement | null | undefined;
		/** After an exchange, with the volume it was made on: the page reads its records again. */
		onExchanged: (collectionId: number) => void;
	} = $props();

	type Step =
		| { kind: 'intro' }
		| { kind: 'reading' }
		| { kind: 'confirm'; plan: ExchangePagesPlan }
		| { kind: 'working'; plan: ExchangePagesPlan }
		| { kind: 'done'; result: ExchangePagesResult }
		| { kind: 'error'; text: string };

	let step = $state<Step | null>(null);
	// Each read and each close takes a new number, so an answer for a dialog
	// closed meanwhile changes nothing.
	let generation = 0;

	let busy = $derived(step?.kind === 'reading' || step?.kind === 'working');

	/** Open the dialog at its first step. */
	export function open() {
		generation += 1;
		step = { kind: 'intro' };
	}

	function close() {
		if (step?.kind === 'working') return;
		generation += 1;
		step = null;
	}

	async function readPlan() {
		const mine = ++generation;
		step = { kind: 'reading' };
		try {
			const plan = await collectionsApi.exchangePagesPlan(collectionId);
			if (mine === generation) step = { kind: 'confirm', plan };
		} catch (err) {
			console.error('[ExchangePages] The counts could not be read:', err);
			if (mine === generation) step = { kind: 'error', text: exchangeErrorText(err, $m) };
		}
	}

	async function exchange(plan: ExchangePagesPlan) {
		const forId = collectionId;
		const mine = ++generation;
		step = { kind: 'working', plan };
		try {
			const result = await collectionsApi.exchangePages(forId);
			onExchanged(forId);
			if (mine === generation) step = { kind: 'done', result };
		} catch (err) {
			console.error('[ExchangePages] Refused:', err);
			if (mine === generation) step = { kind: 'error', text: exchangeErrorText(err, $m) };
		}
	}
</script>

{#if step}
	<div class="exchange-pages-backdrop" use:toBody use:dismissible={{ onDismiss: close }}>
		<div
			class="exchange-pages-card"
			role="dialog"
			aria-modal="true"
			aria-labelledby="exchange-pages-title"
			aria-busy={busy}
			use:trapFocus={{ returnTo }}
		>
			{#if step.kind === 'intro'}
				<h3 class="exchange-pages-title" id="exchange-pages-title">{$m.pgx_title}</h3>
				<p class="exchange-pages-body">{$m.pgx_when}</p>
				<p class="exchange-pages-body">{$m.pgx_what}</p>
				<div class="exchange-pages-actions">
					<button type="button" class="btn btn-ghost" onclick={close}>{$m.common_cancel}</button>
					<button type="button" class="btn btn-primary" onclick={readPlan}>{$m.pgx_continue}</button
					>
				</div>
			{:else if step.kind === 'reading'}
				<h3 class="exchange-pages-title" id="exchange-pages-title">{$m.pgx_title}</h3>
				<p class="exchange-pages-body exchange-pages-muted" role="status">{$m.pgx_reading}</p>
			{:else if step.kind === 'confirm' || step.kind === 'working'}
				{@const plan = step.plan}
				<h3 class="exchange-pages-title" id="exchange-pages-title">
					{plan.refusal ? $m.pgx_err_title : $m.pgx_question}
				</h3>
				{#if plan.refusal}
					<p class="exchange-pages-body" role="alert">{refusalText(plan.refusal.code, $m)}</p>
				{:else if !hasPagesToExchange(plan)}
					<p class="exchange-pages-body">{$m.pgx_nothing}</p>
				{:else}
					<p class="exchange-pages-body">{countsText(plan, $m)}</p>
				{/if}
				{#if step.kind === 'working'}
					<p class="exchange-pages-body exchange-pages-muted" role="status">{$m.pgx_working}</p>
				{/if}
				<div class="exchange-pages-actions">
					<button type="button" class="btn btn-ghost" onclick={close} disabled={busy}>
						{plan.refusal || !hasPagesToExchange(plan) ? $m.common_close : $m.common_cancel}
					</button>
					{#if !plan.refusal && hasPagesToExchange(plan)}
						<button
							type="button"
							class="btn btn-primary"
							onclick={() => exchange(plan)}
							disabled={busy}>{$m.pgx_confirm}</button
						>
					{/if}
				</div>
			{:else if step.kind === 'done'}
				{@const note = manifestNote(step.result, $m)}
				<h3 class="exchange-pages-title" id="exchange-pages-title">{$m.pgx_done_title}</h3>
				<p class="exchange-pages-body" role="status">{countsText(step.result, $m, true)}</p>
				<p class="exchange-pages-body">{$m.pgx_cameras_note}</p>
				{#if note}
					<p class="exchange-pages-body exchange-pages-warning">{note}</p>
				{/if}
				<div class="exchange-pages-actions">
					<button type="button" class="btn btn-ghost" onclick={close}>{$m.common_close}</button>
					<a class="btn btn-primary" href="/live-preview?check=1">{$m.camcheck_open}</a>
				</div>
			{:else}
				<h3 class="exchange-pages-title" id="exchange-pages-title">{$m.pgx_err_title}</h3>
				<p class="exchange-pages-body" role="alert">{step.text}</p>
				<div class="exchange-pages-actions">
					<button type="button" class="btn btn-ghost" onclick={close}>{$m.common_close}</button>
				</div>
			{/if}
		</div>
	</div>
{/if}
