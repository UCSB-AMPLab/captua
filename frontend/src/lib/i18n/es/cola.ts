// Spanish message catalogue, part `cola`: the Cola screen, with the
// digitisation lists, the Fisqua queue, records waiting for a retake, openings
// never captured, the capture instruction band and the recapture turn. es.ts
// assembles the parts in order, and `en/cola.ts` is typed against this part.
//
// Version: 0.5.2

import { formatCount } from '../../format-count';
import type { PageEdge } from '../../focal-length';
import { formatDecimal } from '../../format-number';
import { edgesInSentenceEs } from '../page-edges';

// The ordinal of Cola's sections (0.3.1): 1 to 3.
const ORDINALS_ES = ['Primero', 'Segundo', 'Tercero'];
const ordinalEs = (n: number) => ORDINALS_ES[n - 1] ?? String(n);

export const cola = {
	// ── Cola: imported digitisation lists (0.2.0) ────────────────────────────
	queue_title: 'Cola de digitalización',
	queue_subtitle:
		'Los elementos de cada lista de digitalización importada, en el orden de la lista.',
	queue_import: 'Importar lista',
	queue_importing: 'Importando…',
	queue_import_file_label: 'Archivo de la lista de digitalización',
	queue_list_label: 'Lista',
	queue_list_option: (name: string, date: string) => `${name}, importada el ${date}`,
	queue_imported_at: (date: string) => `Importada el ${date}`,
	queue_empty:
		'Todavía no hay listas importadas. Importa una lista de digitalización para ver aquí sus elementos en orden.',
	queue_list_file_missing:
		'Captua no tiene una copia del archivo de esta lista, así que no puede mostrar sus elementos. Vuelve a importar el archivo para verlos.',
	queue_load_error: 'No se pudo cargar la cola.',
	queue_filter_label: 'Acción',
	queue_filter_all: 'Todas',
	queue_action_spot_recapture: 'Recaptura puntual',
	queue_action_full_rescan: 'Reescaneo completo',
	queue_action_full_digitisation: 'Digitalización completa',
	queue_action_complete: 'Completar digitalización',
	queue_next: 'Siguiente',
	queue_done: 'Terminado',
	queue_no_volume: 'Sin volumen en este equipo',
	queue_mark_done: 'Marcar como terminado',
	queue_unmark_done: 'Desmarcar',
	queue_done_by: (who: string, date: string) => `Marcado como terminado por ${who} el ${date}`,
	queue_done_by_who: (who: string) => `Marcado como terminado por ${who}`,
	queue_done_on: (date: string) => `Marcado como terminado el ${date}`,
	queue_done_marked: 'Marcado como terminado',
	queue_done_approved: 'Todos los registros están aprobados.',
	queue_mark_error: 'Captua no pudo guardar el cambio en este elemento.',
	queue_mark_error_busy: 'Captua no pudo guardar el cambio en este momento. Intenta de nuevo.',
	queue_refresh_error: 'No se pudo volver a cargar la cola: puede que lo que ves no esté al día.',
	queue_next_hidden: 'El siguiente elemento no aparece con este filtro.',
	queue_order_label: (n: number) => `Orden ${formatCount(n, 'es')}`,
	// Import report
	queue_report_title: (name: string) => `Lista importada: ${name}`,
	queue_report_created: (n: number) =>
		n === 1 ? 'Captua creó 1 volumen.' : `Captua creó ${formatCount(n, 'es')} volúmenes.`,
	queue_report_skipped: (n: number) =>
		n === 1 ? 'Captua omitió 1 elemento.' : `Captua omitió ${formatCount(n, 'es')} elementos.`,
	queue_report_project_created: (name: string) => `Captua creó el proyecto ${name}.`,
	queue_report_list_not_stored:
		'Captua importó la lista, pero no pudo guardar una copia del archivo, así que no puede mostrarla en la cola.',
	queue_report_item: (position: number, code: string | null) =>
		code
			? `Elemento ${formatCount(position, 'es')} (${code})`
			: `Elemento ${formatCount(position, 'es')}`,
	// Why an item was skipped, one per reason code in app/core/list_import.py.
	queue_reason_item_not_an_object: 'El elemento no es un objeto JSON.',
	queue_reason_missing_reference_code: 'El elemento no tiene código de referencia.',
	queue_reason_invalid_reference_code: 'El código de referencia no es texto o es demasiado largo.',
	queue_reason_reference_code_padded: 'El código de referencia empieza o termina con espacios.',
	queue_reason_reference_code_duplicated_in_list:
		'Un elemento anterior de esta lista tiene el mismo código de referencia.',
	queue_reason_missing_filename_stem: 'El elemento no tiene raíz.',
	queue_reason_filename_stem_not_a_slug:
		'La raíz solo puede tener minúsculas sin tildes ni eñe (a–z) y números, separados por guiones sencillos.',
	queue_reason_filename_stem_too_long: 'La raíz es demasiado larga.',
	queue_reason_filename_stem_differs_from_reference_code:
		'La raíz no coincide con el código de referencia.',
	queue_reason_filename_stem_duplicated_in_list:
		'Un elemento anterior de esta lista tiene la misma raíz.',
	queue_reason_missing_title: 'El elemento no tiene título.',
	queue_reason_invalid_title: 'El título no es texto o es demasiado largo.',
	queue_reason_invalid_dates: 'Las fechas no están en el formato AAAA-MM-DD.',
	queue_reason_end_date_before_start: 'La fecha de fin es anterior a la fecha de inicio.',
	queue_reason_invalid_sequence: 'El número de orden no es un entero válido.',
	queue_reason_reference_code_on_unit:
		'Ya hay un volumen con este código de referencia en este equipo.',
	queue_reason_filename_stem_on_unit: 'Ya hay un volumen con esta raíz en este equipo.',
	queue_reason_refused_by_database: 'La base de datos rechazó el volumen.',
	queue_reason_filename_stem_is_project_directory:
		'La raíz coincide con el nombre de la carpeta de un proyecto de este equipo.',
	queue_reason_filename_stem_directory_occupied:
		'En este equipo ya hay archivos en una carpeta con el nombre de esta raíz, y Captua nunca mezcla los archivos de dos volúmenes.',
	queue_reason_filename_stem_held_offsite:
		'En la copia externa ya hay imágenes con esta raíz, así que Captua no puede asignársela a un volumen nuevo.',
	queue_reason_mode_changed:
		'Alguien cambió el modo del equipo durante la importación, así que Captua no creó este volumen.',
	queue_reason_unknown: (code: string) => `Captua no creó este volumen (${code}).`,
	// Why the whole file was refused, by the response's HTTP status.
	queue_import_err_unreadable: 'Captua no pudo leer el archivo.',
	queue_import_err_needs_admin:
		'No hay un proyecto con el nombre de esta lista. Al importarla, Captua crearía uno, y solo un administrador puede hacerlo.',
	queue_import_err_list_reused:
		'Captua no importó esta lista: ya se importó otra con el mismo identificador desde un archivo distinto, o Captua no pudo comprobar la importación anterior.',
	queue_import_err_too_large: 'El archivo pesa más de 10 MB.',
	queue_import_err_refused:
		'El archivo no es una lista de digitalización que Captua pueda importar.',
	queue_import_err_busy: 'Captua no pudo importar la lista en este momento. Intenta de nuevo.',
	queue_import_err_other: 'Captua no pudo importar la lista.',
	// ── The Fisqua queue in Cola (contract 1.7) ──────────────────────────────
	queue_fisqua_name: (name: string) => `Cola de Fisqua: ${name}`,
	queue_fisqua_option: (name: string, date: string) =>
		`Cola de Fisqua: ${name}, actualizada el ${date}`,
	queue_updated_at: (date: string) => `Actualizada el ${date}`,
	queue_assignee: (who: string) => `Asignado a ${who}`,
	queue_unassigned: 'Sin asignar',
	queue_assignee_filter_label: 'Asignación',
	queue_assignee_mine: 'Míos',
	queue_assignee_everyone: 'Todos',
	queue_assignee_empty: 'Con este filtro no aparece ningún elemento de la cola.',
	queue_operator_empty: 'En la cola no hay elementos asignados a ti ni sin asignar.',
	queue_items_empty: 'En la cola no hay elementos que mostrar.',
	queue_retake_record: (id: number) => `Registro #${id}`,
	queue_mark_conflict:
		'Este elemento se modificó en la cola de Fisqua. Captua volvió a cargar la cola: revisa el elemento e intenta de nuevo.',
	q_to_retake: (n: number) =>
		n === 1 ? '1 registro por recapturar' : `${formatCount(n, 'es')} registros por recapturar`,

	// ── Por recapturar: rejected records waiting for a retake (0.2.0) ──────────
	retakes_title: 'Por recapturar',
	retakes_subtitle:
		'Los pares de páginas que hay que capturar de nuevo o por primera vez, en el orden de cada volumen.',
	retakes_empty: 'No hay registros por recapturar.',
	retakes_load_error: 'No se pudo cargar la lista de registros por recapturar.',
	retakes_retake: 'Volver a capturar',
	retakes_sequence: (n: number) => `Secuencia ${formatCount(n, 'es')}`,
	retakes_rejected_by: (who: string, date: string) => `Rechazado por ${who} el ${date}`,
	retakes_rejected_on: (date: string) => `Rechazado el ${date}`,
	retakes_no_reason: 'No quedó registrado el motivo de este rechazo.',
	// The image of a pair Fisqua rejected (contract 1.3 `side`, the image's
	// role): role `left` is the even/verso page, `right` the odd/recto page.
	// The whole pair is still retaken; this says what to fix.
	retakes_rejected_side: (side: 'left' | 'right' | 'both') =>
		side === 'both'
			? 'Páginas por corregir: las dos'
			: `Página por corregir: ${side === 'left' ? 'par/verso' : 'impar/recto'}`,
	retakes_comment_label: 'Nota',
	retakes_no_volume: 'Este registro no está en ningún volumen.',
	retakes_filter_volume_label: 'Volumen',
	retakes_filter_all_volumes: 'Todos los volúmenes',
	retakes_filter_empty: 'Este volumen no tiene registros por recapturar.',
	// ── An opening with a page never photographed (0.3.2) ───────────────────
	missing_page: 'Esta página no se capturó',
	missing_page_reason: 'Falta una página: vuelve a capturar el par completo',
	// ── Openings and pages never captured: placeholders (NEH-317) ───────────
	// No record has a folio, so no text here names one: the opening is placed
	// by the record it goes after. cap_order_note names the next capture
	// number `img` when it is given, and while the app has none (null), uses
	// the variant without it.
	pill_opening_missing: 'Par de páginas sin capturar',
	pill_page_missing: 'Página sin capturar',
	pill_closed: 'Cerrado',
	// NEH-302: the flag of a record whose capture was at a changed focal
	// length, and its title, one line per warning; cameras as in fl_*.
	pill_focal_length: 'Distancias focales distintas',
	pill_focal_pair: (leftCamera: number, rightCamera: number): string =>
		`Cámara izquierda a ${formatDecimal(leftCamera, 'es', 2)} mm, cámara derecha a ${formatDecimal(rightCamera, 'es', 2)} mm.`,
	pill_focal_volume: (camera: 'left' | 'right' | 'single', start: number, now: number): string =>
		`${camera === 'left' ? 'Cámara izquierda' : camera === 'right' ? 'Cámara derecha' : 'Cámara'} a ${formatDecimal(now, 'es', 2)} mm; ${formatDecimal(start, 'es', 2)} mm al comienzo del volumen.`,
	// NEH-302: the flag of a record whose picture is markedly less sharp than
	// the earlier pictures of its camera in the volume; cameras as in fl_*.
	pill_sharpness: 'Foto menos nítida',
	pill_sharpness_tip: (camera: 'left' | 'right' | 'single'): string =>
		`La foto de ${camera === 'left' ? 'la cámara izquierda' : camera === 'right' ? 'la cámara derecha' : 'la cámara'} está menos nítida que las fotos anteriores de esa cámara en este volumen.`,
	// NEH-520: the flag of a record whose page reaches the edge of its photo.
	pill_edge: 'Encuadre por revisar',
	pill_edge_tip: (camera: 'left' | 'right' | 'single', edges: PageEdge[]): string =>
		`La página llega hasta ${edgesInSentenceEs(edges)} de la foto de ${camera === 'left' ? 'la cámara izquierda' : camera === 'right' ? 'la cámara derecha' : 'la cámara'}.`,
	// The legend under the grid.
	legend_title: 'Leyenda',
	legend_rejected: 'Rechazado en la revisión: tiene imágenes y hay que capturarlo de nuevo',
	legend_never: 'Sin capturar: nunca se capturó una página o el par de páginas completo',
	legend_closed: 'Cerrado: tiene un motivo anotado y ya no hay que recapturarlo',
	toolbar_mark_missing: 'Marcar un par de páginas que falta',
	hover_missing_here: 'Aquí falta un par de páginas',
	mark_pick_hint: 'Elige el registro que va justo antes del par de páginas que falta.',
	mark_title: 'Marcar un par de páginas que falta',
	mark_body: (n: number) =>
		`El par que falta va después del registro ${formatCount(n, 'es')}. Captua pone ahí un par de páginas vacío y lo agrega a la lista Por recapturar.`,
	mark_count_legend: '¿Cuántos pares de páginas faltan?',
	mark_count_unknown: 'No se sabe: quien capture lo verá con el volumen abierto',
	mark_count_one: 'Uno',
	mark_count_more: 'Más de uno',
	mark_count_number_aria: 'Número de pares de páginas',
	mark_expected: 'Qué debería haber (opcional)',
	mark_note: 'Nota para quien captura',
	mark_cancel: 'Cancelar',
	mark_submit: 'Marcar como faltante',
	mark_error: 'No se pudo marcar el par de páginas que falta. Intenta de nuevo.',
	cap_title: (n: number) => `Falta un par de páginas después del registro ${formatCount(n, 'es')}`,
	cap_where: 'Dónde va',
	cap_from_review: 'Marcado en la revisión de Fisqua',
	cap_after: 'Después de capturar',
	cap_another_q: 'Quedó capturado. ¿Falta otro par de páginas aquí?',
	cap_another: 'Capturar otro aquí',
	cap_last: 'Ese era el último',
	cap_order_note: (n: number, img: string | null) =>
		img
			? `El orden y los nombres de archivo son independientes. Este par va después del registro ${formatCount(n, 'es')}; sus archivos llevan el siguiente número de captura del volumen, ${img}.`
			: `El orden y los nombres de archivo son independientes. Este par va después del registro ${formatCount(n, 'es')}; sus archivos llevan el siguiente número de captura del volumen.`,
	// The records could not be read again after a capture into a placeholder.
	cap_refresh_error:
		'El par de páginas quedó capturado, pero no se pudo actualizar la lista de registros del volumen. Intenta de nuevo para ver dónde va el siguiente.',
	cap_nothing_link: 'Aquí no hay ningún par de páginas que capturar',
	close_title: 'Aquí no hay nada que capturar',
	close_body:
		'El par de páginas vacío queda cerrado en el volumen, con el motivo que indiques, para que quienes revisan sepan qué comprobaste.',
	close_legend: '¿Qué encontraste?',
	close_reason_skip: 'La foliación salta un número; no falta ninguna hoja',
	close_reason_leaf_missing: 'Al volumen le falta esa hoja',
	close_reason_elsewhere: 'Estas páginas ya están capturadas en otra parte del volumen',
	close_reason_other: 'Otra cosa',
	close_details: 'Detalles',
	close_back: 'Volver a la captura',
	close_submit: 'Cerrar el par de páginas',
	close_after_note:
		'Un par de páginas cerrado ya no cuenta como recaptura, así que no impide enviar el volumen a revisión. Cuando envíes el volumen, ese par va con él a Fisqua, junto con el motivo.',
	// The note "other" needs, and the refusals of POST /records/{id}/close-missing.
	close_note_required: 'Si eliges "Otra cosa", escribe los detalles.',
	close_err_not_missing: 'A este registro no le falta nada, así que no hay nada que cerrar.',
	close_err_already_closed: 'Este par de páginas ya estaba cerrado.',
	close_err_failed: 'No se pudo cerrar el par de páginas. Intenta de nuevo.',
	// The close dialog for a record missing one page.
	close_page_title: 'Aquí no hay ninguna página que capturar',
	close_page_body:
		'Al cerrarla, la página que falta queda registrada en el volumen con tu motivo, para que quienes revisan sepan qué comprobaste.',
	close_page_reason_elsewhere: 'Esta página ya está capturada en otra parte del volumen',
	close_page_submit: 'Cerrar la página',
	close_page_after_note:
		'Una página cerrada ya no cuenta como recaptura, así que no impide enviar el volumen a revisión. Cuando envíes el volumen, esa página va con él a Fisqua, junto con el motivo.',
	close_page_err_already_closed: 'Esta página ya estaba cerrada.',
	close_page_err_failed: 'No se pudo cerrar la página. Intenta de nuevo.',
	retakes_no_opening: 'Aquí no hay ningún par de páginas',
	retakes_no_page: 'Aquí no hay ninguna página',
	retakes_capture: 'Capturar',
	retakes_page_missing_row: (side: 'left' | 'right') =>
		`Nunca se fotografió la página ${side === 'left' ? 'par/verso' : 'impar/recto'}. Vuelve a capturar el par de páginas completo con las dos cámaras: Captua reemplaza la captura anterior por la nueva.`,
	// A volume's count under its heading in Por recapturar.
	retakes_volume_pending: (n: number) =>
		n === 1 ? '1 pendiente' : `${formatCount(n, 'es')} pendientes`,
	// ── Capture instruction band on the capture screen (0.2.0) ──────────────
	lv_instruction_label: 'Instrucción de la lista',
	lv_instruction_show_all: 'Mostrar todo',
	lv_instruction_show_less: 'Mostrar menos',

	// ── The recapture turn (0.2.0) ──────────────────────────────────────────
	// A singular count is written as a word (un, una); plurals keep the figure.
	// Resumen band and "Volúmenes con recapturas".
	retake_band_title: (n: number, v: number) =>
		`${n === 1 ? 'Un par de páginas' : `${formatCount(n, 'es')} pares de páginas`} por recapturar en ${v === 1 ? 'un volumen' : `${formatCount(v, 'es')} volúmenes`}`,
	retake_band_body:
		'Se rechazaron en la revisión o no se capturaron completos. Termina las recapturas de un volumen antes de empezar uno nuevo.',
	retake_band_most: (name: string, n: number) =>
		`Con más pendientes: ${name} (${formatCount(n, 'es')}).`,
	retake_band_cta: 'Empezar recapturas',
	retake_vols_title: 'Volúmenes con recapturas',
	retake_pending_of: (p: number, t: number) =>
		`${formatCount(p, 'es')} de ${formatCount(t, 'es')} pendientes`,
	retake_cta: 'Recapturar',
	// Cola.
	// Cola's sections (0.3.1), numbered by the sections shown.
	section_progress_title: (n: number) => `${ordinalEs(n)}: termina lo que está en curso`,
	section_progress_sub: 'Volúmenes que ya se empezaron a capturar en este equipo.',
	section_rework_title: (n: number) => `${ordinalEs(n)}: recapturas y reescaneos`,
	section_rework_sub:
		'Volúmenes con pares de páginas por recapturar y, después, los que hay que volver a digitalizar completos.',
	section_new_title: (n: number) => `${ordinalEs(n)}: nuevos materiales`,
	section_new_sub: 'Volúmenes que nunca se han digitalizado.',
	q_new_locked:
		'Para empezar un volumen nuevo, primero hay que terminar las recapturas de un volumen.',
	turn_recap_title: 'Turno de recapturas',
	turn_recap_body: 'Termina las recapturas de un volumen y podrás empezar uno nuevo.',
	turn_new_title: 'Turno de volumen nuevo',
	turn_new_body: (name: string) =>
		`Ya se terminaron las recapturas del volumen ${name}. Puedes empezar un volumen nuevo.`,
	// The volume page.
	vol_band_title: (n: number) =>
		n === 1
			? 'Un par de páginas por recapturar'
			: `${formatCount(n, 'es')} pares de páginas por recapturar`,
	vol_band_cta: 'Recapturar ahora',
	vol_handover_disabled: (n: number) =>
		n === 1 ? 'Falta una recaptura' : `Faltan ${formatCount(n, 'es')} recapturas`,
	vol_handover_hint: 'Podrás enviar el volumen a revisión cuando termines las recapturas.',
	// The capture screen: the block, the unlock band and the guided retake.
	block_title: 'Primero, termina las recapturas de un volumen',
	block_body:
		'Mientras en este equipo haya recapturas pendientes, para empezar un volumen nuevo hay que terminar antes las recapturas de un volumen. Ahora toca recapturar.',
	block_next: (name: string, n: number) =>
		`Siguiente en la cola: ${name}, con ${n === 1 ? 'un par de páginas' : `${formatCount(n, 'es')} pares de páginas`} por recapturar.`,
	block_cta: (name: string) => `Recapturar ${name}`,
	block_back: 'Volver a la cola',
	block_admin: 'Capturar de todos modos (administrador)',
	unlock_title: 'Puedes empezar este volumen',
	unlock_body: (name: string) =>
		`Ya se terminaron las recapturas del volumen ${name}. Una vez empieces este volumen, puedes capturarlo sin límite; el siguiente turno será de recapturas.`,
	unlock_cta: 'Empezar a capturar',
	guide_header: (k: number, n: number, name: string) =>
		`Recaptura ${formatCount(k, 'es')} de ${formatCount(n, 'es')} · ${name}`,
	guide_skip: 'Saltar por ahora',
	guide_next: (f: string) => `Siguiente: folios ${f}`,
	// `turnNew`: the turn is now `new`.
	guide_done: (turnNew: boolean): string =>
		turnNew
			? 'Terminaste las recapturas de este volumen. Ya puedes empezar un volumen nuevo.'
			: 'Terminaste las recapturas de este volumen.',
	guide_done_queue: 'Ir a la cola',
	guide_done_more: 'Recapturar otro volumen',
	err_recapture_turn:
		'No se pudo empezar el volumen: es turno de recapturas. Termina las recapturas de un volumen e intenta de nuevo.',
	err_recaptures_pending: (n: number) =>
		`No se pudo enviar el volumen a revisión: ${n === 1 ? 'falta una recaptura' : `faltan ${formatCount(n, 'es')} recapturas`}.`,
	vol_excluded_count: (n: number) => (n === 1 ? '1 excluido' : `${formatCount(n, 'es')} excluidos`),
	err_upload_excluded: 'Fisqua excluyó este registro, así que no se le pueden agregar imágenes.',
	err_delete_excluded:
		'Fisqua excluyó este registro, así que solo un administrador puede eliminarlo.'
};
