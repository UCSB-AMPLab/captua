// The file names in the gallery's ZIP of a volume's images, and the ZIP's own
// name: the place, the record and the image id; the extension; the characters
// dropped and the white space joined.
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';
import { zipArchiveName, zipEntryName } from './image-zip';

describe('zipEntryName', () => {
	it('numbers from 001, with the title, the image id and the format in lower case', () => {
		expect(zipEntryName(0, { id: 4, title: 'Folio 1r' }, { id: 77, format: 'JPEG' })).toBe(
			'001_Folio_1r_77.jpeg'
		);
		expect(zipEntryName(999, { id: 4, title: 'x' }, { id: 1, format: 'tif' })).toBe('1000_x_1.tif');
	});

	it('without a format, the file name extension; without either, jpg', () => {
		expect(zipEntryName(1, { id: 4, title: 'A' }, { id: 2, filename: 'IMG_0001.CR2' })).toBe(
			'002_A_2.cr2'
		);
		expect(zipEntryName(1, { id: 4, title: 'A' }, { id: 2, format: '', filename: null })).toBe(
			'002_A_2.jpg'
		);
	});

	it('a record without a title is registro-<id>; forbidden characters go, spaces join', () => {
		expect(zipEntryName(2, { id: 9, title: '' }, { id: 3, format: 'jpg' })).toBe(
			'003_registro-9_3.jpg'
		);
		expect(
			zipEntryName(2, { id: 9, title: 'Carta  a/b: "c"?\t<d>|e*' }, { id: 3, format: 'jpg' })
		).toBe('003_Carta_ab_c_de_3.jpg');
	});
});

describe('zipArchiveName', () => {
	it('the volume name made safe, or coleccion-<id>', () => {
		expect(zipArchiveName('Tomo 55 / AHR', 12)).toBe('Tomo_55_AHR-imagenes.zip');
		expect(zipArchiveName('', 12)).toBe('coleccion-12-imagenes.zip');
		expect(zipArchiveName(null, 12)).toBe('coleccion-12-imagenes.zip');
		// A name of forbidden characters only becomes empty: coleccion-<id>.
		expect(zipArchiveName('/:*?', 12)).toBe('coleccion-12-imagenes.zip');
	});
});
