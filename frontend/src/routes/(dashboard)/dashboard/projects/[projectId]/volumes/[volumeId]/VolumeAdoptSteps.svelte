<script lang="ts" module>
	import type { AdoptPlan, Volume } from '$lib/api';
	import type { AppliedSummary } from '$lib/adoption';

	export type Target = { id: number; name: string };
	export type Step =
		| { kind: 'choose'; candidates: Volume[] | null }
		| { kind: 'planning'; target: Target }
		| { kind: 'plan'; target: Target; plan: AdoptPlan }
		| { kind: 'refused'; target: Target; codes: string[] }
		| { kind: 'running'; target: Target; plan: AdoptPlan }
		// The POST's answer was lost: the unit is being asked; `retry` once the lookup failed.
		| { kind: 'checking'; target: Target; plan: AdoptPlan | null; retry: boolean }
		// `summary` null: the move landed, and the unit's record has no counts.
		| { kind: 'done'; target: Target; summary: AppliedSummary | null }
		// `blocked`: left half done, and recovery could not settle it (halfMovedAdvice).
		| { kind: 'failed'; restored: boolean | null; blocked?: boolean };
</script>

<script lang="ts">
	// The steps inside the adoption dialog of VolumeAdoptActions.svelte, which
	// holds the dialog's card, its state and every action: choosing the
	// volume from Fisqua, the plan with its new names, the plan's refusals,
	// the working state while the move runs or its outcome is asked for, the
	// result with the offer to delete the emptied volume, and a failure. The
	// buttons call back into VolumeAdoptActions; the chosen volume is bound to
	// it. The elements keep VolumeAdoptActions' scope class.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { newNames, refusalLines } from '$lib/adoption';

	let {
		step,
		chosen = $bindable(),
		refusedLookup,
		volumeName,
		onClose,
		onStartPlan,
		onRun,
		onRetry,
		onOfferDelete
	}: {
		step: Step;
		/** The volume picked in the choose step. */
		chosen: number | null;
		/** The lookup was refused: the working state shows no spinner. */
		refusedLookup: boolean;
		volumeName: string;
		onClose: () => void;
		onStartPlan: () => void;
		onRun: () => void;
		onRetry: () => void;
		onOfferDelete: () => void;
	} = $props();

	let names = $derived({
		source: volumeName,
		target: 'target' in step ? step.target.name : ''
	});
	let planNames = $derived(step.kind === 'plan' ? newNames(step.plan) : null);
	let refused = $derived(step.kind === 'refused' ? refusalLines(step.codes, names, $m) : []);

	function planSummary(plan: AdoptPlan, target: string): string {
		const sets = plan.colour_card_set_ids.length;
		return sets > 0
			? $m.adopt_plan_summary(plan.records, plan.renames_count, sets, volumeName, target)
			: $m.adopt_plan_summary_no_sets(plan.records, plan.renames_count, volumeName, target);
	}

	function doneSummary(summary: AppliedSummary, target: string): string {
		return summary.colourCardSets > 0
			? $m.adopt_done_summary(
					summary.records,
					summary.images,
					summary.colourCardSets,
					volumeName,
					target
				)
			: $m.adopt_done_summary_no_sets(summary.records, summary.images, volumeName, target);
	}
</script>

