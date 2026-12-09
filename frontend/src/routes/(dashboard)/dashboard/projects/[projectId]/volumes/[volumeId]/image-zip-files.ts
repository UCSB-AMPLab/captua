// The files the volume page (+page.svelte) puts in the image ZIP it builds in
// the browser: each image's file, read with the session. A master freed from
// the card answers 410 and is thrown as FreedFromCard, with whether this unit
// can restore it; a file gone from the testing space answers 404 to the
// testing account and is thrown as FileNotFound; any other failed answer is
// thrown as an Error with its status.
//
// Version: 0.5.0

import { recordsApi, backendFetch, sessionRequestInit } from '$lib/api';
import { freedFromBody } from '$lib/image-display';

// A master freed from the card (410 from /file, NEH-248): it is in the
// offsite copy, not on the appliance, so it cannot go in the ZIP.
export class FreedFromCard extends Error {
	restorable?: boolean;
	constructor(restorable?: boolean) {
		super('freed');
		this.restorable = restorable;
	}
}
// A 404 on a file for the testing account: the volume left the testing space or was removed.
export class FileNotFound extends Error {}

// One image's file for the ZIP. A master freed from the card, a file gone
// from the testing space, and any other failed answer are thrown.
export async function imageForZip(imageId: number, inTestingSpace: () => boolean): Promise<Blob> {
	const res = await backendFetch(recordsApi.getImageFileUrl(imageId), sessionRequestInit());
	if (res.status === 410) {
		const freed = freedFromBody(410, await res.json().catch(() => null));
		if (freed) throw new FreedFromCard(freed.restorable);
	}
	if (res.status === 404 && inTestingSpace()) throw new FileNotFound();
	if (!res.ok) throw new Error(`HTTP ${res.status}`);
	return res.blob();
}
