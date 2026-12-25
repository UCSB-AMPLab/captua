// Spanish message catalogue, part `common`: the common messages, login,
// session, navigation, the guided tour, record and camera statuses, roles, the
// dashboard and the activity calendar. es.ts assembles the parts in order, and
// `en/common.ts` is typed against this part.
//
// Version: 0.5.0

import { formatCount } from '../../format-count';
import { formatBytes } from '../../format-bytes';

export const common = {
	// ── Common (shared across screens) ───────────────────────────────────────
	common_username_label: 'Usuario',
	common_password_label: 'Contraseña',
	common_show_password: 'Mostrar contraseña',
	common_hide_password: 'Ocultar contraseña',
	common_close: 'Cerrar',
	common_loading: 'Cargando',
	common_loading_ellipsis: 'Cargando…',
	common_cancel: 'Cancelar',
	common_save_changes: 'Guardar cambios',
	common_edit: 'Editar',
	common_delete: 'Eliminar',
	common_actions: 'Acciones',
	common_status: 'Estado',
	common_retry: 'Reintentar',
	common_user: 'Usuario',
	common_irreversible: 'Esta acción no se puede deshacer.',
	common_capture: 'Capturar',
	common_email: 'Correo electrónico',
	common_confirm_password: 'Confirmar contraseña',
	// The rule every new password is held to (lib/password-rule.ts), shown by the three forms that set one.
	common_password_too_short: (min: number) =>
		`La contraseña debe tener al menos ${min} caracteres.`,
	record_fallback_title: (id: number | string) => `Registro #${id}`,
	common_filters: 'Filtros',
	common_saving: 'Guardando…',
	common_deleting: 'Eliminando…',
	common_creating: 'Creando…',
	common_confirm: 'Confirmar',
	common_save: 'Guardar',

	// ── Login ────────────────────────────────────────────────────────────────
	login_username_placeholder: 'Ingresa tu usuario',
	login_password_placeholder: 'Ingresa tu contraseña',
	login_remember_me: 'Recuérdame',
	login_language_title: 'Elige tu idioma',
	login_language_desc:
		'Captua te muestra la interfaz en este idioma cada vez que inicias sesión, desde cualquier dispositivo. Puedes cambiarlo en Configuración › Idioma.',
	login_forgot_link: '¿Olvidaste tu contraseña?',
	login_forgot_dialog_aria: 'Recuperación de contraseña',
	login_forgot_title: 'Recuperar contraseña',
	login_forgot_message: 'Para recuperar tu contraseña, comunícate con el responsable del proyecto.',
	login_submit: 'Iniciar sesión',
	login_submit_loading: 'INICIAR SESIÓN',
	login_connected: 'Servidor conectado',
	login_offline: 'Sin conexión con el servidor',
	login_error_fill_all_fields: 'Por favor completa todos los campos',
	login_error_bad_credentials: 'Usuario o contraseña incorrectos',
	login_error_account_inactive: 'Esta cuenta está desactivada. Un administrador puede reactivarla.',
	login_error_unknown_role:
		'Tu cuenta tiene un rol que la aplicación no reconoce. Avisa al administrador.',
	login_error_backend_unavailable:
		'No se pudo conectar con el servidor. Puede que todavía no esté listo: espera unos segundos e intenta de nuevo.',
	login_error_locked_out: (minutes: number) =>
		minutes === 1
			? 'Demasiados intentos fallidos. Espera 1 minuto e intenta de nuevo.'
			: `Demasiados intentos fallidos. Espera ${minutes} minutos e intenta de nuevo.`,
	login_error_locked_out_unknown:
		'Demasiados intentos fallidos. Espera unos minutos e intenta de nuevo.',
	login_error_account_locked: (minutes: number) =>
		minutes === 1
			? 'Demasiados intentos fallidos con esta cuenta. Espera 1 minuto e intenta de nuevo.'
			: `Demasiados intentos fallidos con esta cuenta. Espera ${minutes} minutos e intenta de nuevo.`,
	login_error_account_locked_unknown:
		'Demasiados intentos fallidos con esta cuenta. Espera unos minutos e intenta de nuevo.',
	login_error_device_locked: (minutes: number) =>
		minutes === 1
			? 'Demasiados intentos fallidos desde este dispositivo. Espera 1 minuto e intenta de nuevo. Mientras tanto, nadie puede iniciar sesión aquí.'
			: `Demasiados intentos fallidos desde este dispositivo. Espera ${minutes} minutos e intenta de nuevo. Mientras tanto, nadie puede iniciar sesión aquí.`,
	login_error_device_locked_unknown:
		'Demasiados intentos fallidos desde este dispositivo. Espera unos minutos e intenta de nuevo. Mientras tanto, nadie puede iniciar sesión aquí.',

	// ── Session ──────────────────────────────────────────────────────────────
	session_validating: 'Verificando sesión…',
	session_backend_waiting: 'Esperando respuesta del servidor…',
	session_backend_waiting_detail:
		'Si acabas de encender el equipo, el servidor puede tardar unos segundos en responder. Captua seguirá intentando conectarse y continuará en cuanto lo logre.',

	// ── Navigation (dashboard) ───────────────────────────────────────────────
	nav_section_main: 'PRINCIPAL',
	nav_section_system: 'SISTEMA',
	nav_overview: 'Resumen',
	nav_projects: 'Proyectos',
	nav_users: 'Usuarios',
	nav_quick_scan: 'Captura rápida',
	nav_settings: 'Configuración',
	nav_collapse_sidebar: 'Contraer el menú lateral',
	nav_expand_sidebar: 'Expandir el menú lateral',
	nav_queue: 'Cola',
	nav_retakes: 'Por recapturar',
	nav_retakes_count: (n: number) =>
		n === 1 ? '1 registro por recapturar' : `${formatCount(n, 'es')} registros por recapturar`,
	// ── First-run guided tour (NEH-95) ────────────────────────────────────────
	// Tú, like the rest of the interface. The step texts name controls as the
	// operator sees them: several are icons without a visible label.
	nav_help: 'Ayuda',
	tour_aria: 'Recorrido guiado',
	tour_skip: 'Saltar el recorrido',
	tour_next: 'Siguiente',
	tour_prev: 'Anterior',
	tour_finish: 'Terminar',
	tour_invite_title: '¿Es tu primera vez en Captua?',
	tour_invite_body:
		'Haz un recorrido corto por las pantallas principales. También puedes hacerlo después, desde Ayuda, en el menú de tu cuenta.',
	tour_invite_decline: 'Ahora no',
	tour_invite_accept: 'Hacer el recorrido',
	tour_cameras_title: 'Cámaras',
	tour_cameras_body: 'Antes de empezar, verifica aquí que las dos cámaras estén conectadas.',
	tour_projects_title: 'Proyectos',
	tour_projects_body:
		'Un proyecto agrupa uno o varios volúmenes. Abre Proyectos para crear o elegir uno.',
	tour_volumes_title: 'Volúmenes',
	tour_volumes_body:
		'Cada libro, caja o legajo es un volumen. Abre Volúmenes para crear o elegir uno.',
	tour_queue_title: 'Cola',
	tour_queue_body: 'Los volúmenes por capturar vienen de Fisqua. Abre Cola para elegir uno.',
	tour_help_title: 'Ayuda',
	tour_help_body:
		'En cualquier pantalla, presiona tu nombre o tus iniciales y elige Ayuda para repetir el recorrido de esa pantalla.',
	tour_pictures_title: 'Las dos páginas',
	tour_pictures_body:
		'Cada imagen viene de una cámara. Verifica que la página se vea completa y al derecho.',
	tour_check_title: 'Revisar cámaras',
	tour_check_body:
		'Antes de cada sesión, haz aquí capturas de prueba para revisar el encuadre y el enfoque.',
	tour_shoot_title: 'Capturar',
	tour_shoot_body: 'Presiona este botón o el pedal para fotografiar las dos páginas.',
	tour_pairs_title: 'Pares capturados',
	tour_pairs_body:
		'Aquí se agrega cada par nuevo. Abre la lista y presiona un par para verlo de cerca o volver a capturarlo.',
	tour_review_title: 'Revisar',
	tour_review_body: 'Cuando termines, presiona "Revisar" para ir a la pantalla del volumen.',
	tour_pages_title: 'Páginas',
	tour_pages_body: 'Recorre las páginas y verifica que no falte ninguna ni haya imágenes borrosas.',
	tour_continue_title: 'Seguir capturando',
	tour_continue_body: 'Presiona "Capturar" para seguir donde quedaste.',
	tour_send_title: 'Enviar a revisión',
	tour_send_body: 'Envía el volumen cuando hayas capturado todas las páginas.',
	tour_follow_title: 'Revisión en Fisqua',
	tour_follow_body: 'El volumen se revisa en Fisqua. Aquí ves en qué va la revisión.',
	tour_export_title: 'Exportar',
	tour_export_body: 'Descarga aquí el volumen cuando todas las páginas estén aprobadas.',

	nav_logout: 'Salir',

	// ── Record statuses ──────────────────────────────────────────────────────
	status_captured: 'Capturado',
	status_in_review: 'En revisión',
	status_rejected: 'Rechazado',
	status_approved: 'Aprobado',
	// Fisqua's third QC decision (contract 1.6).
	status_excluded: 'Excluido',
	status_excluded_hint:
		'Fisqua excluyó este registro porque no es una página del volumen. No hay que volver a capturarlo.',
	excluded_note_label: 'Motivo:',

	// ── Roles ────────────────────────────────────────────────────────────────
	role_admin: 'Administrador',
	role_operator: 'Operario',
	role_reviewer: 'Revisor',
	role_testing: 'Pruebas',
	testing_badge: 'Pruebas',
	role_admin_desc: 'Gestión completa del sistema',
	role_operator_desc: 'Digitalización de documentos',
	role_reviewer_desc: 'Control de calidad',
	role_quick_scan: 'Solo captura rápida',
	role_quick_scan_desc: 'Toma de fotos, sin volúmenes',

	// ── Camera statuses (shared) ─────────────────────────────────────────────
	camera_not_detected: 'No detectada',

	// ── Dashboard (overview) ─────────────────────────────────────────────────
	dash_greeting: (name: string) => `¡Hola ${name}!`,
	dash_greeting_fallback: 'bienvenido',
	dash_subtitle_cameras: 'Estado del equipo, volúmenes en curso y actividad.',
	// For a role without the camera block (the reviewer).
	dash_subtitle_no_cameras: 'Volúmenes en curso y actividad.',
	dash_attention_title: 'Por resolver',
	// "Por resolver": the cameras' recorded alignment (NEH-462), administrators only.
	dash_align_title: 'Registra la alineación de las cámaras',
	dash_align_missing:
		'Captua no tiene registrada la alineación de las cámaras. Fotografía la tarjeta de alineación con cada cámara.',
	dash_align_stale:
		'Las cámaras conectadas ya no son el mismo par que cuando se registró su alineación. Vuelve a fotografiar la tarjeta de alineación con cada cámara.',
	dash_align_stale_card:
		'La alineación de las cámaras se registró con una versión anterior de la tarjeta de alineación. Imprime las tarjetas actuales y fotografía cada una con su cámara.',
	dash_align_adjust_title: 'Hay que ajustar una cámara',
	dash_align_adjust:
		'La alineación registrada de una cámara está por fuera de los límites. Mientras no se registre una alineación dentro de los límites, Captua solo permite capturar a un administrador. Ajusta la cámara y vuelve a fotografiar con ella la tarjeta de alineación.',
	dash_align_go: 'Registrar la alineación',
	// "Por resolver": volumes sent to review before with new records not
	// sent (NEH-457). The row's button is vol_handover_confirm_submit.
	dash_unsent_title: (n: number) =>
		n === 1
			? '1 volumen tiene registros que no se han enviado a revisión'
			: `${formatCount(n, 'es')} volúmenes tienen registros que no se han enviado a revisión`,
	dash_unsent_body:
		'Estos registros ya están capturados, pero nadie puede revisarlos hasta que los envíes a revisión.',
	dash_unsent_list_title: 'Volúmenes con registros por enviar',
	dash_unsent_count: (n: number) =>
		n === 1 ? '1 registro nuevo' : `${formatCount(n, 'es')} registros nuevos`,
	dash_unsent_send_label: (name: string) => `Enviar a revisión los registros nuevos de ${name}`,
	dash_unsent_sent: (name: string, n: number) =>
		n === 1
			? `Se envió a revisión 1 registro de ${name}.`
			: `Se enviaron a revisión ${formatCount(n, 'es')} registros de ${name}.`,
	// "Por resolver", administrators only (NEH-346): the unit's exposure is
	// not chosen, a camera did not take a chosen value, or a camera chooses
	// its own white balance or ISO (NEH-513).
	dash_exposure_not_set_title: 'La exposición no está fijada',
	dash_exposure_not_set_body:
		'Cada cámara ajusta por su cuenta el balance de blancos, el ISO y la velocidad de obturación, así que las dos pueden dar colores distintos. Elige los valores en Configuración › Cámaras.',
	dash_exposure_unconfirmed_title: 'No se pudo fijar la exposición',
	dash_exposure_unconfirmed_camera: (camera: string, settings: string) => `${camera}: ${settings}.`,
	dash_exposure_unconfirmed_body:
		'Mientras tanto, las capturas se hacen con la configuración propia de cada cámara.',
	// Once chosen, a camera that chooses its own white balance or ISO for
	// every picture (NEH-513); `n` counts the settings named.
	dash_exposure_automatic_title: 'Algunos ajustes de exposición están en automático',
	dash_exposure_automatic_camera: (camera: string, settings: string, n: number) =>
		`${camera}: ${settings} ${n === 1 ? 'está' : 'están'} en automático.`,
	dash_exposure_automatic_body:
		'Con estos ajustes en automático, la cámara elige el valor por su cuenta en cada foto, así que las dos páginas de un par, o un par y el siguiente, pueden salir con brillo y color distintos. Elige los valores en Configuración › Cámaras.',
	dash_exposure_link: 'Abrir la configuración de las cámaras',
	// Storage alert: fragments around the <strong> and the link to Settings
	// (the link text reuses nav_settings).
	dash_storage_alert_p1: 'El almacenamiento está al ',
	dash_storage_alert_p2: (used: string, total: string) => ` (${used} / ${total}). Revisa la `,
	dash_storage_alert_p3: ' para liberar espacio.',
	dash_storage_alert_ask_admin: (used: string, total: string) =>
		` (${used} / ${total}). Pide a un administrador o a un operario que libere espacio.`,
	// After the storage sentence, admin and operator: the total of GET /system/storage/freeable.
	dash_storage_can_free: (bytes: number) => `Puedes liberar ${formatBytes(bytes, 'es')}.`,
	dash_kpi_active_projects: 'Proyectos activos',
	dash_kpi_volumes: 'Volúmenes',
	dash_kpi_total_records: 'Total registros',
	dash_kpi_failed: 'No se pudo cargar esta cifra.',
	dash_in_progress: 'Digitalizaciones en curso',
	dash_col_volume: 'Volumen',
	dash_col_project: 'Proyecto',
	dash_col_last_activity: 'Última modificación',
	dash_col_actions: 'Acciones',
	// Board or table view of the "in progress" block
	dash_view_label: 'Vista',
	dash_view_board: 'Tablero',
	dash_view_table: 'Tabla',
	dash_col_progress: 'Avance',
	dash_records_count: (n: number) => (n === 1 ? '1 registro' : `${formatCount(n, 'es')} registros`),
	dash_stage_capture: 'En captura',
	dash_stage_capture_desc: 'Volúmenes con registros que todavía no están en revisión.',
	dash_stage_recapture: 'Por recapturar',
	dash_stage_recapture_desc: 'Volúmenes con imágenes rechazadas que hay que volver a capturar.',
	dash_stage_review: 'En revisión',
	dash_stage_review_desc: 'Volúmenes con registros pendientes de revisión.',
	dash_stage_approved: 'Aprobado',
	dash_stage_approved_desc: 'Volúmenes con todos los registros aprobados, listos para exportar.',
	dash_progress_load_error: 'No se pudo cargar el avance de los volúmenes',
	// The camera by its confirmed role (`left` is the right camera), and by
	// its number when no role is confirmed.
	dash_camera_left: 'Cámara derecha',
	dash_camera_right: 'Cámara izquierda',
	dash_camera_n: (n: number) => `Cámara ${n}`,
	// Detail shown after a test capture's failure line and a colon, hence lowercase.
	dash_camera_capture_not_connected: 'la cámara no está conectada',
	dash_camera_capture_timeout: 'la cámara no entregó la imagen a tiempo',
	dash_camera_missing_hint: (side: string) =>
		`${side}: no se detecta. Revisa que la cámara esté encendida y conectada, y luego presiona "Reconectar cámaras".`,
	dash_camera_missing_title: 'Captua no detecta una de las cámaras.',
	dash_cameras_none_title: 'Captua no detecta ninguna cámara.',
	dash_cameras_none_hint:
		'Revisa que las dos cámaras estén encendidas y conectadas, y luego presiona "Reconectar cámaras".',
	// A listed camera the unit cannot capture with (the device list's `error`).
	dash_camera_unusable_badge: 'No se puede capturar',
	dash_camera_unusable_title: 'Captua no puede capturar con una de las cámaras.',
	dash_camera_unusable_title_both: 'Captua no puede capturar con ninguna de las dos cámaras.',
	dash_camera_unusable_body:
		'La cámara está conectada, pero Captua no puede capturar con ella. Para ver el motivo, presiona "Revisar cámaras".',
	dash_camera_unusable_body_both:
		'Las dos cámaras están conectadas, pero Captua no puede capturar con ellas. Para ver el motivo, presiona "Revisar cámaras".',
	// A listed camera whose start has not returned (the device list's
	// `not_answering`, NEH-467); the notice's body is lv_camera_not_answering.
	dash_camera_not_answering_badge: 'No responde',
	dash_camera_not_answering_title: 'Captua no recibe respuesta de una de las cámaras.',
	dash_camera_not_answering_title_both: 'Captua no recibe respuesta de ninguna de las dos cámaras.',
	dash_camera_reconnect: 'Reconectar cámaras',
	dash_camera_reconnect_error: 'No se pudo reconectar',

	// ── Activity calendar ────────────────────────────────────────────────────
	dash_cal_title: 'Calendario de actividad',
	dash_cal_view: 'Vista',
	dash_cal_view_captures: 'Capturas',
	dash_cal_view_reviews: 'Revisiones',
	dash_cal_subtitle_captures: 'Imágenes capturadas por día en los últimos seis meses',
	dash_cal_subtitle_reviews: 'Registros aprobados o rechazados por día en los últimos seis meses',
	dash_cal_map_captures: 'Imágenes capturadas por día',
	dash_cal_map_reviews: 'Registros revisados por día',
	dash_cal_weekday_mon: 'lun',
	dash_cal_weekday_wed: 'mié',
	dash_cal_weekday_fri: 'vie',
	dash_cal_less: 'Menos',
	dash_cal_more: 'Más',
	dash_cal_day_captures: (n: number, date: string) =>
		n === 1
			? `1 imagen capturada el ${date}`
			: `${formatCount(n, 'es')} imágenes capturadas el ${date}`,
	dash_cal_day_reviews: (n: number, date: string) =>
		n === 1
			? `1 registro revisado el ${date}`
			: `${formatCount(n, 'es')} registros revisados el ${date}`,
	dash_cal_days_captures: 'Días con capturas',
	dash_cal_total_captures: 'Imágenes capturadas',
	dash_cal_days_reviews: 'Días con revisiones',
	dash_cal_total_reviews: 'Registros revisados',
	dash_cal_error: 'No se pudo cargar el calendario de actividad.'
};
