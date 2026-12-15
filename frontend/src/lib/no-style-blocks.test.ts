// Every style of the interface lives under src/styles, loaded through
// src/app.css: no component carries a <style> block. A component's own rules
// are a section of the part for its area, scoped by the component's class
// (s-<name>), which every element of its template carries.
//
// Version: 0.5.0

import { describe, expect, it } from 'vitest';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { parse } from 'svelte/compiler';

const SRC = join(__dirname, '..');

function svelteFiles(dir: string): string[] {
	return readdirSync(dir).flatMap((entry) => {
		const path = join(dir, entry);
		if (statSync(path).isDirectory()) return svelteFiles(path);
		return path.endsWith('.svelte') ? [path] : [];
	});
}

describe('component styles', () => {
	it('no .svelte file under src has a <style> block', () => {
		const files = svelteFiles(SRC);
		expect(files.length).toBeGreaterThan(0);
		const withStyle = files
			.filter((file) => parse(readFileSync(file, 'utf8'), { modern: true }).css !== null)
			.map((file) => relative(SRC, file));
		expect(withStyle).toEqual([]);
	});
});
