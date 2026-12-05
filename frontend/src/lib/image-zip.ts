// The names in the ZIP of a volume's images that the gallery builds in the
// browser: each file is its place in the ZIP (three digits from 001), the
// record's title (or registro-<id>) and the image id, with the image's format
// (or its file name's extension, or jpg) as the extension, in lower case; the
// ZIP is named after the volume (or coleccion-<id>). Characters that are not
// allowed in file names are dropped and runs of white space become one
// underscore.
//
// Version: 0.5.0

const NOT_IN_NAMES = /[/\\:*?"<>|]+/g;

function safe(text: string): string {
	return text.replace(NOT_IN_NAMES, '').replace(/\s+/g, '_');
}

/** The name of the `index`-th file (from 0) in the ZIP. */
export function zipEntryName(
	index: number,
	record: { id: number; title?: string | null },
	image: { id: number; format?: string | null; filename?: string | null }
): string {
	const ext = (image.format || image.filename?.split('.').pop() || 'jpg').toLowerCase();
	const base = safe(record.title || `registro-${record.id}`);
	const seq = String(index + 1).padStart(3, '0');
	return `${seq}_${base}_${image.id}.${ext}`;
}

/** The ZIP's own name, from the volume's. */
export function zipArchiveName(collectionName: string | null | undefined, collectionId: number) {
	const name = safe(collectionName || `coleccion-${collectionId}`) || `coleccion-${collectionId}`;
	return `${name}-imagenes.zip`;
}
