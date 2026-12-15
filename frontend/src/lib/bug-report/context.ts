// Version: 0.3.0

import { get } from 'svelte/store';
import { env } from '$env/dynamic/public';
import { locale } from '$lib/i18n';

export interface ReportContext {
	url: string;
	route: string;
	buildSha: string;
	environment: string;
	userAgent: string;
	viewport: string;
	locale: string;
	language: string;
	timestamp: string;
}

// What the browser window says; every field empty when there is none (the server).
function windowContext() {
	if (typeof window === 'undefined') {
		return { url: '', route: '', userAgent: '', viewport: '', language: '' };
	}
	const w = window;
	return {
		url: w.location.href ?? '',
		route: w.location.pathname ?? '',
		userAgent: w.navigator.userAgent ?? '',
		viewport: `${w.innerWidth}×${w.innerHeight}`,
		language: w.navigator.language ?? ''
	};
}

/** Collects the environment context at the time of the report. */
export function captureContext(): ReportContext {
	const w = windowContext();
	return {
		url: w.url,
		route: w.route,
		buildSha: env.PUBLIC_BUILD_SHA || 'dev',
		environment: import.meta.env.MODE ?? 'unknown',
		userAgent: w.userAgent,
		viewport: w.viewport,
		locale: get(locale),
		language: w.language,
		timestamp: new Date().toISOString()
	};
}
