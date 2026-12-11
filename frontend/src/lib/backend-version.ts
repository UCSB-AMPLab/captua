// The check of which release answered. A page of this build left open while
// the unit is rolled back, or updated, gets its answers from a backend of
// another release, which reads the page's requests in its own terms: after
// a rollback to 0.4.0 the backend ignores volume_id and answers every record
// of the space, and its retakes list names no volume, so the page would show
// another volume's records as this volume's and could delete one. The
// backend states its release on every answer in BACKEND_VERSION_HEADER
// (backend/app/core/interface_version.py); 0.4.0 states none.
//
// Every request the interface sends to the backend goes through
// fetchFromBackend: apiRequest() and apiRequestBlob() in api.ts, the
// requests api.ts sends with fetch itself (health, sign-out, power), the
// camera preview and thumbnail fetches of the capture screen, the image
// probes, the gallery's ZIP files, and the first-run page's two direct
// requests (first-run.ts). The server's read of the unit's language
// (server/unit-language.ts) calls checkBackendAnswer.
//
// - A successful answer (2xx) is handed on only when its header equals
//   INTERFACE_VERSION exactly. Absent or different, it is not handed on:
//   BackendChangedError is thrown instead, so the caller has nothing of it.
// - In the browser that answer also raises `backendChanged`, a latch held in
//   this module: from then on fetchFromBackend sends nothing and throws, and
//   an answer that arrives later is not handed on either, until the page is
//   reloaded. BackendChangedNotice, in the root layout, covers the page and
//   offers the reload.
// - An answer that is not successful is handed on unjudged: during an update
//   nginx answers 503 for the API without the header (unit-watch.ts reads
//   that answer), a 502 or 504 comes from nginx, and an error answer carries
//   nothing a caller acts on as data. fetch follows redirects, so a 3xx is
//   judged by the answer at the end of it. A request that gets no answer
//   (a network failure, a time limit) rejects as before.
// - On the frontend's own server (SvelteKit's server-side rendering) the
//   answer is refused the same way but nothing is latched: the latch would
//   be shared by every request the server renders, and one answer of another
//   release would stop the whole site until the frontend restarted.
//
// Answers the browser reads by itself are not checked: an <img src> or a
// download link the page hands to it. Those are reads.
//
// No Svelte or SvelteKit imports, so the module runs in the Node test project.
//
// Version: 0.5.0

import { BACKEND_VERSION_HEADER, INTERFACE_VERSION } from './interface-version';

/** Thrown in place of an answer of another release, and for every request once one was refused. */
export class BackendChangedError extends Error {
	constructor(message = 'The unit runs another version of Captua: reload the page.') {
		super(message);
		this.name = 'BackendChangedError';
	}
}

type Listener = (changed: boolean) => void;

let changed = false;
const listeners = new Set<Listener>();

/** Raised once an answer of another release has been refused in this page; a store. */
export const backendChanged = {
	subscribe(listener: Listener): () => void {
		listeners.add(listener);
		listener(changed);
		return () => {
			listeners.delete(listener);
		};
	}
};

export function hasBackendChanged(): boolean {
	return changed;
}

function raise(): void {
	if (changed) return;
	changed = true;
	for (const listener of [...listeners]) listener(true);
}

/** Lowers the latch. For tests: in a page only a reload lowers it. */
export function resetBackendChanged(): void {
	if (!changed) return;
	changed = false;
	for (const listener of [...listeners]) listener(false);
}

export interface CheckOptions {
	/** True in the browser: a refused answer raises the latch. False on the server. */
	latch: boolean;
	/** The message of the error thrown, in the interface's language. */
	message?: string;
}

/** Throws unless `response` failed or states this build's own version. */
export function checkBackendAnswer(response: Response, options: CheckOptions): void {
	if (!response.ok) return;
	if (response.headers?.get(BACKEND_VERSION_HEADER) === INTERFACE_VERSION) return;
	if (options.latch) raise();
	throw new BackendChangedError(options.message);
}

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

/** Sends a request unless the latch is raised, and checks its answer. */
export async function fetchFromBackend(
	fetchImpl: FetchLike,
	input: string,
	init: RequestInit,
	options: CheckOptions
): Promise<Response> {
	if (options.latch && changed) throw new BackendChangedError(options.message);
	const response = await fetchImpl(input, init);
	if (options.latch && changed) throw new BackendChangedError(options.message);
	checkBackendAnswer(response, options);
	return response;
}
