// The live preview's panes of the capture screen (LiveViewport): what each
// camera's pane shows, and how it is fed. LiveViewport creates one feed and
// keeps every effect and lifecycle hook that drives it, in the order they
// run: the feed starts nothing by itself.
//
// The backend has no MJPEG stream, so the live preview is polled: every
// PREVIEW_INTERVAL_MS the feed fetches GET /cameras/preview/{index}, a
// single JPEG frame. The frame's resolution is the backend's default for
// that endpoint, since no `resolution` parameter is sent from here.
//
// A unit whose capabilities report `continuous_preview: false` (DSLR and
// compact bodies, NEH-334) is not polled: each pane shows one frame
// fetched on entry, then the last capture's image for its camera, and
// "Refresh preview" fetches one new frame from each camera on request.
//
// A camera the backend reports as not answering (NEH-418: its start has
// not returned) is marked for its pane's notice. A preview request without
// an answer in PREVIEW_ANSWER_TIMEOUT_MS is given up, so the next poll can
// receive that report.
//
// Version: 0.5.0

import {
	backendFetch,
	camerasApi,
	getApiBase,
	hasContinuousPreview,
	isCameraNotAnsweringResponse,
	isPreviewFrameFailedResponse,
	recordsApi,
	sessionRequestInit
} from '$lib/api';
import {
	createNoFrameRun,
	LAST_PAIR_NO_FRAME_ANSWERS,
	NO_FRAME_SECONDS,
	type NoFrameRun
} from '$lib/no-frame-run';

// What the feed reads from LiveViewport.
export interface PreviewFeedOptions {
	cameraMode: () => 'single' | 'double';
	// A capture of the viewport's or of the page's is in flight.
	camerasBusy: () => boolean;
	// LiveViewport has been unmounted.
	destroyed: () => boolean;
	// The tab was hidden: the capture key's held-key latch is released.
	onHidden: () => void;
}

