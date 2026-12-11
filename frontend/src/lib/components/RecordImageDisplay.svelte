<script lang="ts">
	// Decides what an inspection viewer shows of a record image (NEH-139) and
	// lets the viewer draw the <img> with its own snippet, so the viewer keeps
	// its scoped classes, its pan/zoom transform and its bind:naturalWidth.
	//
	// Candidates, in order (see displayCandidates in $lib/image-display):
	//   - JPEG/PNG/WebP: /preview (the master itself), the reduced preview,
	//     /thumbnail.
	//   - RAW: /preview (its full-size JPEG preview), then the same two.
	//   - Any other format (TIFF): the reduced preview, then /thumbnail; /preview
	//     returns 404.
	// The temporary full size of a freed image goes right after the first, once
	// GET .../full-size says it is there (withTemporary).
	// When the <img> fails to load a candidate, the next one is tried. With no
	// candidates left, an explicit state names the file — never the broken-image
	// icon, which invites a retake. In that state /file is asked whether the
	// original is on disk, and it is reported as stored only when the backend
	// confirms it. The /file URL never goes in an <img>: for a RAW it returns
	// RAW bytes.
	//
	// A label on the image names which of the four sizes is on screen
	// (NEH-353): Original (for a RAW, its full-size preview), Temporary full
	// size, Reduced preview (1,600 px), Thumbnail (600 px).
	//
	// A file freed from the card (NEH-248) returns 410 with a body saying it is
	// in the offsite copy. The <img> does not say why it failed, so when
	// /preview fails it is asked again with fetch (probeFreed). A freed file
	// gets a calm notice over the image shown in its place, or on its own when
	// there is none: the file is off the unit, nothing is lost and an admin
	// can restore the volume. It is never shown as missing or as an error. A
	// format shown only through its derivatives (TIFF) never requests
	// /preview, so the record's master_freed_at decides there
	// (freedFromMetadata).
	//
	// For a freed image the notice offers "Download again at full size" when
	// the backend says this person may (GET .../full-size, `can_fetch`): an
	// administrator or an operator, on a unit that can read the offsite copy.
	// The file is fetched in the background and kept on the unit for 24
	// hours; while it is fetched the state is read again every two seconds,
	// and once it is there the viewer shows it. When its 24 hours are over
	// the viewer goes on to the reduced preview.
	//
	// Over an image the notice is one line, so the operator keeps the page to
	// compare against the volume; a toggle opens the rest. On its own it is whole.
	//
	// Version: 0.5.0

	import { untrack, type Snippet } from 'svelte';
	import {
		ApiError,
		recordsApi,
		backendFetch,
		sessionRequestInit,
		type FullSizeStatus,
		type RecordImage
	} from '$lib/api';
	import { locale, m } from '$lib/i18n';
	import {
		checkMasterStored,
		displayCandidates,
		formatExpiry,
		formatOf,
		hasTemporary,
		isBrowserDisplayable,
		isRawImage,
		freedFromMetadata,
		freedHintText,
		levelOf,
		previewFreedByMetadata,
		probeFreed,
		withTemporary,
		type FreedFile,
		type MasterCheck
	} from '$lib/image-display';

	let {
		image,
		children,
		onMasterFreed,
		restorable
	}: {
		image: Pick<RecordImage, 'id' | 'format' | 'filename' | 'master_freed_at' | 'preview_freed_at'>;
		/** Draws the <img>: receives the URL to show and the error handler. */
		children: Snippet<[string, () => void]>;
		/** Told whether a 410 has said the master itself is freed, whatever the
		 *  record's master_freed_at says; a freed RAW preview does not count. */
		onMasterFreed?: (freed: boolean) => void;
		/** Whether this unit can restore freed files, from the volume's offsite state
		 *  (GET /volumes/{id}/offsite, NEH-380); unset where no volume state is at
		 *  hand, and then a 410's own `restorable` is read. */
		restorable?: boolean;
	} = $props();

	// How often the state of a fetch in progress is read again.
	const FETCH_POLL_MS = 2000;

	// Resolve again only when the image changes, not each time the parent
	// passes a new object with the same data (e.g. when the list reloads).
	const imageKey = $derived(
		`${image.id}|${image.format}|${image.filename}|${image.master_freed_at ?? ''}|${image.preview_freed_at ?? ''}`
	);

	const base = $derived.by(() => {
		void imageKey;
		return untrack(() => displayCandidates(image, recordsApi));
	});

	const raw = $derived.by(() => {
		void imageKey;
		return untrack(() => isRawImage(image));
	});
	// A format the browser cannot display (TIFF) is named in the text. When the
	// format can be displayed (a JPEG that failed to load) or is unknown, the
	// text is generic.
	const unsupportedExt = $derived.by(() => {
		void imageKey;
		return untrack(() => {
			const fmt = formatOf(image);
			return fmt && !isRawImage(image) && !isBrowserDisplayable(image) ? fmt.toUpperCase() : null;
		});
	});

	// Index of the candidate on screen; candidates.length = none.
	let index = $state(0);
	let master = $state<MasterCheck | 'checking'>('checking');
	// The freed file a candidate's 410 described; null otherwise.
	let freed = $state<FreedFile | null>(null);
	// Whether the compact notice over an image shows its explanation.
	let freedOpen = $state(false);
	// The temporary full-size file (GET .../full-size); null until read, or when it cannot be.
	let full = $state<FullSizeStatus | null>(null);
	// A refusal of the request that started a fetch, as a message key.
	let fetchRefusal = $state<'full_size_failed' | 'full_size_busy' | 'full_size_no_space' | null>(
		null
	);
	let starting = $state(false);
	// Whether the list held the temporary full size when it was last read.
	let hadTemporary = false;
	// Aborts the probeFreed requests when the image changes or on unmount.
	let probes: AbortController | null = null;

	// The probes below fetch the image URLs, which carry no token, so they
	// have to send the session cookie. The browser leaves the cookie off a
	// cross-origin fetch made without credentials: 'include' (NEH-61).
	const sessionFetch: typeof fetch = (u, init) => backendFetch(String(u), sessionRequestInit(init));

	$effect.pre(() => {
		void base;
		index = 0;
		hadTemporary = false;
		master = 'checking';
		freed = untrack(() => freedFromMetadata(image));
		freedOpen = false;
		full = null;
		fetchRefusal = null;
		starting = false;
		probes?.abort();
		probes = null;
	});

	$effect(() => () => probes?.abort());

	// When the record says /preview is freed but the <img> may still hold the
	// preview it loaded (the URL does not change on an in-place reload), ask
	// /preview again past the browser's cache, and on its 410 move on to the
	// next candidate. The 410 decides, as in handleError.
	$effect(() => {
		const first = base[0];
		if (
			!first ||
			(first.kind !== 'original' && first.kind !== 'preview') ||
			!untrack(() => previewFreedByMetadata(image))
		)
			return;
		probes ??= new AbortController();
		const signal = probes.signal;
		const noStore: typeof fetch = (u, init) => sessionFetch(u, { ...init, cache: 'no-store' });
		probeFreed(first.url, noStore, signal).then((f) => {
			if (!f || signal.aborted) return;
			freed = f;
			if (index === 0) index = 1;
		});
	});

	$effect(() => {
		onMasterFreed?.(freed?.kind === 'capture' || master === 'freed');
	});

	// The temporary full size, once it is there; its place is right after the first.
	const temporaryShown = $derived(full?.state === 'ready' && hasTemporary(base));
	const candidates = $derived(temporaryShown ? withTemporary(base, image, recordsApi) : base);
	const current = $derived(index < candidates.length ? candidates[index] : null);

	// When the temporary file comes, it is shown in place of anything below it;
	// when it goes, the viewer keeps showing what it showed, or the next below.
	$effect.pre(() => {
		const has = temporaryShown;
		untrack(() => {
			if (has && !hadTemporary && index >= 1) index = 1;
			else if (!has && hadTemporary && index > 1) index -= 1;
		});
		hadTemporary = has;
	});

	// With nothing left to show, ask whether the original is stored. The
	// request in flight is aborted on unmount or when the image changes.
	$effect(() => {
		if (current !== null) return;
		const id = untrack(() => image.id);
		const controller = new AbortController();
		checkMasterStored(recordsApi.getImageFileUrl(id), sessionFetch, controller.signal).then((r) => {
			if (!controller.signal.aborted) master = r;
		});
		return () => controller.abort();
	});

	function handleError() {
		if (!current) return;
		// A freed file's derivatives stay on the unit; only /preview can return
		// 410 for a freed file the viewer was about to show.
		if (current.kind === 'original' || current.kind === 'preview') {
			probes ??= new AbortController();
			const signal = probes.signal;
			probeFreed(current.url, sessionFetch, signal).then((f) => {
				if (f && !signal.aborted) freed = f;
			});
		}
		index += 1;
	}

	const isFreed = $derived(freed !== null || master === 'freed');

	function isStatus(body: unknown): body is FullSizeStatus {
		return typeof body === 'object' && body !== null && 'state' in body && 'can_fetch' in body;
	}

	// Once the image reads as freed, ask whether its full size can be had, and
	// while a fetch runs, ask again until it ends. Only an image with a
	// temporary candidate (a format the browser can display) is asked about.
	$effect(() => {
		if (!isFreed || !hasTemporary(base)) return;
		if (full !== null && full.state !== 'fetching') return;
		const id = untrack(() => image.id);
		const controller = new AbortController();
		const timer = setTimeout(
			() => {
				recordsApi
					.getFullSizeStatus(id, controller.signal)
					.then((s) => {
						if (!controller.signal.aborted && isStatus(s)) full = s;
					})
					.catch(() => {});
			},
			full === null ? 0 : FETCH_POLL_MS
		);
		return () => {
			clearTimeout(timer);
			controller.abort();
		};
	});

	// When its 24 hours are over, the backend removes the file: read the state
	// again then, and go on to the reduced preview.
	$effect(() => {
		const expires = full?.state === 'ready' ? full.expires_at : null;
		if (!expires) return;
		const wait = Math.max(0, new Date(expires).getTime() - Date.now());
		const timer = setTimeout(() => (full = null), wait);
		return () => clearTimeout(timer);
	});

	async function startFetch() {
		if (starting) return;
		starting = true;
		fetchRefusal = null;
		try {
			const s = await recordsApi.fetchFullSize(image.id);
			if (isStatus(s)) full = s;
		} catch (err) {
			const code =
				err instanceof ApiError && typeof err.detail === 'object' && err.detail !== null
					? (err.detail as { code?: unknown }).code
					: null;
			fetchRefusal =
				code === 'storage_reserve'
					? 'full_size_no_space'
					: code === 'busy'
						? 'full_size_busy'
						: 'full_size_failed';
		} finally {
			starting = false;
		}
	}

	const expiresText = $derived(
		full?.state === 'ready' && full.expires_at ? formatExpiry(full.expires_at, $locale) : ''
	);
	const offerFetch = $derived(
		isFreed &&
			full !== null &&
			full.can_fetch &&
			full.state !== 'ready' &&
			current?.kind !== 'temporary'
	);
	const fetching = $derived(starting || full?.state === 'fetching');
	const fetchMessage = $derived(
		fetchRefusal ? $m[fetchRefusal] : full?.state === 'failed' ? $m.full_size_failed : null
	);

	// The hint's reading of `restorable`: the volume state first, then the 410's.
	const hint = $derived(
		freedHintText(
			{
				kind: freed?.kind ?? 'capture',
				freedAt: freed?.freedAt ?? null,
				restorable: restorable ?? freed?.restorable
			},
			$m
		)
	);

	const thumbnailHint = $derived(
		raw
			? $m.raw_thumbnail_hint
			: unsupportedExt
				? $m.image_thumbnail_hint_format(unsupportedExt)
				: $m.image_thumbnail_hint
	);

	const level = $derived(current ? levelOf(current.kind) : null);
	const levelLabel = $derived(
		level === 'original'
			? $m.image_level_original
			: level === 'temporary'
				? $m.image_level_temporary
				: level === 'reduced'
					? $m.image_level_reduced
					: $m.image_level_thumbnail
	);
	const levelHint = $derived(
		current?.kind === 'preview'
			? $m.raw_preview_hint
			: level === 'temporary'
				? $m.image_level_temporary_hint(expiresText)
				: level === 'reduced'
					? $m.image_level_reduced_hint
					: level === 'thumbnail'
						? thumbnailHint
						: undefined
	);
	const freedNote = $derived(
		level === 'temporary'
			? $m.freed_temporary_note(expiresText)
			: level === 'reduced'
				? $m.freed_reduced_note
				: $m.freed_thumbnail_note
	);
	// The notice goes over whatever is shown in place of a freed file.
	const overImage = $derived(isFreed && level !== null && level !== 'original');
