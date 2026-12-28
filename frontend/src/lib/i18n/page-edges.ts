// The edges of a photo a page reaches (NEH-520, $lib/focal-length), as the
// notice and the flag name them in a sentence: "the top edge", "the top and
// outer edges". `sides` are the two sides of a photo from one camera.
//
// Version: 0.5.2

import type { PageEdge } from '../focal-length';

const EN: Record<PageEdge, string> = {
	top: 'the top edge',
	bottom: 'the bottom edge',
	outer: 'the outer edge',
	sides: 'both side edges'
};

const ES: Record<PageEdge, string> = {
	top: 'el borde superior',
	bottom: 'el borde inferior',
	outer: 'el borde exterior',
	sides: 'los dos bordes laterales'
};

function joined(names: string[], and: string): string {
	if (names.length < 2) return names.join('');
	return `${names.slice(0, -1).join(', ')} ${and} ${names[names.length - 1]}`;
}

export function edgesInSentenceEn(edges: PageEdge[]): string {
	return joined(
		edges.map((edge) => EN[edge]),
		'and'
	);
}

export function edgesInSentenceEs(edges: PageEdge[]): string {
	return joined(
		edges.map((edge) => ES[edge]),
		'y'
	);
}
