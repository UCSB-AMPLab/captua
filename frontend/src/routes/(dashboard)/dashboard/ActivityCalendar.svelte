<script lang="ts">
	// Activity calendar: images captured or records reviewed per day over the
	// last six months (182 days, GET /activity/daily).
	//
	// Version: 0.5.0
	import { onMount, tick } from 'svelte';
	import { activityApi, browserTimeZone, type DailyActivity } from '$lib/api';
	import { m, locale } from '$lib/i18n';
	import { formatCount } from '$lib/format-count';
	import { STORAGE_KEYS, readStored, writeStored } from '$lib/storage-keys';
	import {
		WEEKS,
		buildGrid,
		moveFocus,
		parseLocalDate,
		type CalendarMetric
	} from '$lib/activity-calendar';

	type View = 'captures' | 'reviews';
	const VIEW_KEY = STORAGE_KEYS.activityView;
	const DAYS = 182;

	let view = $state<View>('captures');
	let series = $state<DailyActivity[]>([]);
	let loading = $state(true);
	let failed = $state(false);
	let focused = $state<number | null>(null);
	let hovered = $state<number | null>(null);
	let gridEl = $state<HTMLElement | null>(null);

	// 'es' alone leaves four-digit numbers ungrouped; es-CO groups them (1.212).
	let tag = $derived($locale === 'es' ? 'es-CO' : $locale);
	let metric = $derived<CalendarMetric>(
		view === 'captures' ? 'captured_images' : 'reviewed_records'
	);
	let grid = $derived(buildGrid(series, metric));
	// Without a focus or a hover the line describes the last day, today.
	let shown = $derived(hovered ?? focused ?? grid.days.length - 1);
	let tabStop = $derived(focused ?? grid.days.length - 1);

	function formatDate(value: string, options: Intl.DateTimeFormatOptions): string {
		return parseLocalDate(value).toLocaleDateString(tag, options);
	}
	const longDate = (value: string) =>
		formatDate(value, { day: 'numeric', month: 'long', year: 'numeric' });

	function monthName(year: number, month: number): string {
		// Plain 'es' here: es-CO writes 'ene.', and the weekday labels beside
		// the map carry no full stop.
		return new Date(year, month, 1).toLocaleDateString($locale, { month: 'short' });
	}

	function dayLine(index: number): string {
		const day = grid.days[index];
		if (!day) return '';
		return view === 'captures'
			? $m.dash_cal_day_captures(day.count, longDate(day.date))
			: $m.dash_cal_day_reviews(day.count, longDate(day.date));
	}

	function cellLabel(index: number): string {
		return dayLine(index);
	}

	async function load() {
		loading = true;
		failed = false;
		try {
			series = await activityApi.daily(DAYS, browserTimeZone(), new Date().getTimezoneOffset());
		} catch (err) {
			console.error('[Dashboard] Activity error:', err);
			failed = true;
		} finally {
			loading = false;
		}
	}

	function chooseView(next: View) {
		view = next;
		writeStored(VIEW_KEY, next);
	}

	onMount(() => {
		const stored = readStored(VIEW_KEY);
		if (stored === 'captures' || stored === 'reviews') view = stored;
		load();
	});

	async function onKeydown(event: KeyboardEvent, index: number) {
		const next = moveFocus(index, event.key, grid.days.length, lead);
		if (!['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key))
			return;
		event.preventDefault();
		focused = next;
		await tick();
		gridEl?.querySelector<HTMLElement>(`[data-index="${next}"]`)?.focus();
	}

	// Slot position within the flat day list, for a week column and weekday row.
	// Leading empty slots exist only when the series is shorter than WEEKS weeks.
	let lead = $derived(grid.weeks.length > 0 ? grid.weeks[0].findIndex((d) => d !== null) : 0);
	const indexOf = (week: number, row: number) => week * 7 + row - lead;
</script>

<div class="activity s-routes-dashboard-activity-calendar">
	<div class="act-head s-routes-dashboard-activity-calendar">
		<div class="act-titles s-routes-dashboard-activity-calendar">
			<h2 class="act-title s-routes-dashboard-activity-calendar">{$m.dash_cal_title}</h2>
			<p class="act-subtitle s-routes-dashboard-activity-calendar">
				{view === 'captures' ? $m.dash_cal_subtitle_captures : $m.dash_cal_subtitle_reviews}
			</p>
		</div>
		<div
			class="act-switch s-routes-dashboard-activity-calendar"
			role="group"
			aria-label={$m.dash_cal_view}
		>
			<button
				class="s-routes-dashboard-activity-calendar"
				type="button"
				aria-pressed={view === 'captures'}
				onclick={() => chooseView('captures')}
			>
				{$m.dash_cal_view_captures}
			</button>
			<button
				class="s-routes-dashboard-activity-calendar"
				type="button"
				aria-pressed={view === 'reviews'}
				onclick={() => chooseView('reviews')}
			>
				{$m.dash_cal_view_reviews}
			</button>
		</div>
	</div>

	{#if failed}
		<div class="act-card act-error s-routes-dashboard-activity-calendar" role="alert">
			<span class="s-routes-dashboard-activity-calendar">{$m.dash_cal_error}</span>
			<button
				type="button"
				class="btn btn-ghost s-routes-dashboard-activity-calendar"
				onclick={load}>{$m.common_retry}</button
			>
		</div>
	{:else if loading}
		<div class="act-card act-loading s-routes-dashboard-activity-calendar" role="status">
			{$m.common_loading_ellipsis}
		</div>
	{:else}
		<div class="act-card s-routes-dashboard-activity-calendar">
			<div class="act-scroll s-routes-dashboard-activity-calendar">
				<div class="act-map s-routes-dashboard-activity-calendar">
					<div class="act-months s-routes-dashboard-activity-calendar" aria-hidden="true">
						{#each grid.months as mo (mo.column)}
							<span
								class="s-routes-dashboard-activity-calendar"
								style="grid-column: {mo.column + 1}"
								class:at-end={mo.column === WEEKS - 1}>{monthName(mo.year, mo.month)}</span
							>
						{/each}
					</div>
					<div class="act-body s-routes-dashboard-activity-calendar">
						<div class="act-weekdays s-routes-dashboard-activity-calendar" aria-hidden="true">
							<span class="s-routes-dashboard-activity-calendar">{$m.dash_cal_weekday_mon}</span
							><span class="s-routes-dashboard-activity-calendar"></span>
							<span class="s-routes-dashboard-activity-calendar">{$m.dash_cal_weekday_wed}</span
							><span class="s-routes-dashboard-activity-calendar"></span>
							<span class="s-routes-dashboard-activity-calendar">{$m.dash_cal_weekday_fri}</span
							><span class="s-routes-dashboard-activity-calendar"></span><span
								class="s-routes-dashboard-activity-calendar"
							></span>
						</div>
						<div
							class="act-grid s-routes-dashboard-activity-calendar"
							role="grid"
							tabindex="-1"
							bind:this={gridEl}
							aria-label={view === 'captures' ? $m.dash_cal_map_captures : $m.dash_cal_map_reviews}
							onmouseleave={() => (hovered = null)}
							onfocusout={(e) => {
								if (!gridEl?.contains(e.relatedTarget as Node | null)) focused = null;
							}}
						>
							{#each [0, 1, 2, 3, 4, 5, 6] as row (row)}
								<div class="act-row s-routes-dashboard-activity-calendar" role="row">
									{#each grid.weeks as week, w (w)}
										{@const day = week[row]}
										{#if day}
											{@const i = indexOf(w, row)}
											<div
												role="gridcell"
												class="act-cell level-{day.level} s-routes-dashboard-activity-calendar"
												class:is-shown={i === shown}
												data-index={i}
												data-date={day.date}
												tabindex={i === tabStop ? 0 : -1}
												aria-label={cellLabel(i)}
												onfocus={() => (focused = i)}
												onmouseenter={() => (hovered = i)}
												onkeydown={(e) => onKeydown(e, i)}
											></div>
										{:else}
											<div
												role="gridcell"
												class="act-cell is-empty s-routes-dashboard-activity-calendar"
												aria-hidden="true"
											></div>
										{/if}
									{/each}
								</div>
							{/each}
						</div>
					</div>
				</div>
			</div>

			<div class="act-foot s-routes-dashboard-activity-calendar">
				<p class="act-day s-routes-dashboard-activity-calendar">{dayLine(shown)}</p>
				<div class="act-legend s-routes-dashboard-activity-calendar" aria-hidden="true">
					<span class="s-routes-dashboard-activity-calendar">{$m.dash_cal_less}</span>
					{#each [0, 1, 2, 3, 4] as level (level)}<span
							class="act-swatch act-cell level-{level} s-routes-dashboard-activity-calendar"
						></span>{/each}
					<span class="s-routes-dashboard-activity-calendar">{$m.dash_cal_more}</span>
				</div>
			</div>
		</div>

		<div class="act-figures s-routes-dashboard-activity-calendar">
			<div class="act-card act-figure s-routes-dashboard-activity-calendar">
				<span class="act-figure-label s-routes-dashboard-activity-calendar"
					>{view === 'captures' ? $m.dash_cal_days_captures : $m.dash_cal_days_reviews}</span
				>
				<span class="act-figure-number s-routes-dashboard-activity-calendar"
					>{formatCount(grid.activeDays, $locale)}</span
				>
			</div>
			<div class="act-card act-figure s-routes-dashboard-activity-calendar">
				<span class="act-figure-label s-routes-dashboard-activity-calendar"
					>{view === 'captures' ? $m.dash_cal_total_captures : $m.dash_cal_total_reviews}</span
				>
				<span class="act-figure-number s-routes-dashboard-activity-calendar"
					>{formatCount(grid.total, $locale)}</span
				>
			</div>
		</div>
	{/if}
</div>