{#if step.kind === 'choose'}
	<h3
		id="adopt-dialog-title"
		class="offsite-dialog-title s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		{$m.adopt_target_heading}
	</h3>
	{#if step.candidates === null}
		<div
			class="offsite-dialog-wait s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			role="status"
		>
			<div
				class="spinner s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
				aria-hidden="true"
			></div>
			<p
				class="offsite-dialog-body s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			>
				{$m.common_loading_ellipsis}
			</p>
		</div>
	{:else if step.candidates.length === 0}
		<p
			class="offsite-dialog-body s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		>
			{$m.adopt_target_empty}
		</p>
	{:else}
		<p
			class="offsite-dialog-body offsite-dialog-muted s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		>
			{$m.adopt_target_desc}
		</p>
		<div
			class="adopt-targets s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			role="radiogroup"
			aria-labelledby="adopt-dialog-title"
		>
			{#each step.candidates as c (c.id)}
				<label
					class="adopt-target s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
				>
					<input
						class="s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
						type="radio"
						name="adopt-target"
						value={c.id}
						bind:group={chosen}
					/>
					<span
						class="adopt-target-text s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
					>
						<span
							class="adopt-target-name s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
							>{c.name}</span
						>
						{#if c.filename_stem}
							<span
								class="adopt-target-stem s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
								>{c.filename_stem}</span
							>
						{/if}
					</span>
				</label>
			{/each}
		</div>
	{/if}
	<div
		class="offsite-dialog-actions s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		<button
			class="btn btn-ghost s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			onclick={onClose}>{$m.common_cancel}</button
		>
		{#if step.candidates && step.candidates.length > 0}
			<button
				class="btn btn-primary s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
				onclick={onStartPlan}
				disabled={chosen === null}>{$m.focus_continue}</button
			>
		{/if}
	</div>
{:else if step.kind === 'planning'}
	<h3
		id="adopt-dialog-title"
		class="offsite-dialog-title s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		{$m.adopt_plan_heading}
	</h3>
	<div
		class="offsite-dialog-wait s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		role="status"
	>
		<div
			class="spinner s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			aria-hidden="true"
		></div>
		<p
			class="offsite-dialog-body s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		>
			{$m.common_loading_ellipsis}
		</p>
	</div>
	<div
		class="offsite-dialog-actions s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		<button
			class="btn btn-ghost s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			onclick={onClose}>{$m.common_cancel}</button
		>
	</div>
{:else if step.kind === 'plan' && planNames}
	<h3
		id="adopt-dialog-title"
		class="offsite-dialog-title s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		{$m.adopt_plan_heading}
	</h3>
	<p
		class="offsite-dialog-body s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		{planSummary(step.plan, step.target.name)}
	</p>
	{#if step.plan.project_changes}
		<p
			class="offsite-dialog-body s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		>
			{$m.adopt_plan_project(volumeName, step.target.name)}
		</p>
	{/if}
	{#if planNames.names.length > 0}
		<p
			class="offsite-dialog-body adopt-strong s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		>
			{$m.adopt_plan_new_names}
		</p>
		<ul
			class="offsite-dialog-list adopt-names s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		>
			{#each planNames.names as name (name)}
				<li class="s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions">
					{name}
				</li>
			{/each}
			{#if planNames.more > 0}
				<li class="s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions">
					{$m.fisqua_more(planNames.more)}
				</li>
			{/if}
		</ul>
	{/if}
	<p
		class="offsite-dialog-body offsite-dialog-muted s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		{$m.adopt_plan_next}
	</p>
	<p
		class="offsite-dialog-body offsite-dialog-muted s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		{$m.adopt_plan_old_copies}
	</p>
	<div
		class="offsite-dialog-actions s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		<button
			class="btn btn-ghost s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			onclick={onClose}>{$m.common_cancel}</button
		>
		<button
			class="btn btn-primary s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			onclick={onRun}>{$m.adopt_plan_confirm}</button
		>
	</div>
{:else if step.kind === 'refused'}
	<h3
		id="adopt-dialog-title"
		class="offsite-dialog-title error s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		<span
			class="material-symbols-outlined s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			aria-hidden="true">error</span
		>
		{$m.adopt_refused_title}
	</h3>
	<p
		class="offsite-dialog-body s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		role="alert"
	>
		{$m.adopt_refused_unchanged}
	</p>
	{#if refused.length > 0}
		<ul
			class="adopt-refusals s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		>
			{#each refused as r (r.text)}
				<li class="s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions">
					{r.text}
					{#if r.advice}<span
							class="adopt-advice s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
							>{r.advice}</span
						>{/if}
				</li>
			{/each}
		</ul>
	{/if}
	<div
		class="offsite-dialog-actions s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		<button
			class="btn btn-ghost s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			onclick={onClose}>{$m.common_cancel}</button
		>
		<button
			class="btn btn-primary s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			disabled>{$m.adopt_plan_confirm}</button
		>
	</div>
{:else if step.kind === 'running' || step.kind === 'checking'}
	<h3
		id="adopt-dialog-title"
		class="offsite-dialog-title s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		{$m.adopt_action}
	</h3>
	<div
		class="offsite-dialog-wait s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		role="status"
	>
		{#if !refusedLookup}<div
				class="spinner s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
				aria-hidden="true"
			></div>{/if}
		<p
			class="offsite-dialog-body s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		>
			{step.plan ? planSummary(step.plan, step.target.name) : $m.common_loading_ellipsis}
		</p>
	</div>
	{#if step.kind === 'checking' && step.retry}
		<div
			class="offsite-dialog-actions s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		>
			<button
				class="btn btn-ghost s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
				onclick={onClose}>{$m.common_close}</button
			>
			<button
				class="btn btn-primary s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
				onclick={onRetry}>{$m.common_retry}</button
			>
		</div>
	{/if}
{:else if step.kind === 'done'}
	<h3
		id="adopt-dialog-title"
		class="offsite-dialog-title success s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		<span
			class="material-symbols-outlined s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			aria-hidden="true">check_circle</span
		>
		{$m.adopt_done_heading}
	</h3>
	{#if step.summary}
		<p
			class="offsite-dialog-body s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			role="status"
		>
			{doneSummary(step.summary, step.target.name)}
		</p>
	{/if}
	<p
		class="offsite-dialog-body offsite-dialog-muted s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		{step.summary?.pending ? $m.adopt_done_pending : $m.adopt_done_uploading}
	</p>
	<p
		class="offsite-dialog-body offsite-dialog-muted s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		{$m.adopt_done_delete_desc(volumeName, step.target.name)}
	</p>
	<div
		class="offsite-dialog-choices s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		<button
			class="btn btn-danger s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			onclick={onOfferDelete}>{$m.adopt_done_delete(volumeName)}</button
		>
	</div>
	<div
		class="offsite-dialog-actions s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		<button
			class="btn btn-ghost s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			onclick={onClose}>{$m.common_close}</button
		>
	</div>
{:else if step.kind === 'failed'}
	<h3
		id="adopt-dialog-title"
		class="offsite-dialog-title error s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		<span
			class="material-symbols-outlined s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			aria-hidden="true">error</span
		>
		{$m.adopt_action}
	</h3>
	{#if step.restored === null}
		<p
			class="offsite-dialog-body s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			role="alert"
		>
			{$m.api_request_failed}
		</p>
	{:else if step.blocked}
		<p
			class="offsite-dialog-body s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			role="alert"
		>
			{$m.adopt_err_unfinished}
		</p>
		<p
			class="offsite-dialog-body s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		>
			{$m.adopt_err_unfinished_do}
		</p>
	{:else}
		<p
			class="offsite-dialog-body s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			role="alert"
		>
			{step.restored ? $m.adopt_failed_restored : $m.adopt_failed_pending}
		</p>
		<p
			class="offsite-dialog-body s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
		>
			{step.restored ? $m.adopt_failed_restored_do : $m.adopt_failed_pending_do}
		</p>
	{/if}
	<div
		class="offsite-dialog-actions s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
	>
		<button
			class="btn btn-ghost s-routes-dashboard-projects-project-id-volumes-volume-id-volume-adopt-actions"
			onclick={onClose}>{$m.common_close}</button
		>
	</div>
{/if}
