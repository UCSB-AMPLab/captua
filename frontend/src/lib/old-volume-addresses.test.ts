// This suite pins the addresses 0.4.x gave a volume's pages and the query
// parameter it gave the capture screen and the records to retake, which
// 0.5.0 still accepts for one release: an old volume address is mapped to
// its /volumes/ counterpart with the rest of the path, the query string and
// the hash unchanged, a path that only resembles one is left alone, and
// ?collectionId= is read when there is no ?volumeId=.
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';
import { newVolumeAddress, volumeIdParam } from './old-volume-addresses';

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

describe('volumeIdParam', () => {
	const params = (q: string) => new URLSearchParams(q);

	it('reads ?volumeId=', () => {
		expect(volumeIdParam(params('projectId=2&volumeId=17'))).toBe('17');
	});

	it('reads ?collectionId= when there is no ?volumeId=', () => {
		expect(volumeIdParam(params('projectId=2&collectionId=17'))).toBe('17');
	});

	it('takes ?volumeId= when both are given', () => {
		expect(volumeIdParam(params('collectionId=3&volumeId=17'))).toBe('17');
		expect(volumeIdParam(params('volumeId=17&collectionId=3'))).toBe('17');
	});

	it('is null when neither is given', () => {
		expect(volumeIdParam(params('projectId=2'))).toBeNull();
	});
});
