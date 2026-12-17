// The colour card shot requests (colourCardApi, NEH-340) and the shape of a
// request for a set.
//
// Version: 0.5.0

import { get } from 'svelte/store';
import {
	type ColourCardSet,
	type ColourCardShot,
	type ColourCardState,
	shotImageUrl as colourCardShotUrl,
	readColourCardSet,
	readColourCardState
} from '../colour-card';
import { m } from '../i18n';
import {
	ApiError,
	CAMERA_REQUEST_TIMEOUT_MS,
	REQUEST_TIMEOUT_MS,
	apiRequest,
	getApiBase
} from './client';

// ---------------------------------------------------------------------------
// Colour card shots (NEH-340, app/api/colour_card.py)
// ---------------------------------------------------------------------------
// Administrator and operator. Every request that may touch a camera (the
// state read with the cameras, opening a set and skipping, which record the
// cameras' settings, and a shot) has the camera routes' time limit; the
// others the catalogue's. An answer of another shape is an error.

/** The body of POST .../sets and .../skip: the cameras that take a shot. */
export interface ColourCardSetRequest {
	capture_mode?: 'single' | 'dual';
	camera_index?: number;
}

function colourCardAnswer<T>(value: T | null): T {
	if (value === null) throw new ApiError(get(m).api_request_failed);
	return value;
}

export const colourCardApi = {
	/** Whether the volume is asked for shots now, its status and its sets; `readCameras` reads the cameras' settings. */
	async state(
		volumeId: number,
		{ readCameras }: { readCameras: boolean },
		signal?: AbortSignal
	): Promise<ColourCardState> {
		const raw = await apiRequest<unknown>(
			`/volumes/${volumeId}/colour-card${readCameras ? '?read_cameras=1' : ''}`,
			{ signal, timeoutMs: readCameras ? CAMERA_REQUEST_TIMEOUT_MS : REQUEST_TIMEOUT_MS }
		);
		return colourCardAnswer(readColourCardState(raw));
	},

	/** Open a set (the volume's open set if it has one). */
	async openSet(
		volumeId: number,
		body: ColourCardSetRequest,
		signal?: AbortSignal
	): Promise<ColourCardSet> {
		const raw = await apiRequest<unknown>(`/volumes/${volumeId}/colour-card/sets`, {
			method: 'POST',
			body: JSON.stringify(body),
			signal,
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS
		});
		return colourCardAnswer(readColourCardSet(raw));
	},

	/** Photograph the card with one camera of an open set; a second shot replaces the first. */
	async takeShot(
		volumeId: number,
		setId: number,
		cameraIndex: number,
		signal?: AbortSignal
	): Promise<ColourCardShot> {
		const raw = await apiRequest<unknown>(`/volumes/${volumeId}/colour-card/sets/${setId}/shots`, {
			method: 'POST',
			body: JSON.stringify({ camera_index: cameraIndex }),
			signal,
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS
		});
		const set = readColourCardSet({ id: setId, shots: [raw] });
		return colourCardAnswer(set?.shots[0] ?? null);
	},

	/** Mark the set taken; refused until every camera of its mode has a shot. */
	async complete(volumeId: number, setId: number, signal?: AbortSignal): Promise<ColourCardSet> {
		const raw = await apiRequest<unknown>(
			`/volumes/${volumeId}/colour-card/sets/${setId}/complete`,
			{ method: 'POST', signal }
		);
		return colourCardAnswer(readColourCardSet(raw));
	},

	/** Record a skipped request: the open set, or a new set with the cameras' current settings. */
	async skip(
		volumeId: number,
		body: ColourCardSetRequest,
		signal?: AbortSignal
	): Promise<ColourCardSet> {
		const raw = await apiRequest<unknown>(`/volumes/${volumeId}/colour-card/skip`, {
			method: 'POST',
			body: JSON.stringify(body),
			signal,
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS
		});
		return colourCardAnswer(readColourCardSet(raw));
	},

	/** Discard an open set and its shots, recording no outcome; refused for a closed set and for the volume's first set (NEH-515). */
	async discard(volumeId: number, setId: number, signal?: AbortSignal): Promise<void> {
		await apiRequest<unknown>(`/volumes/${volumeId}/colour-card/sets/${setId}/discard`, {
			method: 'POST',
			signal
		});
	},

	/** The address of a shot's image as a browser shows it (GET .../shots/{id}/preview). */
	shotImageUrl(_volumeId: number, shot: ColourCardShot): string {
		return colourCardShotUrl(getApiBase(), shot);
	}
};
