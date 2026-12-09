<script lang="ts">
	// Left-hand camera panel of the live preview. Its controls apply to the
	// selected camera; in `single` mode that is always camera 0, and in `double`
	// mode the operator picks it from a dropdown. The sections offer only what
	// the backend's capabilities report (picamera2 or a gphoto2 DSLR). The Basic
	// dropdowns are rendered outside the scrolling panel with `position: fixed`,
	// at coordinates taken from their trigger button each time one opens.
	// Every camera write refused because another person's quick scan holds
	// the cameras (NEH-354) names that person: autofocus and white balance in
	// their own result line, the reconnect in its line, and the focus and zoom
	// sliders, the live settings and the DSLR settings, which otherwise fail
	// silently, in the capture screen's banner (reportHold).
	// On the rpicam-still driver (NEH-500) a Pi camera with a lens control gets
	// the focus calibration button alone, without the diopter slider, and its
	// result line shows the raw lens position; a calibration failure shows the
	// catalogue's message for its code, never the backend's text
	// (focus-calibration.ts).
	//
	// Version: 0.5.0

	import { onMount } from 'svelte';
	import { createCameraRefresh } from '$lib/camera-refresh';
	import { isDeviceListComplete } from '$lib/camera-orientation';
	import { m, locale } from '$lib/i18n';
	import { formatDecimal } from '$lib/format-number';
	import {
		camerasApi,
		AuthError,
		type CameraDevice,
		type CameraControlsRequest,
		type CameraCapabilities,
		type DSLRSettingsUpdate
	} from '$lib/api';
	import { cameraStatus } from '$lib/stores/cameras';
	import { cameraHoldOf, cameraHoldText } from '$lib/quick-scan';
	import { wbSamplingStore } from '$lib/stores/wbSampling';
	import { histogramStore } from '$lib/stores/histogram';
	import { describeFocusMode } from '$lib/focus-mode';
	import { calibrationOutcome } from '$lib/focus-calibration';
	import { loadCameraKind } from '$lib/camera-kind';
	import { STORAGE_KEYS, readStored, writeStored } from '$lib/storage-keys';

	let {
		cameraMode,
		shutterSpeed: _shutterSpeed,
		iso: _iso,
		aperture,
		onCameraModeChange,
		onShutterSpeedChange,
		onIsoChange,
		onApertureChange,
		onDevicesChange,
		savesSeen,
		onRotateDegChange,
		rotateDeg = {},
		onRescan,
		onSettingsClosed,
		onSettingsWritten,
		setupControls = true
	}: {
		cameraMode: 'single' | 'double';
		shutterSpeed: string;
		iso: string;
		aperture: string;
		onCameraModeChange: (mode: 'single' | 'double') => void;
		onShutterSpeedChange: (value: string) => void;
		onIsoChange: (value: string) => void;
		onApertureChange: (value: string) => void;
		onDevicesChange?: (devices: CameraDevice[], requestedAt: number) => void;
		// How many roles saves the page has taken in. Read when a listing is
		// requested and handed back with it, so the page can tell a listing from
		// before a save from one after it.
		savesSeen?: () => number;
		onRotateDegChange?: (cam: number, deg: number) => void;
		rotateDeg?: Record<number, number>;
		// Called after "Reconnect cameras" has rescanned and the devices are
		// published (NEH-343: the page asks again which camera is which).
		onRescan?: () => void;
		// The panel was closed: exposure, format or zoom may have changed
		// (NEH-340: the page asks again whether colour card shots are needed).
		onSettingsClosed?: () => void;
		// A write of DSLR settings (ISO, shutter speed, aperture, format) has
		// settled, applied or refused (NEH-340: the page asks again whether
		// colour card shots are needed, once the camera has the new values).
		onSettingsWritten?: () => void;
		// Reconnect, Basic (orientation, exposure, format), Focus (focus and
		// zoom) and Colour and exposure, which save on the unit: false for the
		// testing account (NEH-391), which keeps the camera mode, the camera
		// picker, the status and the histogram.
		setupControls?: boolean;
	} = $props();

	// Index of the camera the panel controls: 0 = left, 1 = right.
	let selectedCameraIndex = $state(0);

	let devices = $state<CameraDevice[]>([]);
	// Writers: readDevicesUntilComplete, handleWbCalibration, applyPickedWb,
	// rescanCameras.
	// All list results go through cameraRefresh, which publishes local and
	// parent state together. Calibration reloads wait for an active reconnect.
	type Listing = { list: CameraDevice[]; requestedAt: number };
	function publishDevices({ list, requestedAt }: Listing) {
		devices = list;
		onDevicesChange?.(list, requestedAt);
	}
	const cameraRefresh = createCameraRefresh<Listing>(publishDevices);
	// Every listing this panel requests carries the page's save count from the
	// moment of the request.
	async function stamped(request: () => Promise<CameraDevice[]>): Promise<Listing> {
		const requestedAt = savesSeen?.() ?? 0;
		return { list: await request(), requestedAt };
	}
	const listDevices = () => stamped(() => camerasApi.listDevices());

	// The page asks for a fresh listing after it saves the roles.
	export function refreshDevices(): Promise<void> {
		return cameraRefresh.read(listDevices);
	}

	// Collapsed by default, for the 7" screen. Whether the panel is open, and
	// which sections are open (openSections), are kept in this browser's
	// storage (NEH-225); with nothing stored, or storage unavailable, the
	// defaults hold. readStored and writeStored catch storage failures.
	let sidebarOpen = $state(readStored(STORAGE_KEYS.cameraPanelOpen) === 'true');
	function setSidebarOpen(open: boolean) {
		sidebarOpen = open;
		writeStored(STORAGE_KEYS.cameraPanelOpen, String(open));
	}

	// Lens position in dioptres: 0 = infinity, 10 = 10 cm.
	let lensPosition = $state(0);
	let isFocusing = $state(false);
	let focusDebounce: ReturnType<typeof setTimeout> | null = null;
	let focusResultMsg: string | null = $state(null);
	let focusResultOk: boolean = $state(true);
	let focusResultTimer: ReturnType<typeof setTimeout> | null = null;

	// Zoom per-camera (1.0 = full sensor, 4.0 = 4× ScalerCrop)
	let cameraZoom = $state<Record<number, number>>({ 0: 1, 1: 1 });
	let zoomDebounce: ReturnType<typeof setTimeout> | null = null;

	// Shutter speed and ISO per-camera (manual mode only)
	let cameraShutter = $state<Record<number, string>>({ 0: '1/125s', 1: '1/125s' });
	let cameraIso = $state<Record<number, string>>({ 0: '100', 1: '100' });

	// Backend capabilities (loaded on mount alongside devices)
	let capabilities = $state<CameraCapabilities | null>(null);
	// Set when the capabilities request fails, typically a 503 while the
	// capture system is down. Without capabilities the panel cannot tell a
	// DSLR rig from a picamera2 one, so it shows the failure in place of the
	// controls rather than guessing and offering the wrong options.
	let capabilitiesFailed = $state(false);

	// Derived capability flags
	const isDSLR = $derived(capabilities?.dslr_settings === true);
	const hasFocusControl = $derived(capabilities?.focus_control === true);
	const hasLiveControls = $derived(capabilities?.live_controls === true);
	// A CHDK compact (the A2500) reports stepped zoom; CameraCheck uses the
	// same flag. It sets the capture format and nothing else from this panel.
	const isChdk = $derived(capabilities?.zoom_steps === true);
	// Shutter and ISO go to the DSLR through PTP, or to picamera2 as live
	// controls. A camera with neither gets no picker.
	const hasExposurePickers = $derived(isDSLR || hasLiveControls);
	// The capture formats the backend offers, in its order. Empty means no
	// selector.
	const formatOptions = $derived(capabilities?.image_formats ?? []);
	const hasFormatChoice = $derived(formatOptions.length > 0);

	// DSLR-specific per-camera state
	let cameraDslrAperture = $state<Record<number, string>>({ 0: '5.6', 1: '5.6' });
	let cameraDslrFormat = $state<Record<number, string>>({ 0: 'JPEG', 1: 'JPEG' });
	let cameraFocusMode = $state<Record<number, string | undefined>>({});
	let dslrSettingsSeq = 0;

	// Per-camera rotation lives in the page (NEH-71): this panel keeps no copy
	// of its own, only reads the `rotateDeg` prop and reports steps upward, so
	// it never drifts from the `LiveViewport` overlay.
	function stepRotation(delta: number) {
		const idx = selectedCameraIndex;
		const current = rotateDeg[idx] ?? 0;
		const next = (((current + delta) % 360) + 360) % 360;
		onRotateDegChange?.(idx, next);
	}

	// WB calibration state
	let isWbCalibrating = $state(false);
	let wbResultMsg: string | null = $state(null);
	let wbResultOk: boolean = $state(true);
	let wbResultTimer: ReturnType<typeof setTimeout> | null = null;

	// WB picker (click-to-neutralize) state
	let isWbPickerActive = $state(false);

	// Deactivate picker if the store is cleared externally (e.g. Escape)
	$effect(() => {
		if (!$wbSamplingStore.active) {
			isWbPickerActive = false;
		}
	});

	const selectedDevice = $derived(devices.find((d) => d.index === selectedCameraIndex));
	// A Pi camera whose lens the rpicam-still driver sets (NEH-500): the
	// calibration button without the diopter slider, and only for a camera
	// with a lens control.
	const hasLensCalibration = $derived(
		!hasFocusControl &&
			capabilities?.autofocus_calibration === true &&
			selectedDevice?.has_lens_control === true
	);
	const cameraDisplayName = $derived(
		selectedDevice
			? `${selectedDevice.label || selectedDevice.model || $m.cam_fallback_name} [${selectedCameraIndex}]`
			: `${$m.cam_fallback_name} ${selectedCameraIndex}`
	);

	// A stored name that is not one of SECTIONS is dropped. A section the
	// cameras connected do not show keeps its place in the list.
	const SECTIONS = ['basic', 'focus', 'settings', 'histogram'];
	function storedSections(): string[] {
		const raw = readStored(STORAGE_KEYS.cameraPanelSections);
		if (raw === null) return [...SECTIONS];
		try {
			const parsed: unknown = JSON.parse(raw);
			if (!Array.isArray(parsed)) return [...SECTIONS];
			return SECTIONS.filter((s) => parsed.includes(s));
		} catch {
			return [...SECTIONS];
		}
	}
	let openSections = $state(storedSections());

	let showCameraDropdown = $state(false);

	// The open Basic dropdown; only one is open at a time.
	let openDropdown = $state<'shutter' | 'iso' | 'aperture' | 'format' | null>(null);

	// Viewport coordinates of the open Basic dropdown, recalculated each time
	// one opens (see `openBasicDropdown`).
	let dropdownPos = $state({ top: 0, left: 0, width: 0 });

	// References to the dropdown trigger buttons of Basic
	let shutterBtnEl = $state<HTMLElement | null>(null);
	let isoBtnEl = $state<HTMLElement | null>(null);
	let apertureBtnEl = $state<HTMLElement | null>(null);
	let formatBtnEl = $state<HTMLElement | null>(null);

	let temperature = $state(0); // -100 to +100
	let tint = $state(0); // -100 to +100
	let exposure = $state(0); // -3 to +3

	// Shutter speed options useful for scanning (fixed lighting, no motion)
	const shutterOptions = [
		'1/1000s',
		'1/500s',
		'1/250s',
		'1/125s',
		'1/60s',
		'1/30s',
		'1/15s',
		'1/8s',
		'1/4s',
		'1/2s',
		'1s',
		'1.6s',
		'2s',
		'3.2s',
		'4s'
	];
	// ISO options: keep low for archival quality (IMX519 analogue gain max ≈ 16× = ISO 1600)
	const isoOptions = ['100', '200', '400', '800', '1600'];
	const apertureOptions = [
		'1.4',
		'2.0',
		'2.8',
		'4.0',
		'5.6',
		'8.0',
		'11.0',
		'13.0',
		'16.0',
		'22.0'
	];

	// DSLR shutter options — PTP format (no 's' suffix, Canon EOS 1500D range)
	const dsrlShutterOptions = [
		'1/2000',
		'1/1000',
		'1/500',
		'1/250',
		'1/125',
		'1/60',
		'1/30',
		'1/15',
		'1/8',
		'1/4',
		'1/2',
		'1',
		'2',
		'4'
	];
	// DSLR ISO options (Canon EOS 1500D)
	const dsrlIsoOptions = ['100', '200', '400', '800', '1600', '3200', '6400', '12800'];
	// DSLR aperture options (common values — camera will reject unsupported ones)
	const dsrlApertureOptions = [
		'3.5',
		'4.0',
		'4.5',
		'5.0',
		'5.6',
		'6.3',
		'7.1',
		'8',
		'9',
		'10',
		'11',
		'13',
		'16',
		'18',
		'20',
		'22'
	];
	// The selector's name for a format as a camera or backend reports it. A
	// gphoto2 body reports its PTP widget value ("L", "RAW + L", "RAW"); a T7
	// in RAW writes one CR2 holding the JPEG, which is RAW+JPEG here. "RAW" is
	// also the backend's old name for RAW+JPEG.
	function formatName(value: string): string {
		if (value === 'L') return 'JPEG';
		if (value === 'RAW' || value === 'RAW + L') return 'RAW+JPEG';
		return value;
	}

	// The line under the selector: what the selected format saves on this
	// camera type.
	function formatNote(value: string): string | null {
		if (value === 'JPEG') return $m.cam_format_note_jpeg;
		if (value !== 'RAW+JPEG') return null;
		if (isDSLR) return $m.cam_format_note_raw_dslr;
		if (isChdk) return $m.cam_format_note_raw_chdk;
		return null;
	}

	// The Basic dropdowns sit outside the panel with `position: fixed`, so the
	// scrolling panel does not clip them; each opens below its trigger button.
	function openBasicDropdown(which: 'shutter' | 'iso' | 'aperture' | 'format') {
		if (openDropdown === which) {
			openDropdown = null;
			return;
		}

		const btnEl =
			which === 'shutter'
				? shutterBtnEl
				: which === 'iso'
					? isoBtnEl
					: which === 'aperture'
						? apertureBtnEl
						: formatBtnEl;

		if (btnEl) {
			const rect = btnEl.getBoundingClientRect();
			dropdownPos = {
				top: rect.bottom + 4,
				left: rect.left,
				width: rect.width
			};
		}
		openDropdown = which;
	}

	function toggleSection(section: string) {
		openSections = openSections.includes(section)
			? openSections.filter((s) => s !== section)
			: [...openSections, section];
		writeStored(STORAGE_KEYS.cameraPanelSections, JSON.stringify(openSections));
	}

	function showFocusResult(ok: boolean, msg: string) {
		focusResultOk = ok;
		focusResultMsg = msg;
		if (focusResultTimer) clearTimeout(focusResultTimer);
		focusResultTimer = setTimeout(() => {
			focusResultMsg = null;
		}, 5000);
	}

	async function handleAutoFocus() {
		const idx = selectedCameraIndex;
		try {
			isFocusing = true;
			const result = await camerasApi.calibrate({ camera_index: idx });
			// The backend's `error` is never shown (focus-calibration.ts).
			const outcome = calibrationOutcome(result, $m);
			if (outcome.ok) {
				if (outcome.lensPosition !== null) lensPosition = outcome.lensPosition;
				cameraStatus.reportSuccess();
			} else {
				if (result.error) console.error('[CameraControls] Focus calibration failed:', result.error);
				cameraStatus.reportFailure(outcome.text);
			}
			showFocusResult(outcome.ok, outcome.text);
		} catch (e) {
			// Another person's quick scan holds the cameras (NEH-354): say who.
			const msg = cameraHoldText(e, $m) ?? $m.cam_af_error;
			cameraStatus.reportFailure(msg);
			showFocusResult(false, msg);
		} finally {
			isFocusing = false;
		}
	}

	function showWbResult(ok: boolean, msg: string) {
		wbResultOk = ok;
		wbResultMsg = msg;
		if (wbResultTimer) clearTimeout(wbResultTimer);
		wbResultTimer = setTimeout(() => {
			wbResultMsg = null;
		}, 5000);
	}

	// Writes two calibrated gains to the camera, with automatic white balance
	// off; fewer are not written. A refused write is otherwise ignored; a
	// refusal by another person's quick scan is said, and then it returns false.
	async function applyWbGains(idx: number, gains: number[] | undefined): Promise<boolean> {
		if (!gains || gains.length < 2) return true;
		try {
			await camerasApi.setCameraControls(idx, {
				awb_enable: false,
				colour_gains: [gains[0], gains[1]]
			});
		} catch (e) {
			if (reportHold(e)) {
				showWbResult(false, cameraHoldText(e, $m) ?? $m.cam_wb_error);
				return false;
			}
		}
		return true;
	}

	async function handleWbCalibration() {
		const idx = selectedCameraIndex;
		try {
			isWbCalibrating = true;
			const result = await camerasApi.calibrateWhiteBalance({ camera_index: idx });
			if (result.success) {
				// Refresh device list so selectedDevice.awb_gains picks up new values
				await cameraRefresh.read(listDevices);
				// Reset sliders to neutral; the new baseGains already encodes the calibrated WB
				temperature = 0;
				tint = 0;
				// Apply the calibrated gains immediately
				if (!(await applyWbGains(idx, result.awb_gains))) return;
				cameraStatus.reportSuccess();
				showWbResult(true, $m.cam_wb_calibrated(result.colour_temperature ?? null));
			} else {
				const msg = result.error ?? $m.cam_wb_failed;
				cameraStatus.reportFailure(msg);
				showWbResult(false, msg);
			}
		} catch (e) {
			const msg = cameraHoldText(e, $m) ?? $m.cam_wb_error;
			cameraStatus.reportFailure(msg);
			showWbResult(false, msg);
		} finally {
			isWbCalibrating = false;
		}
	}

	// WB picker (click to neutralize). Puts `LiveViewport` into sampling mode.
	// When the operator clicks a white or neutral area, the gain correction is
	// computed and saved to the camera registry.
	//
	// Formula: neutral_gray = (R+G+B)/3
	//   new_red_gain  = baseGains[0] * (gray / R)
	//   new_blue_gain = baseGains[1] * (gray / B)
	// This corrects the difference between the observed colour and neutral
	// grey, relative to the stored calibration gains.
	function handleWbPicker() {
		if (isWbPickerActive) {
			// Toggle off — cancel sampling
			wbSamplingStore.set({ active: false, cameraIndex: 0, onSample: null });
			isWbPickerActive = false;
			return;
		}
		isWbPickerActive = true;
		wbSamplingStore.set({
			active: true,
			cameraIndex: selectedCameraIndex,
			onSample: (r: number, g: number, b: number) => applyPickedWb(r, g, b)
		});
	}

	async function applyPickedWb(r: number, g: number, b: number) {
		isWbPickerActive = false;
		const idx = selectedCameraIndex;

		if (r === 0 && b === 0) {
			showWbResult(false, $m.cam_wb_invalid_pixel);
			return;
		}
		const gray = (r + g + b) / 3;
		const safeR = Math.max(r, 1);
		const safeB = Math.max(b, 1);
		const newRed = Math.max(0.1, Math.min(8.0, baseGains[0] * (gray / safeR)));
		const newBlue = Math.max(0.1, Math.min(8.0, baseGains[1] * (gray / safeB)));
		const gains: [number, number] = [newRed, newBlue];

		try {
			isWbCalibrating = true;
			// Apply to camera immediately so preview updates
			await camerasApi.setCameraControls(idx, { awb_enable: false, colour_gains: gains });
			// Persist to registry
			const result = await camerasApi.commitWhiteBalance(idx, gains);
			if (result.success) {
				await cameraRefresh.read(listDevices);
				temperature = 0;
				tint = 0;
				cameraStatus.reportSuccess();
				showWbResult(true, $m.cam_wb_sampled(newRed, newBlue));
			} else {
				showWbResult(false, result.error ?? $m.cam_wb_save_error);
			}
		} catch (e) {
			showWbResult(false, cameraHoldText(e, $m) ?? $m.cam_wb_apply_error);
		} finally {
			isWbCalibrating = false;
		}
	}

	// A write refused because another person's quick scan holds the cameras
	// is shown in the banner, with that person's name; true when it was.
	function reportHold(error: unknown): boolean {
		const held = cameraHoldText(error, $m);
		if (held === null) return false;
		cameraStatus.reportFailure(held, null, cameraHoldOf(error));
		return true;
	}

	function handleFocusSlider(value: number) {
		lensPosition = value;
		if (focusDebounce) clearTimeout(focusDebounce);
		focusDebounce = setTimeout(async () => {
			try {
				await camerasApi.setFocus(selectedCameraIndex, value);
			} catch (e) {
				// Otherwise silent; the preview shows the actual focus.
				reportHold(e);
			}
		}, 150);
	}

	function handleZoomSlider(value: number) {
		cameraZoom = { ...cameraZoom, [selectedCameraIndex]: value };
		if (zoomDebounce) clearTimeout(zoomDebounce);
		zoomDebounce = setTimeout(async () => {
			try {
				await camerasApi.setCameraControls(selectedCameraIndex, { zoom_factor: value });
			} catch (e) {
				reportHold(e);
			}
		}, 150);
	}

	$effect(() => {
		if (cameraMode === 'single') {
			selectedCameraIndex = 0;
		}
	});

	// ---------------------------------------------------------------------------
	// Sync parent display values when the selected camera changes
	// so LiveViewport metadata bar stays up to date.
	// ---------------------------------------------------------------------------
	$effect(() => {
		onShutterSpeedChange(cameraShutter[selectedCameraIndex] ?? '1/125s');
		onIsoChange(cameraIso[selectedCameraIndex] ?? '100');
	});

	$effect(() => {
		const dev = devices.find((d) => d.index === selectedCameraIndex);
		if (dev?.lens_position !== undefined) {
			lensPosition = dev.lens_position;
		}
	});

	// ---------------------------------------------------------------------------
	// HELPERS: Settings sliders → camera controls
	// ---------------------------------------------------------------------------

	/** Parse shutter-speed string "1/8000s" or "1.6s" → microseconds integer */
	function parseShutterUs(s: string): number {
		const frac = s.match(/^([\d.]+)\/([\d.]+)s$/);
		if (frac) return Math.round((parseFloat(frac[1]) / parseFloat(frac[2])) * 1_000_000);
		return Math.round(parseFloat(s) * 1_000_000);
	}

	// Live settings from the sliders and the shutter and ISO pickers are
	// coalesced. `pendingControls` holds every key requested since the last
	// send (a later value for a key replaces an earlier one) and
	// `pendingCamera` the camera those keys were requested for. One timer
	// sends the merged request, so settings of different kinds changed within
	// the debounce window all reach the camera.
	let settingsDebounce: ReturnType<typeof setTimeout> | null = null;
	let pendingControls: CameraControlsRequest | null = null;
	let pendingCamera = 0;

	/** Send the pending request now, to the camera it was made for. */
	function flushSettings() {
		if (settingsDebounce) {
			clearTimeout(settingsDebounce);
			settingsDebounce = null;
		}
		if (!pendingControls) return;
		const controls = pendingControls;
		const index = pendingCamera;
		pendingControls = null;
		camerasApi.setCameraControls(index, controls).catch((e) => {
			// Otherwise silent; the camera may be unavailable.
			reportHold(e);
		});
	}

	/** Queue camera controls for the backend. A 0 ms delay sends at once. */
	function applySettings(controls: CameraControlsRequest, debounceMs = 200) {
		// A request for another camera is never merged into this one.
		if (pendingControls && pendingCamera !== selectedCameraIndex) flushSettings();
		pendingCamera = selectedCameraIndex;
		pendingControls = { ...pendingControls, ...controls };
		if (settingsDebounce) clearTimeout(settingsDebounce);
		settingsDebounce = null;
		if (debounceMs <= 0) {
			flushSettings();
		} else {
			settingsDebounce = setTimeout(flushSettings, debounceMs);
		}
	}

	/** Base AWB gains from calibration (fallback to neutral [2.0, 1.5]) */
	const baseGains = $derived<[number, number]>(
		selectedDevice?.awb_gains && selectedDevice.awb_gains.length >= 2
			? [selectedDevice.awb_gains[0], selectedDevice.awb_gains[1]]
			: [2.0, 1.5]
	);

	/** Compute colour_gains from temperature/tint sliders */
	function computeColourGains(temp: number, t: number): [number, number] {
		const tempF = temp * 0.004; // ±0.4 range over ±100
		const tintF = t * 0.003; // ±0.3 range over ±100
		const red = Math.max(0.1, Math.min(8.0, baseGains[0] * (1 + tempF - tintF)));
		const blue = Math.max(0.1, Math.min(8.0, baseGains[1] * (1 - tempF + tintF)));
		return [red, blue];
	}

	// Only the latest request writes: a slow mount-time failure must not
	// undo the answer that came after a successful reconnect.
	let capabilitiesSeq = 0;
	async function loadCapabilities() {
		const seq = ++capabilitiesSeq;
		try {
			const caps = await camerasApi.getCapabilities();
			if (seq !== capabilitiesSeq) return;
			capabilities = caps;
			capabilitiesFailed = false;
		} catch (err) {
			if (seq !== capabilitiesSeq) return;
			// A dead session already sends the operator to the login screen.
			if (err instanceof AuthError && err.status === 401) return;
			capabilities = null;
			capabilitiesFailed = true;
		}
	}

	// Right after a boot the appliance can answer before gphoto2 has found or
	// identified every body (an empty list, a missing row, a placeholder id).
	// The page seeds each camera's saved rotation from what this panel
	// publishes, so it asks again on a short backoff until the list is
	// complete for the capture mode; the cap keeps a rig that is genuinely
	// short of a camera from polling for the whole session. Reconnect remains the operator's lever.
	const DEVICE_RETRY_DELAYS_MS = [1000, 2000, 4000, 8000];
	let deviceRetryTimer: ReturnType<typeof setTimeout> | null = null;
	let unmounted = false;

	async function readDevicesUntilComplete() {
		for (let attempt = 0; ; attempt++) {
			let sessionEnded = false;
			await cameraRefresh.read(listDevices, (err) => {
				// A dead session already sends the operator to the login screen.
				if (err instanceof AuthError && err.status === 401) sessionEnded = true;
			});
			if (unmounted || sessionEnded || isDeviceListComplete(devices, cameraMode)) return;
			if (attempt >= DEVICE_RETRY_DELAYS_MS.length) return;
			await new Promise<void>((resolve) => {
				deviceRetryTimer = setTimeout(resolve, DEVICE_RETRY_DELAYS_MS[attempt]);
			});
			deviceRetryTimer = null;
			if (unmounted) return;
		}
	}

	onMount(() => {
		void loadCapabilities();
		void readDevicesUntilComplete();
		return () => {
			unmounted = true;
			if (deviceRetryTimer) clearTimeout(deviceRetryTimer);
			// Settings still waiting for the debounce are sent, not dropped.
			flushSettings();
		};
	});

	// Reconnect cameras: rescans the USB ports and closes stale sessions
	// (NEH-229). It applies to every backend, not only DSLRs — a camera can
	// disconnect or go to sleep under gphoto2 and picamera2 alike.
	// A failed reconnect shows translated text only: the message naming the
	// person whose quick scan holds the cameras, or none. The backend's own
	// detail goes to the console.
	let rescanInFlight = $state(false);
	let rescanFailed = $state(false);
	let rescanHeld = $state<string | null>(null);

	async function rescanCameras() {
		if (rescanInFlight) return;
		rescanInFlight = true;
		try {
			await cameraRefresh.reconnect(() => stamped(() => camerasApi.rescan()));
			rescanFailed = false;
			rescanHeld = null;
			onRescan?.();
			// The cameras connected may now be of another kind (NEH-252).
			loadCameraKind({ fresh: true });
			// Reconnecting is the remedy the failure message offers, so the
			// capabilities are asked for again once the cameras are back.
			await loadCapabilities();
		} catch (err) {
			if (err instanceof AuthError && err.status === 401) return;
			console.error('[CameraControls] Could not reconnect the cameras:', err);
			rescanHeld = cameraHoldText(err, $m);
			rescanFailed = true;
		} finally {
			rescanInFlight = false;
		}
	}

	// The settings route serves a DSLR and any camera that offers a format
	// choice; a CHDK camera answers with its stored format alone.
	$effect(() => {
		if (!isDSLR && !hasFormatChoice) return;
		const idx = selectedCameraIndex;
		const seq = ++dslrSettingsSeq;
		camerasApi
			.getDSLRSettings(idx)
			.then((s) => {
				// Only the latest response writes the DSLR state; a stale response that
				// arrives late is discarded (the same guard as the dashboard capture).
				if (seq !== dslrSettingsSeq) return;
				if (s.shutter_speed) cameraShutter = { ...cameraShutter, [idx]: s.shutter_speed };
				if (s.iso) cameraIso = { ...cameraIso, [idx]: s.iso };
				if (s.aperture) cameraDslrAperture = { ...cameraDslrAperture, [idx]: s.aperture };
				if (s.image_format) {
					cameraDslrFormat = { ...cameraDslrFormat, [idx]: formatName(s.image_format) };
				}
				// Store it even when undefined: a reconnection that loses the value
				// must clear the warning, not keep the last one read (NEH-76).
				cameraFocusMode = { ...cameraFocusMode, [idx]: s.focus_mode };
			})
			.catch(() => {}); // Silent: the camera may not be connected.
	});

	// ---------------------------------------------------------------------------
	// DSLR: helper to apply DSLR settings asynchronously (silent fail)
	// ---------------------------------------------------------------------------
	async function applyDSLRSettingsFn(settings: DSLRSettingsUpdate) {
		try {
			await camerasApi.applyDSLRSettings(selectedCameraIndex, settings);
		} catch (e) {
			// Otherwise silent; the camera may be unavailable.
			reportHold(e);
		} finally {
			onSettingsWritten?.();
		}
	}