export function createPreviewFeed(o: PreviewFeedOptions) {
	// Preview refresh interval in milliseconds. Raise it if the Pi struggles
	// (e.g. 3000 = 3 s); lower it for a smoother preview if the hardware allows
	// (e.g. 1000 = 1 s).
	const PREVIEW_INTERVAL_MS = 2000;

	// A connected camera that sent no frame answers 503 preview_frame_failed
	// (NEH-349): its pane keeps the last frame and polling goes on. Once such
	// answers have lasted NO_FRAME_SECONDS (src/lib/no-frame-run.ts, the same
	// on the overview) the pane shows "connected, no image" (not the
	// missing-camera notice, since the camera is connected). Last-pair mode
	// asks only when the operator does (on entry, after a capture, "Refresh
	// preview"), so it has no pace to measure seconds by: it shows the same
	// notice after LAST_PAIR_NO_FRAME_ANSWERS such answers in a row.

	// Object URLs of the latest preview frame from each camera, keyed by camera
	// index. Which index shows on the left depends on `swapped`.
	let previewUrls = $state<Record<number, string>>({});

	// How the panes are fed (NEH-334): 'pending' until the capabilities
	// answer, then 'continuous' (polled, as before) or 'last-pair' (one frame
	// on entry, the last capture after each capture, a frame on request). A
	// missing field, a failed request or no answer within
	// CAPABILITIES_TIMEOUT_MS means 'continuous'.
	let previewMode = $state<'pending' | 'continuous' | 'last-pair'>('pending');
	const lastPair = $derived(previewMode === 'last-pair');
	// False when the backend reports `live_preview: false` (it cannot return a
	// frame): last-pair mode then fetches nothing and has no refresh button.
	let framesAvailable = $state(true);
	const CAPABILITIES_TIMEOUT_MS = 5000;
	let capabilitiesTimer: ReturnType<typeof setTimeout> | null = null;

	// In last-pair mode: object URLs of the most recent capture's thumbnails,
	// and what each camera's pane shows (nothing when absent), both keyed by
	// camera index. captureUrls only ever holds images of the most recent
	// capture, so a pane labelled "Last capture" never shows an older one.
	let captureUrls = $state<Record<number, string>>({});
	let paneKind = $state<Record<number, 'capture' | 'preview'>>({});
	// Last-pair fetches in flight; the refresh button waits for them.
	let framesInFlight = $state(0);
	// A last-pair fetch failed (other than a 404); cleared by the next good
	// frame or capture. Nothing retries, so the reconnect banner would mislead.
	let previewFailed = $state(false);
	// Each operation that sets panes takes a ticket and writes it against the
	// cameras it covers; on completion it sets a pane only if that pane's
	// ticket is still its own, so a slow answer never covers a newer one.
	let ticketSeq = 0;
	const paneTicket: Record<number, number> = {};
	// The ticket of the capture whose image each pane shows, and the tickets
	// of captures whose thumbnails are still loading.
	const captureTicketOf: Record<number, number> = {};
	const pendingCaptures = new Set<number>();
	// Set when the timeout chose the continuous preview before the
	// capabilities answered; a later answer may still switch to last-pair.
	let modeByTimeout = false;
	// The most recent successful capture's image ids on this visit, kept in
	// every mode (pending included) so that entering last-pair mode later can
	// show it; null before any capture and after a capture by the page, which
	// may have superseded it.
	let lastCaptureIds: number[] | null = null;

	function showsCapture(cam: number): boolean {
		return lastPair && paneKind[cam] === 'capture' && !!captureUrls[cam];
	}

	function shownUrl(cam: number): string | undefined {
		if (!lastPair) return previewUrls[cam];
		if (paneKind[cam] === 'capture') return captureUrls[cam];
		if (paneKind[cam] === 'preview') return previewUrls[cam];
		return undefined;
	}

	// null while polling is paused.
	let previewInterval: ReturnType<typeof setInterval> | null = null;

	// true while the tab is visible — polling pauses when the user switches
	// tabs, to save resources on the Raspberry Pi.
	let previewActive = $state(true);

	// One fetch in flight per camera, so requests never overlap: a second
	// caller while one is in flight shares its answer.
	type PreviewResult = 'ok' | 'missing' | 'no-frame' | 'not-answering' | 'error' | 'skipped';
	const previewInFlight: Record<number, Promise<PreviewResult> | undefined> = {};

	// Per camera, the 503 preview_frame_failed answers since that camera's
	// last other answer (the limit depends on the preview mode).
	const noFrameRun: Record<number, NoFrameRun> = {};
	const noFrameRunOf = (cam: number) => (noFrameRun[cam] ??= createNoFrameRun());

	// Per camera, the preview errors since that camera's last other answer.
	// The reconnect banner shows while any camera's run has reached the limit.
	const ERROR_RUN_LIMIT = 3;
	let previewErrorRun = $state<Record<number, number>>({});
	const previewConnectError = $derived(
		Object.values(previewErrorRun).some((n) => n >= ERROR_RUN_LIMIT)
	);

	// A single missing camera (404 on its last preview fetch, NEH-229).
	// Separate from previewConnectError: 404 is deliberately left out of the
	// error counter because the backend returns it when the camera is not
	// connected or its frame could not be captured, not when the backend is
	// down — but per camera it still drives an overlay on that camera's feed.
	// This overlay follows continuous polling, outside cameraRefresh. A 404
	// from before reconnect can briefly restore it after reconnect succeeds;
	// the next successful frame clears it. Unlike the dashboard, a 404 here
	// does not stop polling.
	let cameraMissing = $state<Record<number, boolean>>({});

	// A camera that is connected (its last preview answer was the 503
	// preview_frame_failed, NEH-349) but has sent no image for a whole run of
	// answers. Never true together with cameraMissing for the same camera.
	let cameraNoImage = $state<Record<number, boolean>>({});

	// A camera the backend reports as not answering (503 camera_not_answering,
	// NEH-418): its start has not finished for the backend's limit. The pane
	// tells the operator to switch it off and on and offers "Restart the
	// unit" (PowerControl, which any signed-in role may use).
	let cameraNotAnswering = $state<Record<number, boolean>>({});

	// A preview request that has had no answer in this time is given up, and
	// the next poll asks again: the request whose camera start never returns
	// never answers, and the next one is answered at once.
	const PREVIEW_ANSWER_TIMEOUT_MS = 45_000;

	// What one preview request for a camera answered: a frame, a 404, the 503
	// preview_frame_failed, or any other failure.
	type CameraAnswer = 'ok' | 'missing' | 'no-frame' | 'not-answering' | 'error';

	// Every answer for a camera puts that camera in exactly one state, and
	// entering a state clears the marks of the others: the missing overlay,
	// the no-image notice and the reconnect banner's error count. This is the
	// only code that writes them, apart from the resets of stopping the
	// polling, switching the mode and starting the polling again. A 'no-frame'
	// answer is the backend confirming the connection, so it ends the error
	// run as a frame does. Each camera has its own error run: an answer ends
	// that camera's run only. A no-image notice, once shown, stays through further
	// 'no-frame' answers.
	function recordAnswer(cam: number, answer: CameraAnswer) {
		const limitReached = countNoFrame(cam, answer);
		const missing = answer === 'missing';
		const noImage = answer === 'no-frame' && (limitReached || !!cameraNoImage[cam]);
		const notAnswering = answer === 'not-answering';
		if (!!cameraMissing[cam] !== missing) cameraMissing = { ...cameraMissing, [cam]: missing };
		if (!!cameraNotAnswering[cam] !== notAnswering)
			cameraNotAnswering = { ...cameraNotAnswering, [cam]: notAnswering };
		if (!!cameraNoImage[cam] !== noImage) cameraNoImage = { ...cameraNoImage, [cam]: noImage };
		countError(cam, answer);
	}

	// The camera's run of 'no-frame' answers, which any other answer ends;
	// true when this answer takes it to its limit.
	function countNoFrame(cam: number, answer: CameraAnswer): boolean {
		const run = noFrameRunOf(cam);
		if (answer !== 'no-frame') {
			run.frame();
			return false;
		}
		return run.noFrame(
			lastPair ? { answers: LAST_PAIR_NO_FRAME_ANSWERS } : { seconds: NO_FRAME_SECONDS }
		);
	}

	// The camera's run of errors for the reconnect banner, which any other answer ends.
	function countError(cam: number, answer: CameraAnswer) {
		const errors = answer === 'error' ? (previewErrorRun[cam] ?? 0) + 1 : 0;
		if ((previewErrorRun[cam] ?? 0) !== errors)
			previewErrorRun = { ...previewErrorRun, [cam]: errors };
	}

	// Calls GET /cameras/preview/{cameraIndex} (the endpoint is in the
	// backend's cameras.py). A 404 does not count toward the reconnect banner.
	// The previous object URL is revoked so frames do not leak memory.
	// Resolves 'ok' when a new frame arrived, 'missing' on a 404, 'no-frame' on
	// the 503 preview_frame_failed, 'error' on any other failure and 'skipped'
	// while the tab is hidden.
	function fetchPreview(cameraIndex: number): Promise<PreviewResult> {
		const inFlight = previewInFlight[cameraIndex];
		if (inFlight) return inFlight;
		if (!previewActive) return Promise.resolve('skipped');
		const request = requestPreview(cameraIndex).finally(() => {
			previewInFlight[cameraIndex] = undefined;
		});
		previewInFlight[cameraIndex] = request;
		return request;
	}

	async function requestPreview(cameraIndex: number): Promise<PreviewResult> {
		const timeout = new AbortController();
		const timer = setTimeout(() => timeout.abort(), PREVIEW_ANSWER_TIMEOUT_MS);
		try {
			const response = await backendFetch(`${getApiBase()}/cameras/preview/${cameraIndex}`, {
				...sessionRequestInit(),
				signal: timeout.signal
			});
			if (!response.ok) return answered(cameraIndex, await failedAnswer(response));
			await showFrame(cameraIndex, response);
			return answered(cameraIndex, 'ok');
		} catch {
			// No answer in PREVIEW_ANSWER_TIMEOUT_MS: nothing is known, and the
			// next poll asks again.
			if (timeout.signal.aborted) return 'skipped';
			// A network error counts toward the reconnect banner.
			return answered(cameraIndex, 'error');
		} finally {
			clearTimeout(timer);
		}
	}

	// The frame a preview answered with, in place of the camera's last one.
	async function showFrame(cameraIndex: number, response: Response) {
		const blob = await response.blob();
		const newUrl = URL.createObjectURL(blob);
		if (previewUrls[cameraIndex]) {
			URL.revokeObjectURL(previewUrls[cameraIndex]);
		}
		previewUrls = { ...previewUrls, [cameraIndex]: newUrl };
	}

	// What a preview request that was not answered with a frame says.
	async function failedAnswer(response: Response): Promise<CameraAnswer> {
		// 404: the camera is not connected or its frame could not be captured.
		// It does not count as an error, but it shows in the per-camera
		// overlay (NEH-229).
		if (response.status === 404) return 'missing';
		if (await isCameraNotAnsweringResponse(response)) return 'not-answering';
		// Connected, no frame this time: not an error, and the backend has just
		// said the camera is there. The pane keeps its frame until the run
		// reaches its limit.
		if (await isPreviewFrameFailedResponse(response)) return 'no-frame';
		// Other errors (500, etc.) count toward the banner.
		return 'error';
	}

	// The answer, recorded for the camera. In last-pair mode fetchFrames
	// records it instead, and only for a pane its operation still holds.
	function answered(cameraIndex: number, answer: CameraAnswer): CameraAnswer {
		if (!lastPair) recordAnswer(cameraIndex, answer);
		return answer;
	}

	function activeCameras(): number[] {
		return o.cameraMode() === 'double' ? [0, 1] : [0];
	}

	function takeTicket(cams: number[]): number {
		const ticket = ++ticketSeq;
		for (const cam of cams) paneTicket[cam] = ticket;
		return ticket;
	}

	function holdsTicket(cam: number, ticket: number): boolean {
		return !o.destroyed() && paneTicket[cam] === ticket;
	}

	// Last-pair mode: fetches one frame for each of the given cameras and
	// shows the ones that arrived as a preview, on the panes no newer
	// operation has taken over. A 404 marks the camera missing; any other
	// failure, the 503 preview_frame_failed included, shows the refresh
	// message; nothing asks again by itself.
	async function fetchFrames(cams: number[]) {
		if (!framesAvailable || cams.length === 0) return;
		const ticket = takeTicket(cams);
		framesInFlight += 1;
		try {
			const results = await Promise.all(cams.map((cam) => fetchPreview(cam)));
			if (o.destroyed()) return;
			// A result for a pane this operation no longer holds (a capture or a
			// newer fetch took it meanwhile) changes nothing for that pane: not
			// what it shows, not its missing-camera overlay, not the failure
			// notice. A stale failure would otherwise sit over a good capture,
			// with nothing polling to clear it.
			const held = results
				.map((result, i) => ({ cam: cams[i], result }))
				.filter(({ cam }) => holdsTicket(cam, ticket));
			if (held.length === 0) return;
			if (held.some(({ result }) => result === 'error' || result === 'no-frame'))
				previewFailed = true;
			else if (held.some(({ result }) => result === 'ok')) previewFailed = false;
			const nextKind = { ...paneKind };
			for (const { cam, result } of held) {
				if (result === 'skipped') continue;
				if (result === 'ok') nextKind[cam] = 'preview';
				recordAnswer(cam, result);
			}
			paneKind = nextKind;
		} finally {
			framesInFlight -= 1;
		}
	}

	// "Refresh preview": one frame from each active camera. Never while a
	// capture or another last-pair fetch is in flight.
	function refreshPreview() {
		if (!lastPair || framesInFlight > 0 || o.camerasBusy()) return;
		fetchFrames(activeCameras());
	}

	// Last-pair mode, on entry, when the camera mode changes, when the tab
	// becomes visible and after a capture: a frame for each active camera
	// whose pane has nothing to show, unless a capture whose thumbnails are
	// still loading owns the pane and will fill it.
	function fillEmptyPanes() {
		fetchFrames(
			activeCameras().filter((cam) => !shownUrl(cam) && !pendingCaptures.has(paneTicket[cam]))
		);
	}

	// Drops the capture images of the given cameras; their panes show nothing
	// until a frame arrives.
	function dropCaptures(cams: number[]) {
		const nextUrls = { ...captureUrls };
		const nextKind = { ...paneKind };
		for (const cam of cams) {
			if (nextUrls[cam]) URL.revokeObjectURL(nextUrls[cam]);
			delete nextUrls[cam];
			if (nextKind[cam] === 'capture') delete nextKind[cam];
		}
		captureUrls = nextUrls;
		paneKind = nextKind;
	}

	// Fetches a stored image's thumbnail as an object URL, as the preview
	// frames are, so the pane's <img> and the histogram read it the same way.
	// null when it cannot be had (a RAW master without a preview has none).
	async function fetchThumbnail(imageId: number): Promise<string | null> {
		try {
			const response = await backendFetch(
				recordsApi.getImageThumbnailUrl(imageId),
				sessionRequestInit()
			);
			if (!response.ok) return null;
			return URL.createObjectURL(await response.blob());
		} catch {
			return null;
		}
	}

	// Last-pair mode, after a successful capture: each pane shows the
	// capture's image from its own camera. The backend lists image_ids in
	// camera order (camera 0, then camera 1), whichever page each took, so
	// the pane of the camera on the left shows the left page. A camera the
	// capture did not use loses its older capture image; a camera whose
	// thumbnail cannot be had loses it too and gets a fresh frame instead, so
	// "Last capture" only ever labels this capture's images.
	async function showCapturedPair(imageIds: number[] | undefined) {
		const ids = imageIds ?? [];
		const ticket = takeTicket([0, 1]);
		previewFailed = false;
		// Counted as a fetch in flight, so "Refresh preview" waits for the
		// thumbnails instead of racing them.
		pendingCaptures.add(ticket);
		framesInFlight += 1;
		let urls: (string | null)[];
		try {
			urls = await Promise.all(ids.map((id) => fetchThumbnail(id)));
		} finally {
			pendingCaptures.delete(ticket);
			framesInFlight -= 1;
		}
		if (o.destroyed()) {
			urls.forEach((url) => {
				if (url) URL.revokeObjectURL(url);
			});
			return;
		}
		const next = { urls: { ...captureUrls }, kind: { ...paneKind } };
		for (const cam of [0, 1]) {
			const url = urls[cam] ?? null;
			if (holdsTicket(cam, ticket)) placeCapture(next, cam, url, ticket, cam < ids.length);
			else dropSuperseded(next, cam, url, ticket);
		}
		captureUrls = next.urls;
		paneKind = next.kind;
		// The cameras whose thumbnail failed are empty now, so this covers them.
		fillEmptyPanes();
	}

	type PaneDraft = { urls: typeof captureUrls; kind: typeof paneKind };

	// A pane this capture still holds shows its image, or, with no
	// thumbnail, is emptied when it was in this capture or showed an older one.
	function placeCapture(
		next: PaneDraft,
		cam: number,
		url: string | null,
		ticket: number,
		inCapture: boolean
	) {
		if (next.urls[cam]) URL.revokeObjectURL(next.urls[cam]);
		delete next.urls[cam];
		if (url) {
			next.urls[cam] = url;
			next.kind[cam] = 'capture';
			captureTicketOf[cam] = ticket;
			recordAnswer(cam, 'ok');
		} else if (inCapture || next.kind[cam] === 'capture') {
			// In this capture without a thumbnail, or showing an older capture.
			delete next.kind[cam];
		}
	}

	// A newer operation owns the pane, so this image is discarded.
	// Invariant: a pane labelled "Last capture" shows an image of the most
	// recent capture, also when last-pair mode is entered after it
	// (enterLastPair shows lastCaptureIds through this same path). If the
	// pane still shows a capture older than this one, that capture is
	// superseded: it goes, and the pane is filled like any empty one. A newer
	// capture's image stays.
	function dropSuperseded(next: PaneDraft, cam: number, url: string | null, ticket: number) {
		if (url) URL.revokeObjectURL(url);
		if (next.kind[cam] === 'capture' && (captureTicketOf[cam] ?? 0) < ticket) {
			if (next.urls[cam]) URL.revokeObjectURL(next.urls[cam]);
			delete next.urls[cam];
			delete next.kind[cam];
		}
	}

	// The page captured outside this viewport (NEH-334): what the panes show
	// may have been superseded, so the capture images go and each active
	// camera gets a fresh frame.
	function pageCaptured() {
		lastCaptureIds = null;
		if (!lastPair) return;
		takeTicket([0, 1]);
		dropCaptures([0, 1]);
		fetchFrames(activeCameras());
	}

	function settlePreviewMode(continuous: boolean, frames: boolean) {
		if (o.destroyed() || previewMode !== 'pending') return;
		if (capabilitiesTimer) {
			clearTimeout(capabilitiesTimer);
			capabilitiesTimer = null;
		}
		framesAvailable = frames;
		previewMode = continuous && frames ? 'continuous' : 'last-pair';
		if (previewMode === 'last-pair') enterLastPair();
	}

	// Entering last-pair mode, at the first settle or on a late answer: a
	// capture made before then shows as the last capture, through the same
	// path as a capture's own result. Its pending ticket keeps LiveViewport's `$effect`'s
	// fill off the panes it covers; the rest are filled with fetched frames.
	function enterLastPair() {
		if (lastCaptureIds && lastCaptureIds.length > 0) showCapturedPair(lastCaptureIds);
	}

	// The capabilities answered after the timeout had chosen the continuous
	// preview. The answer is authoritative: if it rules out polling, the
	// polling stops, the frames already on screen are labelled as previews,
	// and LiveViewport's `$effect` fills the empty panes. Otherwise nothing changes.
	function lateAnswer(continuous: boolean, frames: boolean) {
		if (o.destroyed() || !modeByTimeout || previewMode !== 'continuous') return;
		modeByTimeout = false;
		if (continuous && frames) return;
		if (previewInterval) {
			clearInterval(previewInterval);
			previewInterval = null;
		}
		framesAvailable = frames;
		// Polls that were failing would lose their notice with the reconnect
		// banner, which last-pair mode does not show: they carry over as the
		// last-pair failure message, cleared as usual by the next good frame or
		// capture. The counter starts again, so it affects nothing later.
		if (Object.values(previewErrorRun).some((n) => n > 0)) previewFailed = true;
		previewErrorRun = {};
		const kinds: Record<number, 'capture' | 'preview'> = {};
		for (const cam of [0, 1]) if (previewUrls[cam]) kinds[cam] = 'preview';
		paneKind = kinds;
		previewMode = 'last-pair';
		enterLastPair();
	}

	// The first of the capabilities answer and CAPABILITIES_TIMEOUT_MS
	// decides the mode; an answer after the timeout goes to lateAnswer.
	async function loadPreviewMode() {
		capabilitiesTimer = setTimeout(() => {
			capabilitiesTimer = null;
			if (o.destroyed() || previewMode !== 'pending') return;
			modeByTimeout = true;
			settlePreviewMode(true, true);
		}, CAPABILITIES_TIMEOUT_MS);
		let continuous = true;
		let frames = true;
		try {
			const caps = await camerasApi.getCapabilities();
			continuous = hasContinuousPreview(caps);
			frames = caps?.live_preview !== false;
		} catch {
			// No capabilities: the continuous preview, as before.
		}
		if (modeByTimeout) lateAnswer(continuous, frames);
		else settlePreviewMode(continuous, frames);
	}

	// Called by LiveViewport's `$effect` (on mount and whenever cameraMode changes)
	// and when the tab becomes visible again. Clears the previous interval
	// before creating a new one.
	function startPreviewPolling() {
		if (previewInterval) {
			clearInterval(previewInterval);
			previewInterval = null;
		}

		// Every camera's run of no-frame answers and of errors starts again.
		// A camera the new mode does not poll would otherwise keep its error
		// run, and with it the reconnect banner, with no answer left to end it.
		for (const cam of Object.keys(noFrameRun)) noFrameRun[Number(cam)].reset();
		cameraNoImage = {};
		cameraNotAnswering = {};
		previewErrorRun = {};

		// Fetch at once rather than waiting for the first interval.
		fetchPreview(0);
		if (o.cameraMode() === 'double') fetchPreview(1);

		previewInterval = setInterval(() => {
			fetchPreview(0);
			if (o.cameraMode() === 'double') fetchPreview(1);
		}, PREVIEW_INTERVAL_MS);
	}

	// Polling pauses while the tab is hidden, to save resources on the
	// Raspberry Pi.
	function handleVisibilityChange() {
		previewActive = !document.hidden;
		if (previewActive) {
			// Only the continuous preview resumes; last-pair mode never polls,
			// but fills a pane left empty while the tab was hidden.
			if (previewMode === 'continuous') startPreviewPolling();
			else if (previewMode === 'last-pair') fillEmptyPanes();
		} else {
			if (previewInterval) {
				clearInterval(previewInterval);
				previewInterval = null;
			}
			// NEH-228: also releases the held-key latch — one of the two recovery
			// paths for a keyup that never arrives.
			o.onHidden();
		}
	}

	// Object URLs held by the panes, revoked on teardown.
	function teardown() {
		if (previewInterval) clearInterval(previewInterval);
		if (capabilitiesTimer) clearTimeout(capabilitiesTimer);

		[...Object.values(previewUrls), ...Object.values(captureUrls)].forEach((url) => {
			try {
				URL.revokeObjectURL(url);
			} catch {
				// Revoking is best effort on teardown.
			}
		});
	}

	return {
		get previewMode() {
			return previewMode;
		},
		get lastPair() {
			return lastPair;
		},
		get framesAvailable() {
			return framesAvailable;
		},
		get framesInFlight() {
			return framesInFlight;
		},
		get previewFailed() {
			return previewFailed;
		},
		get previewConnectError() {
			return previewConnectError;
		},
		get cameraMissing() {
			return cameraMissing;
		},
		get cameraNoImage() {
			return cameraNoImage;
		},
		get cameraNotAnswering() {
			return cameraNotAnswering;
		},
		// The most recent successful capture's image ids on this visit.
		set lastCaptureIds(ids: number[] | null) {
			lastCaptureIds = ids;
		},
		showsCapture,
		shownUrl,
		refreshPreview,
		fillEmptyPanes,
		showCapturedPair,
		pageCaptured,
		loadPreviewMode,
		startPreviewPolling,
		handleVisibilityChange,
		teardown
	};
}

export type PreviewFeed = ReturnType<typeof createPreviewFeed>;
