// This module deals with the addresses Captua 0.4.x gave a volume's pages,
// /dashboard/projects/<project>/collections/<volume>[/…], and with the query
// parameter it gave the capture screen and the records to retake,
// ?collectionId=<volume>. A volume's pages are routed at
// /dashboard/projects/<project>/volumes/<volume>[/…], and no route matches a
// 0.4.x address. A bookmark, a link in an email or a tab opened before the
// update can still hold one; the server hook (src/hooks.server.ts) answers
// it with a redirect to the /volumes/ address that no browser keeps (307,
// Cache-Control: no-store).
//
// The redirect is made by the server only. A request for a page reaches the
// hook directly. A client-side navigation to a 0.4.x address matches no
// route, and SvelteKit then loads the address as a full page, which reaches
// the hook in turn. The browser sends the server the path and the query
// string only, and keeps the fragment it asked for across a redirect whose
// Location has none.
//
// The capture screen (/live-preview) and the records to retake
// (/dashboard/retakes) read the volume from ?volumeId=, and from
// ?collectionId= when there is no ?volumeId= (volumeIdParam).
//
// To be removed in 0.6.0.
//
// Version: 0.5.0

const VOLUME_ADDRESS_0_4 = /^\/dashboard\/projects\/([^/]+)\/collections\/([^/]+)(\/.*)?$/;

/**
 * The /volumes/ address for a 0.4.x volume address, with the rest of the
 * path, the query string and the fragment of `url`; null for any other
 * address.
 */
export function newVolumeAddress(url: URL): string | null {
	const match = VOLUME_ADDRESS_0_4.exec(url.pathname);
	if (!match) return null;
	const [, project, volume, rest = ''] = match;
	return `/dashboard/projects/${project}/volumes/${volume}${rest}${url.search}${url.hash}`;
}

/**
 * The volume named in a query string: ?volumeId=, or the 0.4.x ?collectionId=
 * when there is no ?volumeId=; null when neither is given.
 */
export function volumeIdParam(params: URLSearchParams): string | null {
	return params.get('volumeId') ?? params.get('collectionId');
}
