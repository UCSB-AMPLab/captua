// This suite pins the addresses 0.4.x gave a volume's pages, which 0.5.0
// still accepts for one release: an old volume address is mapped to its
// /volumes/ counterpart with the rest of the path, the query string and the
// hash unchanged, and a path that only resembles one is left alone.
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';
import { newVolumeAddress } from './old-volume-addresses';

const at = (path: string) => new URL(path, 'http://captua.local');

describe('newVolumeAddress', () => {
	it('maps the volume page', () => {
		expect(newVolumeAddress(at('/dashboard/projects/2/collections/17'))).toBe(
			'/dashboard/projects/2/volumes/17'
		);
	});

	it('keeps the rest of the path of a page below the volume page', () => {
		expect(newVolumeAddress(at('/dashboard/projects/2/collections/17/records/5/'))).toBe(
			'/dashboard/projects/2/volumes/17/records/5/'
		);
	});

	it('keeps the query string and the hash', () => {
		expect(
			newVolumeAddress(at('/dashboard/projects/2/collections/17?view=grid&record=9#image-40'))
		).toBe('/dashboard/projects/2/volumes/17?view=grid&record=9#image-40');
	});

	it('keeps an encoded segment as it is', () => {
		expect(newVolumeAddress(at('/dashboard/projects/2/collections/17/a%20b'))).toBe(
			'/dashboard/projects/2/volumes/17/a%20b'
		);
	});

	it.each([
		'/dashboard/projects/2/volumes/17',
		'/dashboard/projects/2/collections',
		'/dashboard/projects/2/collections/',
		'/dashboard/projects/2/collectionsx/17',
		'/dashboard/projects/2/old-collections/17',
		'/dashboard/projects/collections/17',
		'/dashboard/collections/17',
		'/projects/2/collections/17',
		'/api/projects/2/collections/17',
		'/x/dashboard/projects/2/collections/17'
	])('leaves %s alone', (path) => {
		expect(newVolumeAddress(at(path))).toBeNull();
	});
});
