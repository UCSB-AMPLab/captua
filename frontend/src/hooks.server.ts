// This module deals with every request the SvelteKit server answers. A
// request for an address Captua 0.4.x gave a volume's pages is redirected to
// the /volumes/ address (src/lib/old-volume-addresses.ts) before anything
// else is done; every other request has its locale picked and is resolved.
//
// Version: 0.5.0

import type { Handle } from '@sveltejs/kit';
import { env } from '$env/dynamic/public';
import { cookieLocale } from '$lib/i18n';
import { resolveApiBase } from '$lib/api-base';
import { newVolumeAddress } from '$lib/old-volume-addresses';
import { createUnitLanguage, pickLocale } from '$lib/server/unit-language';

// The unit's language, kept for a short time (src/lib/server/unit-language.ts).
const unitLanguage = createUnitLanguage({
	url: () => `${resolveApiBase(false, env)}/auth/setup/status`
});

// Picks the locale on every request so that SSR renders the page in the
// right language from the first paint, with no flash of the other language:
// the cookie's, or the unit's when there is no cookie and on the login page,
// which is shown in the unit's language whoever signed in last. The value
// reaches the components through locals → +layout.server.ts → store.
export const handle: Handle = async ({ event, resolve }) => {
	// A 0.4.x volume address: 307 to its /volumes/ address. To be removed in
	// 0.6.0. A browser may keep a 308 and follow it without asking again,
	// also after the unit is rolled back to 0.4.x, which serves no /volumes/
	// page; a 307 with no-store is asked for every time. These are GET
	// navigations, so the method a 308 would keep is the same either way.
	const volumeAddress = newVolumeAddress(event.url);
	if (volumeAddress !== null) {
		return new Response(null, {
			status: 307,
			headers: { location: volumeAddress, 'cache-control': 'no-store' }
		});
	}
	event.locals.locale = await pickLocale(
		event.url.pathname,
		cookieLocale((name) => event.cookies.get(name)),
		unitLanguage
	);
	return resolve(event, {
		transformPageChunk: ({ html }) => html.replace('%lang%', event.locals.locale)
	});
};
