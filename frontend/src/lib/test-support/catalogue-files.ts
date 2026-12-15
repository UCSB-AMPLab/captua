// The source text of a message catalogue, for the tests that read the
// catalogues as text: the catalogue file (es.ts or en.ts in src/lib/i18n)
// and its parts under es/ or en/. Used by tests only.
//
// Version: 0.5.0

import { readdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const I18N = fileURLToPath(new URL('../i18n/', import.meta.url));

/** Each file of the catalogue, named relative to src/lib/i18n, with its text. */
export function catalogueFiles(locale: 'es' | 'en'): { file: string; source: string }[] {
	const parts = readdirSync(I18N + locale)
		.filter((name) => name.endsWith('.ts'))
		.sort()
		.map((name) => `${locale}/${name}`);
	return [`${locale}.ts`, ...parts].map((file) => ({
		file,
		source: readFileSync(I18N + file, 'utf-8')
	}));
}
