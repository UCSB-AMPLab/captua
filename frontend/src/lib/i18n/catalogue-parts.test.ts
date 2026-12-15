// The catalogues are assembled from parts (es/ and en/, spread in order in
// es.ts and en.ts). A key defined in two parts of a catalogue would be
// overwritten silently by the later part, so this checks that no key is in
// two parts, that each catalogue holds exactly its parts' entries, and that
// the Spanish and English parts are the same files with the same keys.
//
// Version: 0.5.0

import { describe, expect, it } from 'vitest';
import { es } from './es';
import { en } from './en';

type Part = Record<string, unknown>;

// Each part file exports one object.
const parts = (modules: Record<string, Record<string, Part>>): Map<string, Part> =>
	new Map(
		Object.entries(modules).map(([file, mod]) => {
			const objects = Object.values(mod);
			if (objects.length !== 1) throw new Error(`${file} exports ${objects.length} objects`);
			return [file.replace(/^\.\/(es|en)\//, ''), objects[0]];
		})
	);

const esParts = parts(import.meta.glob('./es/*.ts', { eager: true }));
const enParts = parts(import.meta.glob('./en/*.ts', { eager: true }));

describe('catalogue parts', () => {
	for (const [locale, catalogue, catalogueParts] of [
		['es', es, esParts],
		['en', en, enParts]
	] as const) {
		it(`no key of the ${locale} catalogue is in two parts`, () => {
			const owner = new Map<string, string>();
			const repeated: string[] = [];
			for (const [file, part] of catalogueParts) {
				for (const key of Object.keys(part)) {
					if (owner.has(key)) repeated.push(`${key}: ${owner.get(key)} and ${file}`);
					owner.set(key, file);
				}
			}
			expect(repeated).toEqual([]);
			expect([...owner.keys()].sort()).toEqual(Object.keys(catalogue).sort());
		});
	}

	it('es/ and en/ have the same parts with the same keys', () => {
		expect([...enParts.keys()].sort()).toEqual([...esParts.keys()].sort());
		for (const [file, part] of esParts) {
			expect(Object.keys(enParts.get(file)!).sort(), file).toEqual(Object.keys(part).sort());
		}
	});
});
