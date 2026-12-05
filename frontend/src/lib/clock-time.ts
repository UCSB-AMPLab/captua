// A time of day in catalogue messages: 24-hour, hours and minutes, in the
// browser's time zone ("14:05"), as the system logs show times. Used where a
// message names a time a few minutes ahead, such as the end of the cameras'
// hold by a quick scan (qs_err_holds_cameras). No import of the catalogue
// index, which imports the catalogues.
//
// Version: 0.5.0

type ClockLocale = 'es' | 'en';

const formatters: Record<ClockLocale, Intl.DateTimeFormat> = {
	es: new Intl.DateTimeFormat('es-CO', { hour: '2-digit', minute: '2-digit', hour12: false }),
	en: new Intl.DateTimeFormat('en-US', { hour: '2-digit', minute: '2-digit', hour12: false })
};

/** `when` as "14:05" in the browser's time zone. */
export function clockTime(when: Date, locale: ClockLocale): string {
	return formatters[locale].format(when);
}