</script>

<div class="sidebar-wrapper s-routes-live-preview-camera-controls">
	{#if !sidebarOpen}
		<div class="icon-strip s-routes-live-preview-camera-controls">
			<button
				class="strip-btn toggle s-routes-live-preview-camera-controls"
				onclick={() => setSidebarOpen(true)}
				aria-label={$m.cam_panel_expand_aria}
			>
				<svg
					class="s-routes-live-preview-camera-controls"
					width="18"
					height="18"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
				>
					<circle class="s-routes-live-preview-camera-controls" cx="12" cy="12" r="3" />
					<path
						class="s-routes-live-preview-camera-controls"
						d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"
					/>
				</svg>
			</button>
		</div>
	{:else}
		<div class="controls-panel s-routes-live-preview-camera-controls">
			<div class="panel-header s-routes-live-preview-camera-controls">
				<h2 class="panel-title s-routes-live-preview-camera-controls">{$m.cam_panel_title}</h2>
				<button
					class="collapse-btn s-routes-live-preview-camera-controls"
					onclick={() => {
						setSidebarOpen(false);
						onSettingsClosed?.();
					}}
					aria-label={$m.cam_panel_collapse}
				>
					<svg
						class="s-routes-live-preview-camera-controls"
						width="16"
						height="16"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<polyline class="s-routes-live-preview-camera-controls" points="15 18 9 12 15 6" />
					</svg>
				</button>
			</div>

			<div class="panel-body s-routes-live-preview-camera-controls">
				<div class="camera-mode-row s-routes-live-preview-camera-controls">
					<label class="radio-label s-routes-live-preview-camera-controls">
						<div
							class="radio-circle s-routes-live-preview-camera-controls"
							class:active={cameraMode === 'single'}
							style="border-color: {cameraMode === 'single'
								? 'var(--color-light)'
								: 'var(--color-light-grey)'}"
						>
							{#if cameraMode === 'single'}<div
									class="radio-dot s-routes-live-preview-camera-controls"
									style="background: var(--color-light)"
								></div>{/if}
						</div>
						<span
							class="s-routes-live-preview-camera-controls"
							style="color: {cameraMode === 'single'
								? 'var(--color-light)'
								: 'var(--color-light-grey)'}; font-size: 12px;">{$m.cam_mode_single}</span
						>
						<input
							class="s-routes-live-preview-camera-controls"
							type="radio"
							style="display:none"
							checked={cameraMode === 'single'}
							onchange={() => onCameraModeChange('single')}
						/>
					</label>

					<label class="radio-label s-routes-live-preview-camera-controls">
						<div
							class="radio-circle s-routes-live-preview-camera-controls"
							style="border-color: {cameraMode === 'double'
								? 'var(--color-primary)'
								: 'var(--color-light-grey)'}"
						>
							{#if cameraMode === 'double'}<div
									class="radio-dot s-routes-live-preview-camera-controls"
									style="background: var(--color-primary)"
								></div>{/if}
						</div>
						<span
							class="s-routes-live-preview-camera-controls"
							style="color: {cameraMode === 'double'
								? 'var(--color-light)'
								: 'var(--color-light-grey)'}; font-size: 12px;">{$m.cam_mode_double}</span
						>
						<input
							class="s-routes-live-preview-camera-controls"
							type="radio"
							style="display:none"
							checked={cameraMode === 'double'}
							onchange={() => onCameraModeChange('double')}
						/>
					</label>
				</div>

				<div class="relative s-routes-live-preview-camera-controls">
					<button
						class="camera-selector s-routes-live-preview-camera-controls"
						onclick={() => cameraMode === 'double' && (showCameraDropdown = !showCameraDropdown)}
						style="cursor: {cameraMode === 'double' ? 'pointer' : 'default'}"
					>
						<svg
							class="s-routes-live-preview-camera-controls"
							width="16"
							height="16"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2"
						>
							<path
								class="s-routes-live-preview-camera-controls"
								d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"
							/>
							<circle class="s-routes-live-preview-camera-controls" cx="12" cy="13" r="4" />
						</svg>
						<span class="camera-name s-routes-live-preview-camera-controls">
							{cameraDisplayName}
						</span>
						{#if selectedDevice?.calibrated}
							<span class="cal-dot s-routes-live-preview-camera-controls" title={$m.cam_calibrated}
								>✓</span
							>
						{/if}
						{#if cameraMode === 'double'}
							<svg
								class="s-routes-live-preview-camera-controls"
								width="14"
								height="14"
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="2"
							>
								<polyline class="s-routes-live-preview-camera-controls" points="6 9 12 15 18 9" />
							</svg>
						{/if}
					</button>

					{#if showCameraDropdown && cameraMode === 'double'}
						<!-- svelte-ignore a11y_click_events_have_key_events -->
						<!-- svelte-ignore a11y_no_static_element_interactions -->
						<div
							class="fixed-backdrop s-routes-live-preview-camera-controls"
							onclick={() => (showCameraDropdown = false)}
						></div>
						<div class="camera-dropdown s-routes-live-preview-camera-controls">
							{#each devices as device (device.index)}
								<button
									class="camera-option s-routes-live-preview-camera-controls"
									class:selected={selectedCameraIndex === device.index}
									onclick={() => {
										selectedCameraIndex = device.index;
										showCameraDropdown = false;
									}}
								>
									<svg
										class="s-routes-live-preview-camera-controls"
										width="14"
										height="14"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
									>
										<path
											class="s-routes-live-preview-camera-controls"
											d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"
										/>
										<circle class="s-routes-live-preview-camera-controls" cx="12" cy="13" r="4" />
									</svg>
									{`${device.label || device.model || $m.cam_fallback_name} [${device.index}]`}
									{#if device.calibrated}
										<span
											class="cal-dot s-routes-live-preview-camera-controls"
											title={$m.cam_calibrated}>✓</span
										>
									{/if}
								</button>
							{/each}
							{#if devices.length === 0}
								<div
									class="camera-option s-routes-live-preview-camera-controls"
									style="opacity:0.5; cursor:default"
								>
									{$m.cam_none_detected}
								</div>
							{/if}
						</div>
					{/if}
				</div>

				<div class="camera-status-row s-routes-live-preview-camera-controls">
					<span
						class="status-dot s-routes-live-preview-camera-controls"
						class:dot-connected={selectedDevice !== undefined}
						class:dot-disconnected={selectedDevice === undefined}
					></span>
					{#if selectedDevice !== undefined}
						<span class="status-label s-routes-live-preview-camera-controls"
							>{$m.cam_connected}</span
						>
					{:else}
						<span class="status-label status-warn s-routes-live-preview-camera-controls"
							>{$m.camera_not_detected}</span
						>
					{/if}
				</div>

				{#if setupControls}
					<!-- ── Reconnect cameras (NEH-229) ── -->
					<div class="reconnect-row s-routes-live-preview-camera-controls">
						<button
							class="btn-reconnect s-routes-live-preview-camera-controls"
							disabled={rescanInFlight}
							onclick={rescanCameras}
						>
							{$m.cam_reconnect}
						</button>
						{#if rescanFailed}
							<p class="text-error focus-result-msg s-routes-live-preview-camera-controls">
								{$m.cam_reconnect_error}{#if rescanHeld}: {rescanHeld}{/if}
							</p>
						{/if}
					</div>

					<div class="accordion-block s-routes-live-preview-camera-controls">
						<button
							class="accordion-trigger s-routes-live-preview-camera-controls"
							onclick={() => toggleSection('basic')}
						>
							<div class="acc-left s-routes-live-preview-camera-controls">
								<span class="s-routes-live-preview-camera-controls">{$m.cam_section_basic}</span>
								<span
									class="info-wrap s-routes-live-preview-camera-controls"
									title={$m.cam_section_basic_info}
									aria-hidden="true"
								>
									<svg
										width="12"
										height="12"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
										class="info-icon s-routes-live-preview-camera-controls"
									>
										<circle
											class="s-routes-live-preview-camera-controls"
											cx="12"
											cy="12"
											r="10"
										/><line
											class="s-routes-live-preview-camera-controls"
											x1="12"
											y1="8"
											x2="12"
											y2="12"
										/><line
											class="s-routes-live-preview-camera-controls"
											x1="12"
											y1="16"
											x2="12.01"
											y2="16"
										/>
									</svg>
								</span>
							</div>
							<svg
								width="14"
								height="14"
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="2"
								class="chevron s-routes-live-preview-camera-controls"
								class:rotated={openSections.includes('basic')}
							>
								<polyline class="s-routes-live-preview-camera-controls" points="6 9 12 15 18 9" />
							</svg>
						</button>

						{#if openSections.includes('basic')}
							<div class="accordion-content s-routes-live-preview-camera-controls">
								<div class="control-row s-routes-live-preview-camera-controls">
									<span class="control-label s-routes-live-preview-camera-controls"
										>{$m.cam_orientation}</span
									>
									<div class="orientation-row s-routes-live-preview-camera-controls">
										<button
											class="rotate-step-btn s-routes-live-preview-camera-controls"
											onclick={() => stepRotation(-90)}
											aria-label={$m.cam_rotate_ccw}
										>
											<svg
												class="s-routes-live-preview-camera-controls"
												width="14"
												height="14"
												viewBox="0 0 24 24"
												fill="none"
												stroke="currentColor"
												stroke-width="2.5"
											>
												<path
													class="s-routes-live-preview-camera-controls"
													d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"
												/>
												<path class="s-routes-live-preview-camera-controls" d="M3 3v5h5" />
											</svg>
										</button>
										<span class="orientation-label s-routes-live-preview-camera-controls"
											>{rotateDeg[selectedCameraIndex] ?? 0}°</span
										>
										<button
											class="rotate-step-btn s-routes-live-preview-camera-controls"
											onclick={() => stepRotation(90)}
											aria-label={$m.cam_rotate_cw}
										>
											<svg
												class="s-routes-live-preview-camera-controls"
												width="14"
												height="14"
												viewBox="0 0 24 24"
												fill="none"
												stroke="currentColor"
												stroke-width="2.5"
											>
												<path
													class="s-routes-live-preview-camera-controls"
													d="M21 12a9 9 0 1 1-9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"
												/>
												<path class="s-routes-live-preview-camera-controls" d="M21 3v5h-5" />
											</svg>
										</button>
									</div>
								</div>

								{#if capabilitiesFailed}
									<p
										class="controls-unavailable s-routes-live-preview-camera-controls"
										role="alert"
									>
										{$m.cam_capabilities_failed}
									</p>
								{:else if capabilities}
									{#if hasExposurePickers}
										<div class="control-row s-routes-live-preview-camera-controls">
											<span class="control-label s-routes-live-preview-camera-controls"
												>{$m.cam_shutter}</span
											>
											<!-- `bind:this` gives `openBasicDropdown` the button's position -->
											<button
												bind:this={shutterBtnEl}
												class="control-btn s-routes-live-preview-camera-controls"
												class:open={openDropdown === 'shutter'}
												onclick={() => openBasicDropdown('shutter')}
											>
												<span class="s-routes-live-preview-camera-controls"
													>{cameraShutter[selectedCameraIndex] ?? '1/125s'}</span
												>
												<svg
													class="s-routes-live-preview-camera-controls"
													width="14"
													height="14"
													viewBox="0 0 24 24"
													fill="none"
													stroke="currentColor"
													stroke-width="2"
													style="transform: rotate({openDropdown === 'shutter'
														? 180
														: 0}deg); transition: transform 0.2s"
												>
													<polyline
														class="s-routes-live-preview-camera-controls"
														points="6 9 12 15 18 9"
													/>
												</svg>
											</button>
										</div>

										<div class="control-row s-routes-live-preview-camera-controls">
											<span class="control-label s-routes-live-preview-camera-controls">ISO</span>
											<button
												bind:this={isoBtnEl}
												class="control-btn s-routes-live-preview-camera-controls"
												class:open={openDropdown === 'iso'}
												onclick={() => openBasicDropdown('iso')}
											>
												<span class="s-routes-live-preview-camera-controls"
													>{cameraIso[selectedCameraIndex] ?? '100'}</span
												>
												<svg
													class="s-routes-live-preview-camera-controls"
													width="14"
													height="14"
													viewBox="0 0 24 24"
													fill="none"
													stroke="currentColor"
													stroke-width="2"
													style="transform: rotate({openDropdown === 'iso'
														? 180
														: 0}deg); transition: transform 0.2s"
												>
													<polyline
														class="s-routes-live-preview-camera-controls"
														points="6 9 12 15 18 9"
													/>
												</svg>
											</button>
										</div>
									{/if}

									{#if selectedDevice?.has_aperture_control}
										<div class="control-row s-routes-live-preview-camera-controls">
											<span class="control-label s-routes-live-preview-camera-controls"
												>{$m.cam_aperture}</span
											>
											<button
												bind:this={apertureBtnEl}
												class="control-btn s-routes-live-preview-camera-controls"
												class:open={openDropdown === 'aperture'}
												onclick={() => openBasicDropdown('aperture')}
											>
												<span class="s-routes-live-preview-camera-controls"
													>{isDSLR
														? (cameraDslrAperture[selectedCameraIndex] ?? '5.6')
														: aperture}</span
												>
												<svg
													class="s-routes-live-preview-camera-controls"
													width="14"
													height="14"
													viewBox="0 0 24 24"
													fill="none"
													stroke="currentColor"
													stroke-width="2"
													style="transform: rotate({openDropdown === 'aperture'
														? 180
														: 0}deg); transition: transform 0.2s"
												>
													<polyline
														class="s-routes-live-preview-camera-controls"
														points="6 9 12 15 18 9"
													/>
												</svg>
											</button>
										</div>
									{/if}

									{#if hasFormatChoice}
										{@const selectedFormat = cameraDslrFormat[selectedCameraIndex] ?? 'JPEG'}
										{@const note = formatNote(selectedFormat)}
										<div class="control-row s-routes-live-preview-camera-controls">
											<span class="control-label s-routes-live-preview-camera-controls"
												>{$m.cam_format}</span
											>
											<button
												bind:this={formatBtnEl}
												class="control-btn s-routes-live-preview-camera-controls"
												class:open={openDropdown === 'format'}
												onclick={() => openBasicDropdown('format')}
											>
												<span class="s-routes-live-preview-camera-controls">{selectedFormat}</span>
												<svg
													class="s-routes-live-preview-camera-controls"
													width="14"
													height="14"
													viewBox="0 0 24 24"
													fill="none"
													stroke="currentColor"
													stroke-width="2"
													style="transform: rotate({openDropdown === 'format'
														? 180
														: 0}deg); transition: transform 0.2s"
												>
													<polyline
														class="s-routes-live-preview-camera-controls"
														points="6 9 12 15 18 9"
													/>
												</svg>
											</button>
										</div>
										{#if note}
											<p class="dslr-note s-routes-live-preview-camera-controls">{note}</p>
										{/if}
									{/if}
								{/if}
							</div>
						{/if}
					</div>

					<div class="accordion-block s-routes-live-preview-camera-controls">
						<button
							class="accordion-trigger s-routes-live-preview-camera-controls"
							onclick={() => toggleSection('focus')}
						>
							<div class="acc-left s-routes-live-preview-camera-controls">
								<span class="s-routes-live-preview-camera-controls">{$m.cam_section_focus}</span>
								<span
									class="info-wrap s-routes-live-preview-camera-controls"
									title={$m.cam_section_focus_info}
									aria-hidden="true"
								>
									<svg
										width="12"
										height="12"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
										class="info-icon s-routes-live-preview-camera-controls"
									>
										<circle
											class="s-routes-live-preview-camera-controls"
											cx="12"
											cy="12"
											r="10"
										/><line
											class="s-routes-live-preview-camera-controls"
											x1="12"
											y1="8"
											x2="12"
											y2="12"
										/><line
											class="s-routes-live-preview-camera-controls"
											x1="12"
											y1="16"
											x2="12.01"
											y2="16"
										/>
									</svg>
								</span>
							</div>
							<svg
								width="14"
								height="14"
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="2"
								class="chevron s-routes-live-preview-camera-controls"
								class:rotated={openSections.includes('focus')}
							>
								<polyline class="s-routes-live-preview-camera-controls" points="6 9 12 15 18 9" />
							</svg>
						</button>

						{#if openSections.includes('focus')}
							<div class="accordion-content s-routes-live-preview-camera-controls">
								{#snippet calibrationButton(label: string)}
									<!-- Autofocus -->
									<button
										class="btn-autofocus s-routes-live-preview-camera-controls"
										onclick={handleAutoFocus}
										disabled={isFocusing}
									>
										{#if isFocusing}
											<svg
												width="14"
												height="14"
												viewBox="0 0 24 24"
												fill="none"
												stroke="currentColor"
												stroke-width="2"
												class="spin-icon s-routes-live-preview-camera-controls"
											>
												<path
													class="s-routes-live-preview-camera-controls"
													d="M21 12a9 9 0 1 1-6.219-8.56"
												/>
											</svg>
											{$m.cam_focusing}
										{:else}
											{label}
										{/if}
									</button>
									{#if focusResultMsg}
										<p
											class:text-success={focusResultOk}
											class:text-error={!focusResultOk}
											class="focus-result-msg s-routes-live-preview-camera-controls"
										>
											{focusResultMsg}
										</p>
									{/if}
								{/snippet}
								{#if capabilitiesFailed}
									<p
										class="controls-unavailable s-routes-live-preview-camera-controls"
										role="alert"
									>
										{$m.cam_capabilities_failed}
									</p>
								{:else if hasFocusControl}
									{@render calibrationButton($m.cam_autofocus)}

									<div class="zoom-row s-routes-live-preview-camera-controls">
										<div class="zoom-header s-routes-live-preview-camera-controls">
											<span class="zoom-row-label s-routes-live-preview-camera-controls"
												>{$m.cam_manual_focus}</span
											>
											<span class="zoom-value s-routes-live-preview-camera-controls"
												>{formatDecimal(lensPosition ?? 0, $locale, 1, 1)} dpt</span
											>
										</div>
										<input
											type="range"
											class="zoom-slider s-routes-live-preview-camera-controls"
											min="0"
											max="10"
											step="0.1"
											value={lensPosition}
											oninput={(e) =>
												handleFocusSlider(Number((e.target as HTMLInputElement).value))}
											aria-label={$m.cam_focus_slider_aria}
										/>
										<div class="zoom-ticks s-routes-live-preview-camera-controls">
											<span
												class="s-routes-live-preview-camera-controls"
												title={$m.cam_focus_infinity}>∞</span
											>
											<span class="s-routes-live-preview-camera-controls">5 dpt</span>
											<span class="s-routes-live-preview-camera-controls" title={$m.cam_focus_macro}
												>10cm</span
											>
										</div>
									</div>

									<div class="zoom-row s-routes-live-preview-camera-controls">
										<div class="zoom-header s-routes-live-preview-camera-controls">
											<span class="zoom-row-label s-routes-live-preview-camera-controls">Zoom</span>
											<span class="zoom-value s-routes-live-preview-camera-controls">
												{formatDecimal(cameraZoom[selectedCameraIndex] ?? 1, $locale, 1, 1)}×
												{#if (cameraZoom[selectedCameraIndex] ?? 1) > 1}
													<button
														class="zoom-reset-btn s-routes-live-preview-camera-controls"
														onclick={() => handleZoomSlider(1)}
														aria-label={$m.cam_zoom_reset_aria}>{$m.cam_zoom_reset}</button
													>
												{/if}
											</span>
										</div>
										<input
											type="range"
											class="zoom-slider s-routes-live-preview-camera-controls"
											min="1"
											max="4"
											step="0.5"
											value={cameraZoom[selectedCameraIndex] ?? 1}
											oninput={(e) =>
												handleZoomSlider(Number((e.target as HTMLInputElement).value))}
											aria-label={$m.cam_zoom_slider_aria}
										/>
										<div class="zoom-ticks s-routes-live-preview-camera-controls">
											<span class="s-routes-live-preview-camera-controls">1×</span>
											<span class="s-routes-live-preview-camera-controls">2×</span>
											<span class="s-routes-live-preview-camera-controls">3×</span>
											<span class="s-routes-live-preview-camera-controls">4×</span>
										</div>
									</div>
								{:else if hasLensCalibration}
									{@render calibrationButton($m.cam_calibrate_focus)}
								{:else if isDSLR}
									<p class="dslr-note s-routes-live-preview-camera-controls">
										{$m.cam_dslr_note_p1}<strong class="s-routes-live-preview-camera-controls"
											>MF</strong
										>{$m.cam_dslr_note_p2}
										{$m.cam_dslr_note_p3}
									</p>
									{#if describeFocusMode(cameraFocusMode[selectedCameraIndex]) === 'auto'}
										<p
											class="dslr-note is-warning s-routes-live-preview-camera-controls"
											role="status"
										>
											{$m.cam_dslr_af_warning(cameraFocusMode[selectedCameraIndex] ?? '')}
										</p>
									{/if}
								{/if}
							</div>
						{/if}
					</div>

					<div class="accordion-block s-routes-live-preview-camera-controls">
						<button
							class="accordion-trigger s-routes-live-preview-camera-controls"
							onclick={() => toggleSection('settings')}
						>
							<div class="acc-left s-routes-live-preview-camera-controls">
								<span class="s-routes-live-preview-camera-controls">{$m.cam_section_settings}</span>
								<span
									class="info-wrap s-routes-live-preview-camera-controls"
									title={$m.cam_section_settings_info}
									aria-hidden="true"
								>
									<svg
										width="12"
										height="12"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
										class="info-icon s-routes-live-preview-camera-controls"
									>
										<circle
											class="s-routes-live-preview-camera-controls"
											cx="12"
											cy="12"
											r="10"
										/><line
											class="s-routes-live-preview-camera-controls"
											x1="12"
											y1="8"
											x2="12"
											y2="12"
										/><line
											class="s-routes-live-preview-camera-controls"
											x1="12"
											y1="16"
											x2="12.01"
											y2="16"
										/>
									</svg>
								</span>
							</div>
							<svg
								width="14"
								height="14"
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="2"
								class="chevron s-routes-live-preview-camera-controls"
								class:rotated={openSections.includes('settings')}
							>
								<polyline class="s-routes-live-preview-camera-controls" points="6 9 12 15 18 9" />
							</svg>
						</button>

						{#if openSections.includes('settings')}
							<div class="accordion-content settings-content s-routes-live-preview-camera-controls">
								{#if capabilitiesFailed}
									<p
										class="controls-unavailable s-routes-live-preview-camera-controls"
										role="alert"
									>
										{$m.cam_capabilities_failed}
									</p>
								{:else if hasLiveControls}
									<!-- White Balance -->
									<div class="settings-block s-routes-live-preview-camera-controls">
										<span class="settings-label s-routes-live-preview-camera-controls">
											{$m.cam_wb}
										</span>
										<div class="wb-row s-routes-live-preview-camera-controls">
											<!-- wb_auto: auto white balance calibration -->
											<button
												class="wb-pipette s-routes-live-preview-camera-controls"
												onclick={handleWbCalibration}
												disabled={isWbCalibrating}
												aria-label={$m.cam_wb_calibrate_aria}
												title={$m.cam_wb_calibrate_aria}
											>
												{#if isWbCalibrating}
													<span
														class="material-symbols-outlined icon-sm s-routes-live-preview-camera-controls"
														aria-hidden="true">sync</span
													>
												{:else}
													<span
														class="material-symbols-outlined icon-sm s-routes-live-preview-camera-controls"
														aria-hidden="true">wb_auto</span
													>
												{/if}
											</button>
											<!-- colorize: click-to-neutralize (experimental) -->
											<button
												class="wb-pipette wb-picker-btn s-routes-live-preview-camera-controls"
												class:wb-picker-active={isWbPickerActive}
												onclick={handleWbPicker}
												disabled={isWbCalibrating}
												aria-label={isWbPickerActive
													? $m.cam_wb_cancel_aria
													: $m.cam_wb_sample_aria}
												title={isWbPickerActive ? $m.cam_wb_cancel_aria : $m.cam_wb_sample_aria}
												aria-pressed={isWbPickerActive}
											>
												<span
													class="material-symbols-outlined icon-sm s-routes-live-preview-camera-controls"
													aria-hidden="true">colorize</span
												>
												<span class="wb-exp-badge s-routes-live-preview-camera-controls">exp</span>
											</button>
										</div>
										{#if isWbPickerActive}
											<p class="wb-picker-hint s-routes-live-preview-camera-controls">
												{$m.cam_wb_hint}
												<button
													class="wb-picker-cancel s-routes-live-preview-camera-controls"
													onclick={handleWbPicker}>{$m.common_cancel}</button
												>
											</p>
										{/if}
										{#if wbResultMsg}
											<p
												class:text-success={wbResultOk}
												class:text-error={!wbResultOk}
												class="focus-result-msg s-routes-live-preview-camera-controls"
											>
												{wbResultMsg}
											</p>
										{/if}
									</div>

									<div class="settings-block s-routes-live-preview-camera-controls">
										<span class="settings-label s-routes-live-preview-camera-controls"
											>{$m.cam_temperature}</span
										>
										<div class="slider-row s-routes-live-preview-camera-controls">
											<div class="slider-track-wrapper temp s-routes-live-preview-camera-controls">
												<input
													type="range"
													min="-100"
													max="100"
													bind:value={temperature}
													class="styled-range s-routes-live-preview-camera-controls"
													oninput={() =>
														applySettings({
															awb_enable: false,
															colour_gains: computeColourGains(temperature, tint)
														})}
												/>
											</div>
											<div class="slider-val s-routes-live-preview-camera-controls">
												{temperature}
											</div>
										</div>
									</div>

									<div class="settings-block s-routes-live-preview-camera-controls">
										<span class="settings-label s-routes-live-preview-camera-controls"
											>{$m.cam_tint}</span
										>
										<div class="slider-row s-routes-live-preview-camera-controls">
											<div class="slider-track-wrapper tint s-routes-live-preview-camera-controls">
												<input
													type="range"
													min="-100"
													max="100"
													bind:value={tint}
													class="styled-range s-routes-live-preview-camera-controls"
													oninput={() =>
														applySettings({
															awb_enable: false,
															colour_gains: computeColourGains(temperature, tint)
														})}
												/>
											</div>
											<div class="slider-val s-routes-live-preview-camera-controls">{tint}</div>
										</div>
									</div>

									<div class="settings-block exposure-block s-routes-live-preview-camera-controls">
										<span class="settings-label s-routes-live-preview-camera-controls"
											>{$m.cam_exposure}</span
										>
										<div
											class="exposure-val s-routes-live-preview-camera-controls"
											class:nonzero={exposure !== 0}
										>
											{exposure > 0 ? `+${exposure}` : exposure}
										</div>
										<input
											type="range"
											min="-3"
											max="3"
											step="1"
											bind:value={exposure}
											class="styled-range exposure-range s-routes-live-preview-camera-controls"
											oninput={() => applySettings({ ae_enable: true, exposure_value: exposure })}
										/>
										<div class="exposure-marks s-routes-live-preview-camera-controls">
											{#each [-3, -2, -1, 0, 1, 2, 3] as mark (mark)}
												<div
													class="e-mark s-routes-live-preview-camera-controls"
													class:active={mark === exposure}
												>
													<div class="e-tick s-routes-live-preview-camera-controls"></div>
													{#if Math.abs(mark) === 3 || mark === 0}
														<span class="s-routes-live-preview-camera-controls"
															>{mark > 0 ? `+${mark}` : mark}</span
														>
													{/if}
												</div>
											{/each}
										</div>
									</div>
								{:else}
									<!-- An empty section is what NEH-152 reported. A failed
                 capabilities request has its own message above; this one
                 covers a camera that lacks the controls. -->
									<p class="controls-unavailable s-routes-live-preview-camera-controls">
										{$m.cam_live_controls_unavailable}
									</p>
								{/if}
							</div>
						{/if}
					</div>
				{/if}

				<div class="accordion-block s-routes-live-preview-camera-controls">
					<button
						class="accordion-trigger s-routes-live-preview-camera-controls"
						onclick={() => toggleSection('histogram')}
					>
						<div class="acc-left s-routes-live-preview-camera-controls">
							<span class="s-routes-live-preview-camera-controls">{$m.cam_histogram}</span>
							<span
								class="info-wrap s-routes-live-preview-camera-controls"
								title={$m.cam_histogram_info}
								aria-hidden="true"
							>
								<svg
									width="12"
									height="12"
									viewBox="0 0 24 24"
									fill="none"
									stroke="currentColor"
									stroke-width="2"
									class="info-icon s-routes-live-preview-camera-controls"
								>
									<circle
										class="s-routes-live-preview-camera-controls"
										cx="12"
										cy="12"
										r="10"
									/><line
										class="s-routes-live-preview-camera-controls"
										x1="12"
										y1="8"
										x2="12"
										y2="12"
									/><line
										class="s-routes-live-preview-camera-controls"
										x1="12"
										y1="16"
										x2="12.01"
										y2="16"
									/>
								</svg>
							</span>
						</div>
						<svg
							width="14"
							height="14"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2"
							class="chevron s-routes-live-preview-camera-controls"
							class:rotated={openSections.includes('histogram')}
						>
							<polyline class="s-routes-live-preview-camera-controls" points="6 9 12 15 18 9" />
						</svg>
					</button>

					{#if openSections.includes('histogram')}
						{@const hist = $histogramStore[selectedCameraIndex] ?? { r: [], g: [], b: [] }}
						<!-- The store starts with thirty zeros per camera, so the array length
             does not tell "no data" from "measured": the check is whether any
             bar has height. A real image, even a black one, piles its pixels
             into the first bin and normalizes it to 100, so all zeros happen
             only when no frame has arrived. -->
						{@const hasData = hist.r.some((v) => v > 0)}
						<div class="accordion-content s-routes-live-preview-camera-controls">
							{#if hasData}
								<div class="histogram s-routes-live-preview-camera-controls">
									{#each { length: 30 } as _, i (i)}
										<div class="bar-group s-routes-live-preview-camera-controls">
											<div
												class="bar red s-routes-live-preview-camera-controls"
												style="height:{hist.r[i] ?? 0}%"
											></div>
											<div
												class="bar green s-routes-live-preview-camera-controls"
												style="height:{hist.g[i] ?? 0}%"
											></div>
											<div
												class="bar blue s-routes-live-preview-camera-controls"
												style="height:{hist.b[i] ?? 0}%"
											></div>
										</div>
									{/each}
								</div>
								<div class="hist-legend s-routes-live-preview-camera-controls">
									<div class="leg s-routes-live-preview-camera-controls">
										<div class="leg-dot r s-routes-live-preview-camera-controls"></div>
										<span class="s-routes-live-preview-camera-controls">R</span>
									</div>
									<div class="leg s-routes-live-preview-camera-controls">
										<div class="leg-dot g s-routes-live-preview-camera-controls"></div>
										<span class="s-routes-live-preview-camera-controls">G</span>
									</div>
									<div class="leg s-routes-live-preview-camera-controls">
										<div class="leg-dot b s-routes-live-preview-camera-controls"></div>
										<span class="s-routes-live-preview-camera-controls">B</span>
									</div>
								</div>
							{:else}
								<!-- Without this message an empty rectangle reads as something
                 broken rather than as a chart waiting for data. The message has
                 no box, like the one in the Settings section: the box belongs
                 to the chart, and with no chart there is no box. The R/G/B
                 legend is hidden too while there are no bars to explain. -->
								<p class="controls-unavailable s-routes-live-preview-camera-controls">
									{$m.cam_histogram_empty}
								</p>
							{/if}
						</div>
					{/if}
				</div>
			</div>
			<!-- /panel-body -->
		</div>
		<!-- /controls-panel -->
	{/if}<!-- /sidebarOpen -->
</div>
<!-- /sidebar-wrapper -->

<!-- Basic dropdowns, rendered outside the panel with `position: fixed` so the
     scrolling panel does not clip them -->
{#if openDropdown !== null}
	<!-- Invisible backdrop: a click outside the dropdown closes it -->
	<!-- svelte-ignore a11y_click_events_have_key_events -->
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		class="global-backdrop s-routes-live-preview-camera-controls"
		onclick={() => (openDropdown = null)}
	></div>

	<div
		class="global-dropdown s-routes-live-preview-camera-controls"
		style="top: {dropdownPos.top}px; left: {dropdownPos.left}px; width: {dropdownPos.width}px"
	>
		{#if openDropdown === 'shutter'}
			{#each isDSLR ? dsrlShutterOptions : shutterOptions as opt (opt)}
				<button
					class="s-routes-live-preview-camera-controls"
					class:selected={opt ===
						(cameraShutter[selectedCameraIndex] ?? (isDSLR ? '1/125' : '1/125s'))}
					onclick={() => {
						cameraShutter = { ...cameraShutter, [selectedCameraIndex]: opt };
						onShutterSpeedChange(opt);
						if (isDSLR) {
							applyDSLRSettingsFn({ shutter_speed: opt });
						} else {
							applySettings({ ae_enable: false, exposure_time_us: parseShutterUs(opt) }, 0);
						}
						openDropdown = null;
					}}>{opt}</button
				>
			{/each}
		{:else if openDropdown === 'iso'}
			{#each isDSLR ? dsrlIsoOptions : isoOptions as opt (opt)}
				<button
					class="s-routes-live-preview-camera-controls"
					class:selected={opt === (cameraIso[selectedCameraIndex] ?? '100')}
					onclick={() => {
						cameraIso = { ...cameraIso, [selectedCameraIndex]: opt };
						onIsoChange(opt);
						if (isDSLR) {
							applyDSLRSettingsFn({ iso: opt });
						} else {
							applySettings({ ae_enable: false, analogue_gain: parseInt(opt) / 100 }, 0);
						}
						openDropdown = null;
					}}>{opt}</button
				>
			{/each}
		{:else if openDropdown === 'aperture'}
			{#each isDSLR ? dsrlApertureOptions : apertureOptions as opt (opt)}
				<button
					class="s-routes-live-preview-camera-controls"
					class:selected={opt ===
						(isDSLR ? (cameraDslrAperture[selectedCameraIndex] ?? '5.6') : aperture)}
					onclick={() => {
						if (isDSLR) {
							cameraDslrAperture = { ...cameraDslrAperture, [selectedCameraIndex]: opt };
							applyDSLRSettingsFn({ aperture: opt });
						} else {
							onApertureChange(opt);
						}
						openDropdown = null;
					}}>{opt}</button
				>
			{/each}
		{:else if openDropdown === 'format'}
			{#each formatOptions as opt (opt)}
				<button
					class="s-routes-live-preview-camera-controls"
					class:selected={opt === (cameraDslrFormat[selectedCameraIndex] ?? 'JPEG')}
					onclick={() => {
						cameraDslrFormat = { ...cameraDslrFormat, [selectedCameraIndex]: opt };
						applyDSLRSettingsFn({ image_format: opt });
						openDropdown = null;
					}}>{opt}</button
				>
			{/each}
		{/if}
	</div>
{/if}
