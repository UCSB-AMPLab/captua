// Spanish message catalogue, part `offsiteDelivery`: the offsite copies of the
// catalogue and the images, exchanging odd and even pages, delivery to Fisqua,
// and freeing space on the card. es.ts assembles the parts in order, and
// `en/offsite-delivery.ts` is typed against this part.
//
// Version: 0.5.0

import { formatCount } from '../../format-count';
import { formatBytes } from '../../format-bytes';

export const offsiteDelivery = {
	// ── Offsite catalogue copy (NEH-266) ─────────────────────────────────────
	// `day` says whether the copy is from today, yesterday or earlier, in local
	// time; `date` is the formatted date and is used only in the last case.
	backup_ind_current: (day: 'today' | 'yesterday' | 'earlier', date: string) =>
		day === 'today'
			? 'Catálogo copiado hoy'
			: day === 'yesterday'
				? 'Catálogo copiado ayer'
				: `Catálogo copiado el ${date}`,
	// A copy more than 36 hours old is never from today.
	backup_ind_stale: (day: 'today' | 'yesterday' | 'earlier', date: string) =>
		day === 'yesterday' ? 'Catálogo sin copia desde ayer' : `Catálogo sin copia desde el ${date}`,
	backup_ind_never: 'Catálogo sin copia verificada',
	backup_ind_off: 'Copia externa sin configurar',
	backup_ind_local: 'Catálogo solo en el escáner',
	backup_ind_unknown: 'No se pudo consultar el estado de la copia externa',
	backup_section_title: 'Copia externa',
	backup_section_desc:
		'Una vez al día, Captua copia el catálogo al destino que se configuró al instalar el equipo y verifica que la copia está completa.',
	backup_section_catalogue:
		'El catálogo es la base de datos que relaciona cada imagen con su proyecto, su volumen y el lugar que ocupa en él.',
	backup_section_scope: 'Esta copia no incluye los archivos de imagen.',
	backup_cfg_current: (day: 'today' | 'yesterday' | 'earlier', date: string, time: string) => {
		const at = `${time.startsWith('01:') ? 'a la' : 'a las'} ${time}`;
		if (day === 'today') return `Copia verificada hoy ${at}.`;
		if (day === 'yesterday') return `Copia verificada ayer ${at}.`;
		return `Copia verificada el ${date} ${at}.`;
	},
	backup_cfg_stale: (day: 'today' | 'yesterday' | 'earlier', date: string) =>
		day === 'yesterday'
			? 'La última copia verificada es de ayer.'
			: `La última copia verificada es del ${date}.`,
	backup_cfg_never: 'Todavía no se ha verificado ninguna copia.',
	backup_cfg_retry:
		'Mientras el equipo está encendido, Captua vuelve a intentar la copia cada cierto tiempo.',
	backup_cfg_off: 'La copia externa no está configurada en este equipo.',
	backup_cfg_local: 'En el modo actual, Captua guarda el catálogo solo en este equipo.',
	backup_cfg_unknown: 'No se pudo consultar el estado de la copia externa.',
	backup_cfg_last_file: 'Archivo de la última copia',
	backup_cfg_locked:
		'Esta configuración se define al instalar el equipo y no se puede cambiar desde aquí.',

	// ── Offsite copy of the images (NEH-248, offsite-state.ts) ─────────────
	offsite_vol_label: 'Copia externa de este volumen',
	offsite_vol_received: (verified: number, total: number) =>
		`Copia externa completa: ${formatCount(verified, 'es')} de ${formatCount(total, 'es')} archivos verificados`,
	offsite_vol_uploading: (verified: number, total: number, pending: number) =>
		`Copia externa en curso: ${formatCount(verified, 'es')} de ${formatCount(total, 'es')} archivos verificados, ${formatCount(pending, 'es')} ${pending === 1 ? 'pendiente' : 'pendientes'}`,
	offsite_vol_attention: (refused: number, verified: number, total: number, pending: number) =>
		`${refused === 1 ? '1 archivo requiere' : `${formatCount(refused, 'es')} archivos requieren`} atención · ${formatCount(verified, 'es')} de ${formatCount(total, 'es')} verificados, ${formatCount(pending, 'es')} ${pending === 1 ? 'pendiente' : 'pendientes'}`,
	offsite_attention_help:
		'En la copia externa ya hay un archivo distinto con el mismo nombre. Un administrador tiene que resolver ese conflicto.',
	offsite_vol_empty: 'Copia externa: todavía no hay archivos para copiar',
	offsite_vol_no_stem: 'Sin copia externa: este volumen no tiene raíz',
	offsite_vol_off: 'Copia externa de imágenes sin configurar',
	offsite_vol_misconfigured: 'Copia externa de imágenes mal configurada',
	offsite_vol_mode_off:
		'Solo en el escáner: Captua guarda las imágenes de este volumen en el equipo',
	// A volume Captua keeps on the unit (NEH-320).
	offsite_vol_kept: 'Captua guarda las imágenes de este volumen solo en el equipo',
	kept_release_action: 'Incluir en el modo actual',
	kept_release_title: '¿Incluir este volumen en el modo actual?',
	kept_release_body:
		'Captua copiará las imágenes de este volumen fuera del equipo, como las de cualquier otro volumen. En el modo Fisqua, además, comprobará con Fisqua el código de referencia del volumen y después lo enviará a Fisqua.',
	kept_release_inside:
		'Si este volumen contiene otros volúmenes que Captua guarda solo en este equipo, Captua también los incluirá en el modo actual.',
	kept_keep_action: 'Guardar solo en este equipo',
	kept_keep_title: '¿Guardar este volumen solo en este equipo?',
	kept_keep_body:
		'Captua guarda las imágenes de este volumen solo en este equipo y lo envía a Fisqua solo cuando un administrador lo incluya.',
	kept_keep_inside:
		'Si este volumen contiene otros volúmenes, Captua también los guarda solo en este equipo.',
	kept_err_already_left:
		'Captua ya copió fuera del equipo archivos de este volumen o de algún volumen que está dentro de él, o envió alguno de estos volúmenes a Fisqua. Por eso ya no puede guardar este volumen solo en este equipo.',
	kept_err_already_kept: 'Captua ya guarda este volumen solo en este equipo.',
	kept_err_not_kept: 'Captua ya incluye este volumen en el modo actual.',
	kept_err_kept_parent:
		'Este volumen está dentro de otro que Captua guarda solo en este equipo. Incluye primero ese otro volumen en el modo actual y Captua incluirá este con él.',
	kept_err_other: 'Captua no pudo hacer el cambio. Intenta de nuevo.',
	// ── Intercambiar las páginas pares e impares de un volumen (NEH-408) ─────
	pgx_action: 'Intercambiar páginas pares e impares',
	pgx_title: 'Intercambiar las páginas pares e impares de este volumen',
	pgx_when:
		'Usa esta opción si el volumen se capturó con las cámaras asignadas a las páginas equivocadas, de modo que en cada par de páginas la impar y la par están intercambiadas.',
	pgx_what:
		'Captua intercambia las páginas impar/recto y par/verso de todos los registros del volumen: las dos páginas de cada par, los pares con una sola página, las versiones anteriores que se conservan después de una recaptura, las páginas faltantes y las fotos de la tarjeta de color. No se cambia el nombre de ningún archivo.',
	pgx_continue: 'Continuar',
	pgx_reading: 'Captua está contando las páginas del volumen…',
	pgx_question: '¿Intercambiar las páginas de este volumen?',
	pgx_records: (n: number): string =>
		n === 1 ? 'un registro' : `${formatCount(n, 'es')} registros`,
	pgx_images: (n: number): string => (n === 1 ? 'una imagen' : `${formatCount(n, 'es')} imágenes`),
	pgx_shots: (n: number): string =>
		n === 1
			? 'una foto de la tarjeta de color'
			: `${formatCount(n, 'es')} fotos de la tarjeta de color`,
	pgx_confirm_body: (records: string, images: string, shots: string | null): string =>
		`Captua va a intercambiar las páginas de ${records}: ${images}${shots ? ` y ${shots}` : ''}.`,
	pgx_nothing: 'Este volumen no tiene páginas para intercambiar.',
	pgx_confirm: 'Intercambiar las páginas',
	pgx_working: 'Captua está intercambiando las páginas…',
	pgx_done_title: 'Páginas intercambiadas',
	pgx_done_body: (records: string, images: string, shots: string | null): string =>
		`Captua intercambió las páginas de ${records}: ${images}${shots ? ` y ${shots}` : ''}.`,
	pgx_cameras_note:
		'Es posible que las cámaras sigan asignadas a las páginas equivocadas. Antes de la próxima captura, revisa qué página fotografía cada cámara.',
	pgx_manifest_failed: (reason: string): string =>
		`Captua no pudo agregar una nota del intercambio al manifiesto de captura del volumen (${reason}). Las páginas sí se intercambiaron, y el problema se registró en Actividad del sistema.`,
	pgx_manifest_none:
		'Este volumen no tiene su propio manifiesto de captura, así que Captua no le agregó una nota del intercambio.',
	pgx_err_title: 'Captua no puede intercambiar las páginas',
	pgx_err_published:
		'Fisqua ya publicó este volumen, así que Captua no puede intercambiar las páginas del volumen. Para cambiar las páginas de un registro, vuelve a capturar ese registro.',
	pgx_err_in_review:
		'Este volumen está en revisión. Primero retíralo con "Retirar de revisión"; luego intercambia sus páginas y vuelve a enviarlo a revisión.',
	pgx_err_capture_running: 'Las cámaras están en uso. Vuelve a intentarlo después de la captura.',
	pgx_err_offsite:
		'Captua está liberando espacio de este volumen o restaurando sus archivos. Vuelve a intentarlo cuando termine.',
	pgx_err_adoption:
		'Captua está moviendo capturas entre volúmenes o no terminó un movimiento anterior. Vuelve a intentarlo cuando el movimiento esté terminado.',
	pgx_err_held:
		'Captua está exportando este volumen, copiándolo o copiando sus archivos a la copia externa. Vuelve a intentarlo cuando termine.',
	pgx_err_changed:
		'Mientras se preparaba el intercambio, se agregaron registros al volumen. Vuelve a intentarlo.',
	pgx_err_other: 'Captua no pudo intercambiar las páginas. Vuelve a intentarlo.',
	pd_kept_on_unit: 'Guardar solo en este equipo',
	pd_kept_on_unit_offline:
		'En el modo "Solo en el escáner", Captua guarda cada volumen nuevo solo en este equipo.',
	pd_kept_on_unit_help:
		'Para volúmenes de prueba: Captua guarda sus imágenes solo en este equipo y no comprueba su código de referencia con Fisqua hasta que un administrador lo incluya.',
	offsite_vol_unknown: 'No se pudo consultar la copia externa de este volumen',
	offsite_last_verified: (
		day: 'today' | 'yesterday' | 'earlier',
		date: string,
		time: string
	): string => {
		const at = `${time.startsWith('01:') ? 'a la' : 'a las'} ${time}`;
		if (day === 'today') return `última verificación: hoy ${at}`;
		if (day === 'yesterday') return `última verificación: ayer ${at}`;
		return `última verificación: el ${date} ${at}`;
	},
	offsite_unit_title: 'Archivos de imagen',
	offsite_unit_off:
		'La copia externa de los archivos de imagen no está configurada en este equipo.',
	offsite_unit_mode_off:
		'En el modo actual, Captua guarda los archivos de imagen solo en este equipo.',
	offsite_unit_misconfigured:
		'La copia externa de los archivos de imagen no está bien configurada en este equipo. Un administrador tiene que corregir la configuración.',
	offsite_unit_empty: 'Todavía no hay archivos de imagen para copiar.',
	offsite_unit_volumes: (received: number, volumes: number) =>
		`${formatCount(received, 'es')} de ${formatCount(volumes, 'es')} ${volumes === 1 ? 'volumen' : 'volúmenes'} con copia externa completa.`,
	offsite_unit_files: (verified: number, total: number, pending: number) =>
		`${formatCount(verified, 'es')} de ${formatCount(total, 'es')} archivos verificados, ${formatCount(pending, 'es')} ${pending === 1 ? 'pendiente' : 'pendientes'}.`,
	offsite_unit_refused: (refused: number): string =>
		refused === 1
			? '1 archivo requiere atención.'
			: `${formatCount(refused, 'es')} archivos requieren atención.`,
	offsite_cfg_last_verified: (
		day: 'today' | 'yesterday' | 'earlier',
		date: string,
		time: string
	): string => {
		const at = `${time.startsWith('01:') ? 'a la' : 'a las'} ${time}`;
		if (day === 'today') return `Último archivo verificado hoy ${at}.`;
		if (day === 'yesterday') return `Último archivo verificado ayer ${at}.`;
		return `Último archivo verificado el ${date} ${at}.`;
	},
	offsite_cfg_never: 'Todavía no se ha verificado ningún archivo.',

	// ── Delivery to Fisqua (fisqua-state.ts) ──────────────────────────────
	// `day`, `date` and `time` as in offsite_last_verified.
	fisqua_vol_label: 'Envío de este volumen a Fisqua',
	fisqua_when: (day: 'today' | 'yesterday' | 'earlier', date: string, time: string): string => {
		const at = `${time.startsWith('01:') ? 'a la' : 'a las'} ${time}`;
		if (day === 'today') return `hoy ${at}`;
		if (day === 'yesterday') return `ayer ${at}`;
		return `el ${date} ${at}`;
	},
	fisqua_out_none: 'Todavía no se ha enviado a Fisqua',
	fisqua_out_waiting: 'Captua lo enviará a Fisqua cuando la copia externa esté completa',
	fisqua_out_sending: 'Captua está enviando el manifiesto de captura a Fisqua',
	fisqua_out_failed: (
		day: 'today' | 'yesterday' | 'earlier',
		date: string,
		time: string
	): string => {
		const at = `${time.startsWith('01:') ? 'a la' : 'a las'} ${time}`;
		const when =
			day === 'today' ? `hoy ${at}` : day === 'yesterday' ? `ayer ${at}` : `el ${date} ${at}`;
		return `Captua no pudo enviar el manifiesto de captura a Fisqua; lo intentará de nuevo ${when}`;
	},
	fisqua_out_failed_no_time:
		'Captua no pudo enviar el manifiesto de captura a Fisqua; lo intentará de nuevo',
	fisqua_out_not_exportable:
		'No se envió a Fisqua: Captua no puede generar el manifiesto de captura',
	fisqua_out_refused_by_fisqua: 'Fisqua rechazó el manifiesto de captura',
	fisqua_out_delivered: 'Enviado a Fisqua; a la espera de que Fisqua informe el estado',
	fisqua_out_superseded:
		'No se envió: el volumen se volvió a enviar a revisión y el nuevo envío lo reemplazó',
	fisqua_out_withdrawn: 'No se envió: el volumen se retiró de revisión',
	fisqua_st_received: 'Fisqua recibió el volumen',
	fisqua_st_registered: 'Fisqua registró el volumen',
	fisqua_st_preparing_review: 'Fisqua está preparando el volumen para la revisión de captura',
	fisqua_st_in_capture_qc: 'Fisqua está revisando la captura del volumen',
	fisqua_st_retakes_requested: 'Fisqua pide volver a capturar algunos registros',
	fisqua_st_approved: 'Fisqua aprobó la captura de todos los registros',
	fisqua_st_queued: 'En cola en Fisqua',
	fisqua_st_running: 'Fisqua está procesando el volumen',
	fisqua_st_review_pending: 'Las imágenes procesadas están a la espera de revisión en Fisqua',
	fisqua_st_published: 'Publicado en Fisqua',
	fisqua_st_refused: 'Fisqua rechazó el volumen',
	fisqua_st_superseded: 'Fisqua reemplazó este manifiesto por uno posterior',
	fisqua_st_failed: 'Fisqua no pudo procesar el volumen',
	fisqua_st_unknown: 'Fisqua todavía no tiene registro de este volumen',
	fisqua_st_other: 'Fisqua informa un estado que esta versión de Captua no reconoce',
	fisqua_checked: (day: 'today' | 'yesterday' | 'earlier', date: string, time: string): string => {
		const at = `${time.startsWith('01:') ? 'a la' : 'a las'} ${time}`;
		if (day === 'today') return `consultado hoy ${at}`;
		if (day === 'yesterday') return `consultado ayer ${at}`;
		return `consultado el ${date} ${at}`;
	},
	fisqua_problems: (n: number): string =>
		n === 1 ? '1 problema' : `${formatCount(n, 'es')} problemas`,
	fisqua_notes: (n: number): string => (n === 1 ? '1 nota' : `${formatCount(n, 'es')} notas`),
	fisqua_more: (n: number): string => `y ${formatCount(n, 'es')} más`,
	fisqua_note_unlisted_object: (key: string): string =>
		`La copia externa tiene un archivo que no aparece en el manifiesto de captura: ${key}`,
	fisqua_note_missing_object: (key: string): string =>
		`Un archivo del manifiesto de captura no está en la copia externa, pero Fisqua no lo usa para procesar el volumen. Archivo: ${key}`,
	fisqua_rule_bad_request:
		'Fisqua rechazó el manifiesto de captura por un error de formato, sin señalar el problema concreto.',
	fisqua_rule_payload_too_large:
		'Fisqua rechazó el manifiesto de captura por ser demasiado grande, sin señalar ningún problema concreto.',
	// Fisqua's own text, as it sent it.
	fisqua_problem_from_fisqua: (message: string): string => `Mensaje de Fisqua: ${message}`,
	fisqua_incident_object_missing:
		'Fisqua no encontró en la copia externa algunos archivos que Captua ya había verificado allí. Un administrador tiene que revisar la copia externa y averiguar qué pasó con ellos. Abajo está la lista de los archivos que faltan.',
	fisqua_role_single: 'Imagen única',
	fisqua_kind_capture: 'Archivo original',
	fisqua_kind_preview: 'Vista previa',
	fisqua_history: (n: number): string => `Envíos anteriores (${formatCount(n, 'es')})`,
	fisqua_cfg_token:
		'Fisqua no acepta el token configurado en este equipo, así que Captua dejó de enviarle volúmenes y de consultar en qué estado están. Un administrador tiene que corregir CAPTUA_FISQUA_TOKEN y reiniciar Captua.',
	fisqua_cfg_not_found:
		'Fisqua no reconoce la dirección configurada en este equipo, así que Captua dejó de enviarle volúmenes y de consultar en qué estado están. Un administrador tiene que corregir CAPTUA_FISQUA_ENV, CAPTUA_FISQUA_BASE_URL o CAPTUA_OFFSITE_TENANT y reiniciar Captua.',
	fisqua_cfg_redirect:
		'Las solicitudes a la dirección de Fisqua configurada en este equipo se redirigen a otra dirección. Captua no sigue esa redirección, para no enviar el token a otro sitio, y dejó de enviarle volúmenes a Fisqua y de consultar en qué estado están. Un administrador tiene que corregir CAPTUA_FISQUA_ENV o CAPTUA_FISQUA_BASE_URL y reiniciar Captua.',
	fisqua_cfg_version:
		'Fisqua no puede leer los manifiestos de captura de esta versión de Captua, así que Captua dejó de enviarle volúmenes y de consultar en qué estado están. Un administrador tiene que actualizar Captua o pedir que actualicen Fisqua.',
	fisqua_cfg_other:
		'Fisqua no acepta la configuración de este equipo, así que Captua dejó de enviarle volúmenes y de consultar en qué estado están. Un administrador tiene que revisar en este equipo la configuración del envío a Fisqua y reiniciar Captua.',
	fisqua_unit_title: 'Fisqua',
	fisqua_unit_off: 'El envío a Fisqua no está configurado en este equipo.',
	fisqua_unit_env_production:
		'Captua envía a Fisqua el manifiesto de captura de cada volumen cuando el volumen está en revisión y su copia externa está completa.',
	fisqua_unit_env_staging:
		'Captua envía el manifiesto de captura de cada volumen al servicio de pruebas de Fisqua (staging) cuando el volumen está en revisión y su copia externa está completa.',
	fisqua_unit_send_none: 'Captua no ha enviado nada a Fisqua desde el último reinicio.',
	fisqua_unit_send_done: (
		delivered: number,
		refused: number,
		failed: number,
		waiting: number
	): string =>
		`Último envío: ${formatCount(delivered, 'es')} ${delivered === 1 ? 'entregado' : 'entregados'}, ${formatCount(refused, 'es')} ${refused === 1 ? 'rechazado' : 'rechazados'}, ${formatCount(failed, 'es')} por reintentar, ${formatCount(waiting, 'es')} a la espera de la copia externa.`,
	fisqua_unit_send_config_error:
		'Último envío: detenido por el error de configuración que se indica abajo.',
	fisqua_unit_send_error:
		'Captua no pudo terminar el último envío. Lo intentará de nuevo después de la próxima subida de imágenes a la copia externa.',
	fisqua_unit_send_stopped:
		'Captua interrumpió el último envío antes de terminarlo y lo retomará después de la próxima subida de imágenes a la copia externa.',
	fisqua_unit_send_other: 'Captua no le envió nada a Fisqua en la última ronda de envíos.',
	fisqua_unit_poll_none:
		'Captua no le ha preguntado a Fisqua por el estado de ningún volumen desde el último reinicio.',
	fisqua_unit_poll_done: (asked: number, answered: number): string =>
		`Última consulta de estado: Captua preguntó por ${asked === 1 ? '1 volumen' : `${formatCount(asked, 'es')} volúmenes`} y Fisqua informó el estado de ${formatCount(answered, 'es')}.`,
	fisqua_unit_poll_config_error:
		'Última consulta de estado: detenida por el error de configuración que se indica abajo.',
	fisqua_unit_poll_error:
		'Captua no pudo terminar la última consulta de estado. Volverá a consultar más tarde.',
	fisqua_unit_poll_cooling:
		'Última consulta de estado: Fisqua pidió esperar. Captua volverá a consultar más tarde.',
	fisqua_unit_poll_other:
		'En la última consulta, Captua no le preguntó a Fisqua por ningún volumen.',

	// ── Freeing space on the card and restoring (NEH-248, offsite-free.ts) ──
	offsite_vol_stored: 'Copia externa completa',
	offsite_vol_freed: (files: number, bytes: number): string =>
		`${files === 1 ? '1 archivo liberado' : `${formatCount(files, 'es')} archivos liberados`} de la tarjeta (${formatBytes(bytes, 'es')})`,
	offsite_manage_open: 'Espacio en la tarjeta',
	offsite_manage_intro:
		'Al liberar espacio, Captua quita de la tarjeta de memoria las imágenes y vistas previas de este volumen que ya están verificadas en la copia externa. Conserva las miniaturas, así que el volumen se puede seguir consultando.',
	offsite_free_action: 'Liberar espacio en la tarjeta',
	offsite_restore_action: 'Restaurar en la tarjeta',
	offsite_planning: 'Captua está revisando qué se puede liberar…',
	offsite_free_confirm_title: '¿Liberar espacio en la tarjeta?',
	offsite_plan_will_free: (files: number, bytes: number): string =>
		files === 1
			? `Captua quitará 1 archivo (${formatBytes(bytes, 'es')}) de la tarjeta. Seguirá guardado en la copia externa.`
			: `Captua quitará ${formatCount(files, 'es')} archivos (${formatBytes(bytes, 'es')}) de la tarjeta. Seguirán guardados en la copia externa.`,
	// NEH-380: whether freed files can be brought back to this unit (`restorable`).
	offsite_free_restorable:
		'Más adelante, un administrador puede restaurar estos archivos en la tarjeta.',
	offsite_free_not_restorable:
		'Los archivos seguirán guardados en la copia externa, pero este equipo no puede leerla: desde aquí no será posible restaurarlos en la tarjeta ni exportar el volumen.',
	offsite_free_check_note:
		'Antes de quitar cada archivo, Captua vuelve a comparar su checksum con el de la copia externa. Puede tardar varios minutos.',
	offsite_plan_nothing: 'Captua no encontró archivos que se puedan liberar en este volumen.',
	offsite_plan_left: (n: number): string =>
		n === 1
			? 'Captua dejará 1 archivo en la tarjeta:'
			: `Captua dejará ${formatCount(n, 'es')} archivos en la tarjeta:`,
	offsite_free_confirm: 'Liberar espacio',
	offsite_running_free: 'Captua está liberando espacio en la tarjeta…',
	offsite_running_close_note:
		'Puedes cerrar esta ventana: Captua seguirá trabajando y verás el resultado en la línea de la copia externa del volumen.',
	offsite_free_done_title: 'Captua terminó de liberar espacio',
	offsite_free_done: (files: number, bytes: number): string =>
		files === 0
			? 'Captua no quitó ningún archivo de la tarjeta.'
			: files === 1
				? `Captua quitó 1 archivo (${formatBytes(bytes, 'es')}) de la tarjeta.`
				: `Captua quitó ${formatCount(files, 'es')} archivos (${formatBytes(bytes, 'es')}) de la tarjeta.`,
	offsite_done_left: (n: number): string =>
		n === 1
			? 'Captua dejó 1 archivo en la tarjeta:'
			: `Captua dejó ${formatCount(n, 'es')} archivos en la tarjeta:`,
	offsite_restore_confirm_title: '¿Restaurar el volumen en la tarjeta?',
	offsite_restore_confirm_body: (files: number, bytes: number): string =>
		files === 1
			? `Captua traerá de la copia externa el archivo liberado (${formatBytes(bytes, 'es')}), comprobará su checksum y lo pondrá de nuevo en su lugar en la tarjeta.`
			: `Captua traerá de la copia externa los ${formatCount(files, 'es')} archivos liberados (${formatBytes(bytes, 'es')}), comprobará el checksum de cada uno y los pondrá de nuevo en su lugar en la tarjeta.`,
	offsite_restore_space_note:
		'Asegúrate de que la tarjeta tenga ese espacio libre. Puede tardar bastante, según la conexión.',
	offsite_restore_confirm: 'Restaurar',
	offsite_running_restore: 'Captua está restaurando los archivos en la tarjeta…',
	offsite_restore_done_title: 'Captua terminó de restaurar el volumen',
	offsite_restore_done: (files: number, bytes: number): string =>
		files === 0
			? 'Captua no restauró ningún archivo.'
			: files === 1
				? `Captua restauró 1 archivo (${formatBytes(bytes, 'es')}) en la tarjeta.`
				: `Captua restauró ${formatCount(files, 'es')} archivos (${formatBytes(bytes, 'es')}) en la tarjeta.`,
	offsite_restore_left: (n: number): string =>
		n === 1
			? 'Captua no pudo restaurar 1 archivo:'
			: `Captua no pudo restaurar ${formatCount(n, 'es')} archivos:`,
	offsite_err_no_stem:
		'Este volumen no tiene raíz, así que ninguno de sus archivos está en la copia externa y no hay nada que liberar ni restaurar.',
	offsite_err_not_received:
		'Todavía hay archivos de este volumen sin verificar en la copia externa. Espera a que Captua termine de copiarlos.',
	offsite_err_listing:
		'Captua no pudo consultar la copia externa, así que no comprobó ni quitó ningún archivo. Intenta de nuevo más tarde.',
	offsite_err_no_read_remote:
		'Este equipo no está configurado para restaurar: necesita acceso de lectura a la copia externa. Pide a quien instaló el equipo que lo configure.',
	offsite_err_not_in_own_folder:
		'Algunos archivos de este volumen todavía no están en la carpeta propia del volumen, así que Captua no puede liberarlos ni restaurarlos. Captua los mueve allí al arrancar el equipo: reinicia el equipo y vuelve a intentarlo. Si después del reinicio Captua sigue sin poder liberarlos ni restaurarlos, un administrador tiene que revisar esos archivos.',
	offsite_err_job_running:
		'Captua ya está liberando o restaurando archivos de este volumen. Espera a que termine.',
	offsite_err_records_not_sent:
		'Este volumen tiene registros que no se han enviado a revisión. Primero envíalos a revisión y después libera espacio.',
	offsite_err_drive_unavailable:
		'El disco configurado para los proyectos no está disponible. Conéctalo y actívalo, o vuelve al almacenamiento interno, y después intenta de nuevo.',
	offsite_err_drive_not_directory:
		'La ruta de almacenamiento configurada para los proyectos no es una carpeta. Activa el disco de nuevo, o vuelve al almacenamiento interno, y después intenta de nuevo.',
	offsite_err_drive_not_mounted:
		'La ruta de almacenamiento configurada para los proyectos no está en un disco conectado. Conecta y activa el disco, o vuelve al almacenamiento interno, y después intenta de nuevo.',
	offsite_err_plan: 'Captua no pudo revisar qué se puede liberar. Intenta de nuevo en un momento.',
	offsite_err_free: 'Captua no pudo empezar a liberar espacio. Intenta de nuevo en un momento.',
	offsite_err_restore:
		'Captua no pudo empezar a restaurar el volumen. Intenta de nuevo en un momento.',
	offsite_err_job_free:
		'Captua se detuvo antes de terminar de liberar espacio. Revisa la línea de la copia externa del volumen y vuelve a intentarlo.',
	offsite_err_job_restore:
		'Captua se detuvo antes de terminar de restaurar el volumen. Revisa la línea de la copia externa del volumen y vuelve a intentarlo.',
	offsite_err_job_lost:
		'Captua perdió el rastro de esta tarea, quizá por un reinicio. Revisa la línea de la copia externa del volumen antes de volver a intentarlo.',
	offsite_err_poll:
		'No fue posible comunicarse con Captua mientras trabajaba. Puede que siga trabajando: revisa la línea de la copia externa del volumen en unos minutos.',
	offsite_reason_no_preview_digest: (n: number): string =>
		n === 1
			? '1 vista previa todavía no tiene checksum SHA-256 registrado. Captua la conserva en la tarjeta porque ese checksum solo se puede calcular a partir del archivo en el equipo.'
			: `${formatCount(n, 'es')} vistas previas todavía no tienen checksum SHA-256 registrado. Captua las conserva en la tarjeta porque ese checksum solo se puede calcular a partir del archivo en el equipo.`,
	offsite_reason_not_in_bucket: (n: number): string =>
		n === 1
			? '1 archivo no está en la copia externa.'
			: `${formatCount(n, 'es')} archivos no están en la copia externa.`,
	offsite_reason_listed_without_sha1: (n: number): string =>
		n === 1
			? '1 archivo aparece en la copia externa sin checksum para compararlo.'
			: `${formatCount(n, 'es')} archivos aparecen en la copia externa sin checksum para compararlos.`,
	offsite_reason_bucket_sha1_differs: (n: number): string =>
		n === 1
			? 'En la copia externa, 1 archivo no coincide con el de la tarjeta.'
			: `En la copia externa, ${formatCount(n, 'es')} archivos no coinciden con los de la tarjeta.`,
	offsite_reason_local_file_missing: (n: number): string =>
		n === 1
			? '1 archivo no está en la tarjeta.'
			: `${formatCount(n, 'es')} archivos no están en la tarjeta.`,
	offsite_reason_local_file_unreadable: (n: number): string =>
		n === 1
			? 'Captua no pudo leer 1 archivo de la tarjeta.'
			: `Captua no pudo leer ${formatCount(n, 'es')} archivos de la tarjeta.`,
	offsite_reason_local_sha1_differs: (n: number): string =>
		n === 1
			? '1 archivo de la tarjeta ya no coincide con su copia externa.'
			: `${formatCount(n, 'es')} archivos de la tarjeta ya no coinciden con su copia externa.`,
	offsite_reason_changed: (n: number): string =>
		n === 1
			? '1 archivo se modificó o se eliminó mientras Captua trabajaba.'
			: `${formatCount(n, 'es')} archivos se modificaron o se eliminaron mientras Captua trabajaba.`,
	offsite_reason_records_not_sent: (n: number): string =>
		n === 1
			? '1 archivo es de un registro que estaba sin enviar a revisión cuando Captua iba a quitarlo de la tarjeta. Envía ese registro a revisión y después vuelve a liberar espacio.'
			: `${formatCount(n, 'es')} archivos son de registros que estaban sin enviar a revisión cuando Captua iba a quitarlos de la tarjeta. Envía esos registros a revisión y después vuelve a liberar espacio.`,
	offsite_reason_could_not_remove: (n: number): string =>
		n === 1
			? 'Captua no pudo quitar 1 archivo de la tarjeta.'
			: `Captua no pudo quitar ${formatCount(n, 'es')} archivos de la tarjeta.`,
	offsite_reason_outside_storage: (n: number): string =>
		n === 1
			? '1 archivo tiene una ruta fuera del almacenamiento del equipo.'
			: `${formatCount(n, 'es')} archivos tienen una ruta fuera del almacenamiento del equipo.`,
	offsite_reason_local_file_differs: (n: number): string =>
		n === 1
			? '1 archivo tiene el mismo nombre que otro, distinto, que ya está en la tarjeta; Captua no tocó el de la tarjeta.'
			: `${formatCount(n, 'es')} archivos tienen el mismo nombre que otros, distintos, que ya están en la tarjeta; Captua no tocó los de la tarjeta.`,
	offsite_reason_copy_failed: (n: number): string =>
		n === 1
			? 'Captua no pudo traer 1 archivo de la copia externa.'
			: `Captua no pudo traer ${formatCount(n, 'es')} archivos de la copia externa.`,
	offsite_reason_sha1_differs: (n: number): string =>
		n === 1
			? '1 archivo traído de la copia externa no coincidió con su checksum; Captua lo descartó.'
			: `${formatCount(n, 'es')} archivos traídos de la copia externa no coincidieron con su checksum; Captua los descartó.`,
	offsite_reason_could_not_write: (n: number): string =>
		n === 1
			? 'Captua no pudo escribir 1 archivo en la tarjeta.'
			: `Captua no pudo escribir ${formatCount(n, 'es')} archivos en la tarjeta.`,
	offsite_reason_other: (n: number): string =>
		n === 1 ? '1 archivo, por otro motivo.' : `${formatCount(n, 'es')} archivos, por otros motivos.`
};
