// The choices the camera panel (CameraControls) offers in its Basic
// dropdowns, for a picamera2 camera and for a DSLR, and the conversions
// between the panel's names and what a camera or the backend reports.
//
// Version: 0.5.0

// Shutter speed options useful for scanning (fixed lighting, no motion)
export const shutterOptions = [
	'1/1000s',
	'1/500s',
	'1/250s',
	'1/125s',
	'1/60s',
	'1/30s',
	'1/15s',
	'1/8s',
	'1/4s',
	'1/2s',
	'1s',
	'1.6s',
	'2s',
	'3.2s',
	'4s'
];
// ISO options: keep low for archival quality (IMX519 analogue gain max ≈ 16× = ISO 1600)
export const isoOptions = ['100', '200', '400', '800', '1600'];
export const apertureOptions = [
	'1.4',
	'2.0',
	'2.8',
	'4.0',
	'5.6',
	'8.0',
	'11.0',
	'13.0',
	'16.0',
	'22.0'
];

// DSLR shutter options — PTP format (no 's' suffix, Canon EOS 1500D range)
export const dsrlShutterOptions = [
	'1/2000',
	'1/1000',
	'1/500',
	'1/250',
	'1/125',
	'1/60',
	'1/30',
	'1/15',
	'1/8',
	'1/4',
	'1/2',
	'1',
	'2',
	'4'
];
// DSLR ISO options (Canon EOS 1500D)
export const dsrlIsoOptions = ['100', '200', '400', '800', '1600', '3200', '6400', '12800'];
// DSLR aperture options (common values — camera will reject unsupported ones)
export const dsrlApertureOptions = [
	'3.5',
	'4.0',
	'4.5',
	'5.0',
	'5.6',
	'6.3',
	'7.1',
	'8',
	'9',
	'10',
	'11',
	'13',
	'16',
	'18',
	'20',
	'22'
];
// The selector's name for a format as a camera or backend reports it. A
// gphoto2 body reports its PTP widget value ("L", "RAW + L", "RAW"); a T7
// in RAW writes one CR2 holding the JPEG, which is RAW+JPEG here. "RAW" is
// also the backend's old name for RAW+JPEG.
export function formatName(value: string): string {
	if (value === 'L') return 'JPEG';
	if (value === 'RAW' || value === 'RAW + L') return 'RAW+JPEG';
	return value;
}

/** Parse shutter-speed string "1/8000s" or "1.6s" → microseconds integer */
export function parseShutterUs(s: string): number {
	const frac = s.match(/^([\d.]+)\/([\d.]+)s$/);
	if (frac) return Math.round((parseFloat(frac[1]) / parseFloat(frac[2])) * 1_000_000);
	return Math.round(parseFloat(s) * 1_000_000);
}