</script>

{#snippet fullSize()}
	{#if offerFetch}
		<button
			type="button"
			class="freed-panel-fetch"
			data-testid="full-size-fetch"
			disabled={fetching}
			onclick={startFetch}
		>
			<span class="material-symbols-outlined" aria-hidden="true">download</span>
			{fetching ? $m.full_size_fetching : $m.full_size_fetch}
		</button>
	{/if}
	{#if fetchMessage}
		<span class="freed-panel-error" role="alert">{fetchMessage}</span>
	{/if}
{/snippet}

{#snippet freedPanel(over: boolean)}
	{#if over}
		<div
			class="freed-panel freed-panel-over freed-panel-compact"
			data-testid="image-freed"
			role="note"
		>
			<div class="freed-panel-line">
				<span class="material-symbols-outlined freed-panel-icon" aria-hidden="true">archive</span>
				<strong class="freed-panel-title">{$m.freed_title}</strong>
				<button
					type="button"
					class="freed-panel-toggle"
					aria-expanded={freedOpen}
					onclick={() => (freedOpen = !freedOpen)}
				>
					{freedOpen ? $m.lv_instruction_show_less : $m.lv_instruction_show_all}
				</button>
			</div>
			{#if freedOpen}
				<span>{$m.freed_where}</span>
				<span>{$m.freed_nothing_lost}</span>
				<span>{hint}</span>
				<span class="freed-panel-note">{freedNote}</span>
			{/if}
			{@render fullSize()}
		</div>
	{:else}
		<div class="freed-panel" data-testid="image-freed" role="note">
			<span class="material-symbols-outlined freed-panel-icon" aria-hidden="true">archive</span>
			<strong class="freed-panel-title">{$m.freed_title}</strong>
			<span>{$m.freed_where}</span>
			<span>{$m.freed_nothing_lost}</span>
			<span>{hint}</span>
			{@render fullSize()}
		</div>
	{/if}
{/snippet}

{#if current}
	{@render children(current.url, handleError)}
	<span
		class="image-level-badge"
		class:image-level-badge-top={overImage}
		data-testid="image-level"
		data-level={level}
		title={levelHint}>{levelLabel}</span
	>
	{#if overImage}
		{@render freedPanel(true)}
	{/if}
{:else if isFreed}
	{@render freedPanel(false)}
{:else if master === 'missing'}
	<div class="raw-state" data-testid="image-missing">
		<span class="material-symbols-outlined icon-lg">image_not_supported</span>
		<span class="raw-filename">{image.filename}</span>
		<span>{$m.image_file_missing}</span>
	</div>
{:else}
	<div class="raw-state" data-testid="image-unviewable">
		<span class="material-symbols-outlined icon-lg">{raw ? 'raw_on' : 'hide_image'}</span>
		<strong>{raw ? $m.raw_unviewable_title : $m.image_unviewable_title}</strong>
		<span class="raw-filename">{image.filename}</span>
		<span>
			{raw
				? $m.raw_unviewable_body
				: unsupportedExt
					? $m.image_unviewable_body_format(unsupportedExt)
					: $m.image_unviewable_body}
		</span>
		{#if master === 'stored'}
			<span>{$m.image_original_stored}</span>
		{/if}
	</div>
{/if}
