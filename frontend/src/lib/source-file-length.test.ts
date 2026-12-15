// No source file of the interface is longer than 1,000 lines. A file that
// reaches the limit is split before more is added to it: a component into
// child components and state modules, a module into modules by concern, a
// stylesheet into parts under src/styles. The limit covers every .svelte,
// .ts and .css file under src. Test files are outside it: a test file
// follows the file it covers.
//
// Version: 0.5.0

import { describe, expect, it } from 'vitest';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

const SRC = join(__dirname, '..');
const LIMIT = 1000;

function sourceFiles(dir: string): string[] {
	return readdirSync(dir).flatMap((entry) => {
		const path = join(dir, entry);
		if (statSync(path).isDirectory()) return sourceFiles(path);
		if (path.endsWith('.test.ts')) return [];
		return /\.(svelte|ts|css)$/.test(path) ? [path] : [];
	});
}

function lineCount(path: string): number {
	const text = readFileSync(path, 'utf8');
	if (text === '') return 0;
	const breaks = text.split('\n').length - 1;
	return text.endsWith('\n') ? breaks : breaks + 1;
}

describe('source file length', () => {
	it(`no source file under src is longer than ${LIMIT} lines`, () => {
		const files = sourceFiles(SRC);
		expect(files.length).toBeGreaterThan(0);
		const tooLong = files
			.map((file) => [relative(SRC, file), lineCount(file)] as const)
			.filter(([, lines]) => lines > LIMIT);
		expect(tooLong).toEqual([]);
	});
});
