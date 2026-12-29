// Spanish message catalogue, part `capture`: first-time setup, the welcome,
// camera controls, the live view, the alignment card and "Which camera is
// this?". es.ts assembles the parts in order, and `en/capture.ts` is typed
// against this part.
//
// Version: 0.5.2

import type { PageEdge } from '../../focal-length';
import { formatDecimal } from '../../format-number';
import { edgesInSentenceEs } from '../page-edges';

export const capture = {
	// ── First-time setup ─────────────────────────────────────────────────────
	setup_title: 'Configuración inicial',
	setup_subtitle: 'Crea la cuenta del administrador.',
	setup_ph_username: 'ej. admin',
	setup_ph_email: 'admin@ejemplo.com',
	setup_ph_password: 'Al menos 8 caracteres',
	setup_ph_confirm: 'Repite la contraseña',
	setup_submit: 'Crear cuenta de administrador',
	setup_submit_loading: 'CREANDO CUENTA',
	setup_creating: 'Creando la cuenta…',
	setup_step: (n: number, total: number) => `Paso ${n} de ${total}`,
	setup_change_language: 'Cambiar el idioma',
	setup_not_local:
		'La configuración inicial está pensada para hacerse en la pantalla del propio equipo. Para hacerla desde otro dispositivo, necesitas el token de arranque.',
	setup_err_signin:
		'La cuenta quedó creada, pero Captua no pudo iniciar tu sesión. Hazlo tú desde la página de inicio de sesión.',
	setup_no_answer:
		'Captua no recibió respuesta del equipo, así que no sabe si la cuenta quedó creada.',
	setup_check_account: 'Comprobar si la cuenta quedó creada',
	setup_check_failed: 'Captua no pudo hacer la comprobación. Intenta de nuevo.',
	setup_other_account:
		'Este equipo ya tiene una cuenta, pero no es la que escribiste. Pídele a quien la creó que te agregue como usuario.',
	setup_go_to_login: 'Ir a la página de inicio de sesión',
	setup_network_title: 'Conecta el equipo a una red',
	setup_network_desc: 'Puedes hacerlo ahora o más tarde, en Configuración › Red.',
	setup_network_continue: 'Continuar',
	setup_network_later: 'Configurar más tarde',
	setup_tz_title: 'Elige la zona horaria del equipo',
	setup_tz_desc: 'Puedes hacerlo ahora o más tarde, en Configuración › Este equipo.',
	setup_tz_continue: 'Continuar',
	setup_tz_later: 'Configurar más tarde',
	setup_err_exists: 'Ya hay una cuenta con ese usuario o ese correo.',
	setup_err_create: 'No se pudo crear la cuenta. Revisa la conexión con el equipo.',
	setup_token_label: 'Token de arranque',
	setup_ph_token: 'Pega el token de arranque del equipo',
	setup_token_hint: 'Es obligatorio en un equipo ya preparado; en desarrollo, déjalo vacío.',
	setup_err_token: 'Falta el token de arranque o no es correcto. Revisa el token en el equipo.',
	setup_err_unavailable:
		'La configuración inicial no está disponible: este equipo no tiene un token de arranque.',
	setup_val_username_required: 'El nombre de usuario es obligatorio',
	setup_val_username_short: 'El nombre de usuario debe tener al menos 3 caracteres',
	setup_val_email_format: 'El correo no tiene un formato válido',
	setup_val_password_required: 'La contraseña es obligatoria',
	setup_val_password_mismatch: 'Las contraseñas no coinciden',

	// ── Welcome ──────────────────────────────────────────────────────────────

	// ── Camera controls ──────────────────────────────────────────────────────
	cam_panel_title: 'Controles de cámara',
	cam_panel_expand_aria: 'Control de cámara',
	cam_panel_collapse: 'Colapsar panel',
	cam_mode_single: 'Una cámara',
	cam_mode_double: 'Dos cámaras',
	cam_calibrated: 'Calibrada',
	cam_none_detected: 'Sin cámaras detectadas',
	cam_connected: 'Conectada',
	cam_fallback_name: 'Cámara',
	cam_reconnect: 'Reconectar cámaras',
	cam_reconnect_error: 'No se pudo reconectar',
	cam_section_basic: 'Ajustes básicos',
	cam_section_basic_info:
		'Cómo queda orientada la página, cuánta luz entra y en qué formato se guarda la imagen.',
	cam_section_focus: 'Enfoque',
	cam_section_focus_info: 'Ajusta el enfoque para que la imagen salga nítida.',
	cam_section_settings: 'Color y exposición',
	cam_section_settings_info:
		'Ajusta el color y la exposición para que el documento se vea con sus colores reales.',
	cam_live_controls_unavailable:
		'Estos controles se muestran cuando hay conectada una cámara que los admite.',
	cam_capabilities_failed:
		'El sistema de captura no está disponible, así que no se pueden mostrar estos controles. Presiona "Reconectar cámaras" y, si sigue igual, reinicia el equipo.',
	cam_orientation: 'Orientación',
	cam_rotate_ccw: 'Girar 90° a la izquierda',
	cam_rotate_cw: 'Girar 90° a la derecha',
	cam_shutter: 'Velocidad de obturación',
	cam_aperture: 'Apertura',
	cam_format: 'Formato',
	// The line under the format selector. RAW+JPEG differs by camera type.
	cam_format_note_raw_dslr:
		'La cámara guarda un archivo RAW (CR2) con un JPEG adentro. Captua extrae ese JPEG para mostrarlo.',
	cam_format_note_raw_chdk:
		'La cámara envía un archivo RAW (DNG) y un JPEG de la misma captura. Captua guarda los dos.',
	cam_format_note_jpeg: 'La cámara guarda solo un JPEG.',
	cam_focusing: 'Enfocando…',
	cam_autofocus: 'Enfoque automático',
	// The same button for a camera whose lens Captua sets itself (NEH-500).
	cam_calibrate_focus: 'Calibrar el enfoque',
	cam_manual_focus: 'Enfoque manual',
	cam_focus_slider_aria: 'Posición de foco (dioptrías)',
	cam_focus_infinity: 'Infinito (lejos)',
	cam_focus_macro: 'Macro (10 cm)',
	cam_zoom_reset_aria: 'Restablecer zoom a 1×',
	cam_zoom_reset: 'restablecer',
	cam_zoom_slider_aria: 'Zoom de cámara (ScalerCrop)',
	// DSLR note: fragments around the <strong>MF</strong>
	cam_dslr_note_p1: 'Pon el interruptor del lente en ',
	cam_dslr_note_p2: ' antes de capturar.',
	cam_dslr_note_p3: 'El enfoque automático (AF) bloquea las DSLR de Canon unos 12 segundos.',
	cam_dslr_af_warning: (mode: string) =>
		`El lente está en ${mode}. La captura puede quedarse bloqueada hasta que el interruptor del lente esté en MF.`,
	cam_wb: 'Balance de blancos',
	cam_wb_calibrate_aria: 'Calibrar el balance de blancos automáticamente',
	cam_wb_cancel_aria: 'Cancelar la muestra para el balance de blancos',
	cam_wb_sample_aria:
		'Tomar una muestra para el balance de blancos: toca un área blanca en la previsualización (experimental)',
	cam_wb_hint: 'Selecciona un área blanca o gris neutro en la previsualización.',
	cam_temperature: 'Temperatura',
	cam_tint: 'Tinte',
	cam_exposure: 'Exposición',
	cam_histogram: 'Histograma',
	cam_histogram_info:
		'Verifica que la imagen no pierda detalle en las zonas claras ni en las oscuras.',
	cam_histogram_empty: 'El histograma se muestra cuando hay imagen en la previsualización.',
	cam_focus_result: (dpt: number) => `Foco: ${formatDecimal(dpt, 'es', 2, 2)} dioptrías`,
	cam_af_failed: 'No se pudo enfocar automáticamente',
	cam_af_error: 'Error al enfocar automáticamente',
	// A focus calibration on a camera whose lens Captua sets through its lens
	// control (NEH-500): the raw position, never diopters, and the failures
	// with a code of their own.
	cam_focus_set_lens_position: (n: number) => `Enfoque ajustado. Posición del lente: ${n}.`,
	cam_focus_no_sharp_position:
		'Captua no encontró ninguna posición del lente con la que la imagen se vea más nítida. Revisa que haya una página debajo de la cámara y suficiente luz sobre ella, y vuelve a calibrar el enfoque.',
	cam_focus_no_lens_control: 'Captua no puede ajustar el enfoque de esta cámara.',
	cam_wb_calibrated: (kelvin: number | null) =>
		kelvin
			? `Balance de blancos calibrado (~${formatDecimal(kelvin, 'es', 0)} K)`
			: 'Balance de blancos calibrado',
	cam_wb_failed: 'No se pudo calibrar el balance de blancos',
	cam_wb_error: 'Error al calibrar el balance de blancos',
	cam_wb_invalid_pixel: 'Píxel inválido — elige un área con luz',
	cam_wb_sampled: (r: number, b: number) =>
		`Balance de blancos ajustado con la muestra (R=${formatDecimal(r, 'es', 2, 2)}; B=${formatDecimal(b, 'es', 2, 2)})`,
	cam_wb_save_error: 'No se pudo guardar el balance de blancos',
	cam_wb_apply_error: 'No se pudo aplicar el balance de blancos',

	// ── Live view ────────────────────────────────────────────────────────────
	lv_reconnecting: 'Reconectando con la cámara…',
	lv_camera_left_alt: 'Cámara derecha · par/verso',
	lv_camera_right_alt: 'Cámara izquierda · impar/recto',
	lv_wb_click_hint: 'Selecciona un área blanca o gris neutro en la previsualización',
	lv_no_signal_left: 'Sin señal — Cámara derecha',
	lv_no_signal_right: 'Sin señal — Cámara izquierda',
	lv_no_signal: 'Sin señal',
	lv_check_hw: 'Verifica la conexión de la cámara',
	lv_camera_missing:
		'Cámara no detectada. Revisa que la cámara esté encendida y conectada, y luego presiona "Reconectar cámaras".',
	lv_camera_no_image:
		'La cámara está conectada, pero no envía ninguna imagen. Revisa que esté encendida y que su cable esté bien conectado, y luego presiona "Reconectar cámaras".',
	// The same, on a unit with Canon cameras, which have a power switch and a USB cable.
	lv_camera_no_image_usb:
		'La cámara está conectada, pero no envía ninguna imagen. Apágala y vuelve a encenderla. Si sigue igual, desconecta el cable USB de la cámara y vuelve a conectarlo.',
	// A camera whose start has not returned (NEH-418), named by
	// lv_camera_in_sentence.
	lv_camera_not_answering: (camera: string): string =>
		`Captua no recibe respuesta de ${camera}. Apágala y vuelve a encenderla. Si sigue igual, reinicia el equipo.`,
	lv_rotate_ccw: 'Girar a la izquierda',
	lv_rotate_cw: 'Girar a la derecha',
	// A camera named inside a sentence: by the page its role gives it (the
	// camera with role left photographs the even/verso page, on the right),
	// by its number, or, with one camera, plainly.
	lv_camera_in_sentence: (
		which: { role: 'left' | 'right' } | { number: number } | { single: true }
	): string =>
		'role' in which
			? `la cámara ${which.role === 'left' ? 'derecha' : 'izquierda'}`
			: 'number' in which
				? `la cámara ${which.number}`
				: 'la cámara',
	lv_orientation_save_failed: (camera: string): string =>
		`Captua no pudo guardar la orientación de ${camera}. Usará esta orientación en las capturas mientras esta pantalla siga abierta, pero si la recargas o vuelves a abrirla verás la anterior. Presiona "Reintentar" para guardar esta orientación.`,
	lv_controls_collapse: 'Ocultar controles',
	lv_controls_expand: 'Mostrar controles',
	lv_grid_settings: 'Ajustes de cuadrícula',
	lv_swap_orientation: 'Intercambiar las páginas de las dos cámaras',
	lv_orientation_swapped:
		'Intercambiar las páginas de las dos cámaras (ahora la cámara 2 fotografía la página par/verso)',
	lv_orientation_normal:
		'Intercambiar las páginas de las dos cámaras (ahora la cámara 1 fotografía la página par/verso)',
	lv_grid_modal_title: 'Cuadrícula y guías',
	lv_grid_modal_subtitle: 'Activa las ayudas visuales de encuadre.',
	lv_grid: 'Cuadrícula',
	lv_grid_desc: 'Mostrar una cuadrícula de 3×3 sobre la previsualización',
	lv_guides: 'Líneas guía',
	lv_guides_desc: 'Guías arrastrables (rojo)',
	// Capture key (foot pedal)
	lv_capture_key_current: (chord: string) => `Tecla de captura: ${chord}`,
	lv_capture_key_desc:
		'La tecla que presionas para hacer una captura en la pantalla de captura. Puedes presionarla en el teclado o enviarla desde otro dispositivo. Este ajuste es del equipo y vale en todos los navegadores.',
	lv_capture_key_learn: 'Presiona la tecla que quieres asignar o usa el dispositivo que la envía',
	lv_capture_key_learning: 'Presiona la tecla ahora…',
	lv_capture_key_reset: 'Usar la tecla predeterminada',
	lv_capture_key_note:
		'Mientras esta tecla esté asignada a la captura, presionarla ya no activa el botón seleccionado en la pantalla de captura. Si la tecla la envía un dispositivo distinto del teclado, configúralo para que envíe una sola pulsación, no una macro ni una repetición.',
	lv_capture_key_modifier_only: (modifier: string) =>
		`El dispositivo solo envió ${modifier}. Presiona la tecla que quieres asignar, no solo una tecla modificadora.`,
	lv_capture_key_unbindable:
		'El dispositivo envió una tecla que no se puede asignar a la captura. Intenta de nuevo.',
	lv_capture_key_space: 'Espacio',
	lv_capture_error: 'Error al capturar',
	lv_capture_not_ready: 'Cargando el volumen…',
	// A capture still in flight after 10 s, and one whose request ended in a
	// timeout while the unit may still have saved it (capture-check.ts).
	lv_capture_still_working:
		'La cámara está tardando más de lo normal. Espera a que Captua termine esta captura.',
	lv_capture_maybe_saved:
		'La cámara no respondió a tiempo. Puede que la captura se haya guardado: espera mientras Captua lo comprueba.',
	lv_capture_found: 'La captura se guardó.',
	lv_capture_not_saved: 'No se guardó ninguna captura. Revisa la cámara y vuelve a capturar.',
	// A capture whose outcome the check could not learn: what to check
	// depends on the attempt (capture-check.ts CaptureAttempt) and the mode.
	lv_capture_unknown: (attempt: 'new' | 'retake' | 'another', single: boolean): string =>
		'Captua no pudo comprobar si la captura se guardó. ' +
		(attempt === 'new'
			? single
				? 'Revisa la última imagen del volumen antes de volver a capturar.'
				: 'Revisa el último par de páginas del volumen antes de volver a capturar.'
			: attempt === 'retake'
				? single
					? 'Revisa esta imagen antes de volver a capturarla.'
					: 'Revisa este par de páginas antes de volver a capturarlo.'
				: single
					? 'Revisa las imágenes alrededor de esta antes de volver a capturar.'
					: 'Revisa los pares de páginas alrededor de este antes de volver a capturar.'),
	// A capture refused because the backend could not list the cameras (NEH-427).
	lv_capture_camera_list_unreadable: (single: boolean): string =>
		single
			? 'Captua no pudo leer la lista de cámaras, así que no hizo la captura. Revisa que la cámara esté encendida y que el cable USB esté conectado. Luego vuelve a capturar.'
			: 'Captua no pudo leer la lista de cámaras, así que no hizo la captura. Revisa que las dos cámaras estén encendidas y que los cables USB estén conectados. Luego vuelve a capturar.',
	lv_records_unread:
		'Captua no pudo cargar los registros de este volumen, así que todavía no se puede capturar.',
	lv_needs_stem: 'Para capturar imágenes de este volumen, primero hay que asignarle una raíz.',
	lv_needs_stem_link: 'Asignar la raíz',
	// Errors for a capture or retake the backend refused (capture-errors.ts).
	// No final period, like lv_capture_error in the on-screen notice;
	// lvm_retake_error adds one.
	lv_err_no_volume: 'Elige un volumen antes de capturar',
	lv_err_volume_not_found: 'Este volumen ya no está en el catálogo',
	lv_err_record_not_found: 'Este registro ya no está en el catálogo',
	lv_err_retake_volume:
		'Un registro solo se puede volver a capturar desde el volumen al que pertenece',
	lv_err_retake_mode: (mode: 'single' | 'dual'): string =>
		mode === 'dual'
			? 'Este registro se capturó con dos cámaras; para volver a capturarlo, elige "Dos cámaras"'
			: 'Este registro se capturó con una cámara; para volver a capturarlo, elige "Una cámara"',
	lv_err_camera_not_connected: (n: number) => `La cámara ${n} no está conectada`,
	// Captua could not set a camera's lens before a capture or a focus
	// calibration (NEH-500), named by lv_camera_in_sentence.
	lv_err_focus_lens_not_set: (camera: string): string =>
		`Captua no pudo ajustar el enfoque de ${camera}. Reinicia el equipo. Si sigue igual, revisa el cable de la cámara.`,
	// Captua could not set a camera to the capture format stored for it
	// (NEH-475): the camera refused it, or its identity is ambiguous so the
	// format could not be read. Named by lv_camera_in_sentence. A colour
	// card shot uses the same lines.
	lv_err_format_not_set: (camera: string): string =>
		`Captua no hizo la captura: no pudo configurar ${camera} en el formato de captura elegido para ella. Apágala y enciéndela de nuevo, revisa que el dial de modo esté en una posición en la que se pueda usar ese formato y vuelve a capturar.`,
	lv_err_format_body_unknown: (camera: string): string =>
		`Captua no hizo la captura: no pudo identificar ${camera}, así que no sabe en qué formato de captura configurarla. Apágala, enciéndela de nuevo y vuelve a capturar. Si sigue igual, reinicia el equipo.`,
	lv_err_numbers_taken:
		'Captua no hizo la captura: ya hay archivos en el disco con los próximos números de captura de este volumen; un administrador tiene que revisar esos archivos',
	lv_err_retake_status:
		'Solo se puede volver a capturar un registro en estado Capturado o Rechazado',
	lv_err_resolution_in_name:
		'Captua no puede incluir la resolución en el nombre de archivo de las capturas',
	lv_err_name_too_long:
		'Captua no hizo la captura: el nombre de archivo tendría más de 36 caracteres',
	lv_err_capture_limit:
		'Captua no hizo la captura: este volumen llegó al límite de 9999 capturas; hace falta un volumen nuevo',
	// NEH-380: the 507 `storage_reserve`, for whoever can free space and for everyone else.
	lv_err_storage_reserve_free:
		'Captua no hizo la captura: el almacenamiento está casi lleno y Captua necesita lo que queda para seguir funcionando; libera espacio en Configuración › Almacenamiento',
	lv_err_storage_reserve:
		'Captua no hizo la captura: el almacenamiento está casi lleno y Captua necesita lo que queda para seguir funcionando; pide a un administrador o a un operario que libere espacio',
	cc_recover: 'Omitidas · Tomar fotos',
	cc_recover_hint:
		'Se omitieron las fotos de la tarjeta de color. Las que tomes ahora quedarán registradas después de las páginas ya capturadas.',
	cc_skip_again:
		'Captua descartará las fotos de este intento. Las fotos de la tarjeta de color seguirán registradas como omitidas.',
	lv_guide: 'Ayuda',
	lv_start_hint: 'Encuadra las páginas y presiona el botón blanco.',
	lv_review_hint: 'Comprueba que las páginas se puedan leer. Al terminar, presiona "Revisar".',
	// Follows the count of captures, in lower case.
	lv_film: (n: number): string => (n === 1 ? 'captura' : 'capturas'),
	lv_screen_zoom: 'Zoom de pantalla',
	lv_test_focal: 'En la última prueba',
	lv_optical: 'Zoom del lente',
	lv_capture_btn: 'Capturar',
	lv_zoom_in: 'Acercar',
	lv_zoom_out: 'Alejar',
	// NEH-334: units without a continuous preview show the last capture and
	// fetch a live frame only on request.
	lv_refresh_preview: 'Actualizar previsualización',
	lv_last_capture: 'Última captura',
	lv_preview_unsaved: 'Previsualización (sin guardar)',
	lv_preview_failed:
		'No se pudo obtener la previsualización. Presiona "Actualizar previsualización" para intentar de nuevo.',
	lv_thumb_empty: 'Sin capturas aún — usa el botón de captura',
	// NEH-388: the line over the strip and each thumbnail's name; `single`
	// when the screen captures with one camera, so a record is one image.
	lv_thumb_hint: (single: boolean): string =>
		single
			? 'Presiona una miniatura para ver la imagen o volver a capturarla.'
			: 'Presiona una miniatura para ver el par de páginas o volver a capturarlo.',
	lv_thumb_name: (title: string, single: boolean): string =>
		single
			? `${title}: ver la imagen o volver a capturarla`
			: `${title}: ver el par de páginas o volver a capturarlo`,
	// NEH-388: beside the capture button, the record captured or retaken last on this screen.
	lv_retake_last: (single: boolean): string =>
		single ? 'Volver a capturar la última imagen' : 'Volver a capturar el último par',
	// That record was changed on another screen between the capture and Confirm.
	lv_retake_last_changed: (single: boolean): string =>
		single
			? 'Captua no hizo la captura: la última imagen se modificó en otra pantalla.'
			: 'Captua no hizo la captura: el último par de páginas se modificó en otra pantalla.',
	// NEH-351: the capture screen opened with no volume.
	lv_setup_no_volume: 'Para capturar imágenes, primero elige un volumen.',
	// NEH-389: a turn left a camera 180° from the default of its page.
	lv_upside_down:
		'Una imagen al revés suele indicar que las páginas de las dos cámaras están intercambiadas. Revisa qué página fotografía cada cámara.',
	// NEH-335: a capture refused while a lens reads AF. `side` is the page a
	// camera takes ('left' is the right camera, as lv_camera_in_sentence).
	lv_af_title: (both: boolean): string =>
		both ? 'Los dos lentes están en AF' : 'Un lente está en AF',
	lv_af_body: (side: 'left' | 'right' | 'both' | 'single'): string =>
		side === 'both'
			? 'Las dos cámaras marcan AF. Con los lentes en AF, las cámaras pueden enfocar algo distinto de la página.'
			: `${side === 'left' ? 'La cámara derecha' : side === 'right' ? 'La cámara izquierda' : 'La cámara'} marca AF. Con el lente en AF, la cámara puede enfocar algo distinto de la página.`,
	lv_af_fix: (both: boolean): string =>
		both
			? 'Pon los dos lentes en MF o presiona "Reenfocar" para volver a ajustar el enfoque.'
			: 'Pon el lente en MF o presiona "Reenfocar" para volver a ajustar el enfoque.',
	lv_af_capture_anyway: 'Capturar de todos modos',
	lv_err_lens_af: (side: 'left' | 'right' | 'both' | 'single'): string =>
		`Captua no hizo la captura: ${side === 'left' ? 'la cámara derecha marca' : side === 'right' ? 'la cámara izquierda marca' : side === 'both' ? 'las dos cámaras marcan' : 'la cámara marca'} AF`,
	// NEH-462: a capture refused while a camera's recorded alignment needs
	// adjusting. `side` is the page a camera takes, as in lv_af_body.
	lv_align_title: (both: boolean): string =>
		both ? 'Hay que ajustar las dos cámaras' : 'Hay que ajustar una cámara',
	lv_align_body: (side: 'left' | 'right' | 'both' | 'single'): string =>
		side === 'both'
			? 'La alineación de las dos cámaras, registrada con la tarjeta de alineación, está por fuera de los límites.'
			: `La alineación de ${side === 'left' ? 'la cámara derecha' : side === 'right' ? 'la cámara izquierda' : 'la cámara'}, registrada con la tarjeta de alineación, está por fuera de los límites.`,
	lv_align_fix: (both: boolean): string =>
		both
			? 'Ajusta las dos cámaras y vuelve a fotografiar con cada una la tarjeta de alineación.'
			: 'Ajusta la cámara y vuelve a fotografiar con ella la tarjeta de alineación.',
	lv_align_admin: 'Como administrador, puedes capturar de todos modos.',
	lv_align_ask_admin: 'Mientras tanto, solo un administrador puede capturar.',
	lv_err_alignment: (side: 'left' | 'right' | 'both' | 'single'): string =>
		`Captua no hizo la captura: hay que ajustar ${side === 'left' ? 'la cámara derecha' : side === 'right' ? 'la cámara izquierda' : side === 'both' ? 'las dos cámaras' : 'la cámara'}`,
	lv_err_alignment_admin_only:
		'Captua no hizo la captura: solo un administrador puede capturar mientras haya que ajustar la alineación de una cámara.',
	// NEH-302: a camera's focal length changed during the volume. `camera`
	// names a camera ('left' and 'right' are cameras here, not pages), and
	// the values are millimetres as the EXIF gave them.
	fl_title: 'Revisa el zoom',
	fl_pair: (leftCamera: number, rightCamera: number): string =>
		`Las dos cámaras fotografiaron el último par de páginas con distancias focales distintas: la cámara izquierda a ${formatDecimal(leftCamera, 'es', 2)} mm y la derecha a ${formatDecimal(rightCamera, 'es', 2)} mm.`,
	fl_volume: (camera: 'left' | 'right' | 'single', start: number, now: number): string =>
		`${camera === 'left' ? 'La cámara izquierda' : camera === 'right' ? 'La cámara derecha' : 'La cámara'} tiene una distancia focal de ${formatDecimal(now, 'es', 2)} mm. Al comienzo del volumen tenía ${formatDecimal(start, 'es', 2)} mm.`,
	fl_fix: (camera: 'left' | 'right' | 'single' | 'both'): string =>
		`${camera === 'both' ? 'Revisa el anillo de zoom en el lente de cada cámara' : `Revisa el anillo de zoom en el lente de ${camera === 'left' ? 'la cámara izquierda' : camera === 'right' ? 'la cámara derecha' : 'la cámara'}`}. Si cambiaste el zoom a propósito, puedes continuar.`,
	fl_continue: 'Continuar de todos modos',
	fl_dismiss_failed: 'Captua no pudo registrar que viste este aviso. Vuelve a intentarlo.',
	fl_needed: 'Antes de capturar, lee el aviso sobre las cámaras y ciérralo.',
	// NEH-302: a picture markedly less sharp than the earlier pictures of the
	// same camera in the volume. `camera` names a camera, as in fl_volume.
	fl_sharp_title: 'Revisa el enfoque',
	fl_sharp: (camera: 'left' | 'right' | 'single'): string =>
		`La última foto de ${camera === 'left' ? 'la cámara izquierda' : camera === 'right' ? 'la cámara derecha' : 'la cámara'} quedó menos nítida que las fotos anteriores de esa cámara en este volumen. Revisa el anillo de enfoque de su lente y comprueba que no se haya movido nada. Luego vuelve a capturar.`,
	// NEH-520: a page that reaches the edge of its photo. `camera` names a
	// camera, as in fl_volume; `edges` are the photo's.
	fl_edge_title: 'Revisa el encuadre',
	fl_edge: (camera: 'left' | 'right' | 'single', edges: PageEdge[]): string =>
		`La página llega hasta ${edgesInSentenceEs(edges)} de la última foto de ${camera === 'left' ? 'la cámara izquierda' : camera === 'right' ? 'la cámara derecha' : 'la cámara'}, así que una parte puede haber quedado por fuera. Mueve el volumen o ajusta la cámara hasta que se vea el fondo entre la página y el borde de la foto. Luego vuelve a capturar.`,
	// NEH-339: the focus check of a DSLR unit, opened with "Reenfocar" or
	// by itself at the start of a session or after a break.
	focus_refocus: 'Reenfocar',
	focus_title: 'Revisar el enfoque',
	focus_step: (n: number, total: number) => `Paso ${n} de ${total}`,
	focus_af_title: 'Pon los lentes en AF',
	focus_camera_left: 'Cámara derecha · par/verso',
	focus_camera_right: 'Cámara izquierda · impar/recto',
	focus_mode_auto: 'AF',
	focus_mode_manual: 'MF',
	focus_mode_unknown: 'Sin lectura',
	focus_test_title: 'Capturas de prueba',
	focus_take: 'Hacer capturas de prueba',
	focus_take_again: 'Repetir las capturas',
	focus_taking: (s: number) => `Haciendo las capturas de prueba… ${s} s`,
	// The detail is dash_camera_capture_not_connected, in lowercase; a 504 has the focus_no_focus_ list instead.
	focus_test_failed: (detail?: string) =>
		detail
			? `No se pudo hacer la captura de prueba: ${detail}`
			: 'No se pudo hacer la captura de prueba',
	focus_test_empty: 'Todavía no hay captura de prueba',
	focus_mf_title: 'Pon los lentes en MF',
	focus_mf_warning: (side: 'left' | 'right' | 'both') =>
		side === 'both'
			? 'Las dos cámaras todavía marcan AF. Pon los dos lentes en MF antes de continuar.'
			: `La cámara ${side === 'left' ? 'derecha' : 'izquierda'} todavía marca AF. Pon su lente en MF antes de continuar.`,
	focus_mf_required: 'Para continuar, las dos cámaras tienen que marcar MF.',
	focus_next: 'Siguiente',
	focus_back: 'Atrás',
	focus_skip: 'Omitir',
	focus_continue: 'Continuar',
	focus_af_step_light:
		'Abre el libro en un par de páginas con texto, ponlo debajo de las cámaras y asegúrate de que haya suficiente luz sobre las páginas. No uses una página en blanco: la cámara no podría enfocarla.',
	focus_af_step_switch:
		'En un costado de cada lente hay un interruptor marcado AF / MF: córrelo a AF.',
	focus_af_step_tick: 'Cuando Captua lea AF en una cámara, lo indica aquí, junto a esa cámara.',
	focus_test_step_hold:
		'Sostén la página plana y quieta debajo de las cámaras, como cuando capturas.',
	focus_test_step_take:
		'Presiona la tecla de captura o "Hacer capturas de prueba". Cada cámara enfoca y luego hace la captura; esto puede tardar hasta 20 segundos.',
	focus_test_step_zoom: 'Acerca las dos capturas y revisa que el texto de la página se vea nítido.',
	focus_test_step_again: 'Si el texto no se ve nítido, repite las capturas.',
	focus_test_not_saved: 'Captua no guarda estas capturas.',
	// A camera on AF that found no focus (HTTP 504): a lead, four checks and a closing line.
	focus_no_focus_lead: 'La cámara no pudo enfocar y no hizo la captura. Revisa que:',
	focus_no_focus_cap: 'el lente no tenga la tapa puesta',
	focus_no_focus_light: 'haya suficiente luz sobre la página',
	focus_no_focus_glass: 'la página esté plana y quieta',
	focus_no_focus_page: 'haya una página con texto debajo de la cámara',
	focus_no_focus_again: 'Luego repite las capturas.',
	focus_focal: (mm: number) => `${formatDecimal(mm, 'es', 2)} mm`,
	focus_focal_mismatch: (left: number, right: number) =>
		`Las dos cámaras tienen distinto zoom (izquierda ${formatDecimal(right, 'es', 2)} mm, derecha ${formatDecimal(left, 'es', 2)} mm). Gira el anillo de zoom de uno de los lentes hasta que las dos cifras coincidan y repite las capturas.`,
	focus_steps_show: 'Ver los pasos',
	focus_steps_hide: 'Ocultar los pasos',
	focus_mf_step_switch: 'Vuelve a correr el interruptor de cada lente a MF.',
	focus_mf_step_ring:
		'No toques el anillo de enfoque: si lo giras, se pierde el enfoque que acabas de ajustar.',
	focus_mf_step_tick: 'Cuando Captua lea MF en una cámara, lo indica aquí, junto a esa cámara.',
	focus_continue_anyway: 'Continuar de todos modos',
	// NEH-339: the camera check, opened from the capture screen with
	// "Revisar cámaras". Side is the page a camera takes.
	camcheck_open: 'Revisar cámaras',
	camcheck_title: 'Revisión de cámaras',
	camcheck_back: 'Volver a la pantalla de captura',
	camcheck_left_page: 'Cámara derecha · par/verso',
	camcheck_right_page: 'Cámara izquierda · impar/recto',
	camcheck_chip_aria: (side: 'left' | 'right') =>
		`${side === 'left' ? 'Cámara derecha · par/verso' : 'Cámara izquierda · impar/recto'}: ver detalles`,
	camcheck_not_reachable: 'sin conexión',
	camcheck_not_answering: 'no responde',
	camcheck_no_capture: 'Todavía no hay captura de prueba',
	camcheck_taking: 'Haciendo la captura de prueba…',
	// The detail is dash_camera_capture_not_connected or _timeout, in lowercase.
	camcheck_test_failed: (detail?: string) =>
		detail
			? `Captua no pudo hacer la captura de prueba: ${detail}`
			: 'Captua no pudo hacer la captura de prueba',
	camcheck_frame_unreachable: 'Captua no pudo comunicarse con esta cámara.',
	camcheck_unreachable_title: (side: 'left' | 'right') =>
		`Captua no pudo comunicarse con la cámara ${side === 'left' ? 'derecha' : 'izquierda'}.`,
	camcheck_unreachable_body:
		'Revisa que la cámara esté encendida y que el cable USB esté conectado. Luego repite las capturas de prueba.',
	camcheck_devices_failed: 'Captua no pudo leer la lista de cámaras.',
	camcheck_idle: 'Haz capturas de prueba para revisar el zoom y el enfoque.',
	camcheck_zoom: 'Zoom',
	camcheck_zoom_both: 'Zoom · las dos cámaras',
	camcheck_zoom_each: 'Zoom · cada cámara',
	camcheck_zoom_in: (who: 'both' | 'left' | 'right') =>
		who === 'both' ? 'Acercar' : `Acercar, cámara ${who === 'left' ? 'derecha' : 'izquierda'}`,
	camcheck_zoom_out: (who: 'both' | 'left' | 'right') =>
		who === 'both' ? 'Alejar' : `Alejar, cámara ${who === 'left' ? 'derecha' : 'izquierda'}`,
	// After the step shown: the last step, from the cameras' zoom_steps.
	camcheck_zoom_of: (last: number) => `de ${last}`,
	camcheck_adjust_separately: 'Ajustar por separado',
	camcheck_adjust_together: 'Ajustar juntas',
	camcheck_match: 'Igualar',
	camcheck_zoom_first:
		'Primero haz capturas de prueba: Captua puede ajustar el zoom cuando cada cámara haya hecho una.',
	// The detail is the backend's, in English.
	camcheck_zoom_failed: (side: 'left' | 'right', detail?: string) => {
		const camera = `la cámara ${side === 'left' ? 'derecha' : 'izquierda'}`;
		return detail
			? `Captua no pudo ajustar el zoom de ${camera}: ${detail}`
			: `Captua no pudo ajustar el zoom de ${camera}.`;
	},
	camcheck_stale: 'Se cambió el zoom después de estas capturas. Repite las capturas de prueba.',
	camcheck_focal_hint:
		'Captua lee la distancia focal de cada cámara en las capturas de prueba. Para cambiarla, gira el anillo de zoom del lente.',
	camcheck_focal_read: 'Captua leyó estas distancias en las capturas de prueba.',
	camcheck_focal_value: (mm: number) => formatDecimal(mm, 'es', 2),
	camcheck_mm: 'mm',
	camcheck_focal_differ_title: 'Las dos cámaras tienen distinta distancia focal.',
	camcheck_focal_differ_body:
		'Gira el anillo de zoom de uno de los lentes hasta que las dos cifras coincidan. Luego repite las capturas de prueba.',
	camcheck_focus: 'Enfoque',
	camcheck_focus_hint:
		'Presiona "1:1" en una captura para verla en tamaño real. El texto debe verse nítido.',
	camcheck_full_size_aria: (side: 'left' | 'right') =>
		`${side === 'left' ? 'Cámara derecha · par/verso' : 'Cámara izquierda · impar/recto'}: tamaño real (1:1)`,
	camcheck_discarded: 'Captua no guarda las capturas de prueba en el volumen.',
	// NEH-389: what a correct pair looks like, beside the two test captures.
	camcheck_right_page_hint:
		'La imagen marcada impar/recto debe mostrar la página que queda a la derecha en el volumen abierto.',
	camcheck_take: 'Hacer capturas de prueba',
	camcheck_viewer_title: 'Capturas de prueba en tamaño real',
	camcheck_viewer_hint:
		'Arrastra una captura para mover las dos. Revisa que el texto se vea nítido en las dos páginas.',
	camcheck_details_title: 'Cámaras',
	camcheck_details_camera: (side: 'left' | 'right'): string =>
		side === 'left' ? 'Cámara derecha · par/verso' : 'Cámara izquierda · impar/recto',
	camcheck_connection: 'Conexión',
	camcheck_connected: 'Conectada',
	camcheck_cannot_reach: 'Captua no puede comunicarse con la cámara',
	camcheck_model: 'Modelo',
	// The camera details' exposure rows (NEH-346): a value that is not the
	// unit's choice, or that Captua could not set, is marked.
	camcheck_exposure_differs: 'no coincide con lo elegido para el equipo',
	camcheck_exposure_unconfirmed: 'no se pudo fijar',
	camcheck_exposure_not_set: 'Captua todavía no puede fijar la exposición en este tipo de cámara.',
	camcheck_turn_aria: (side: 'left' | 'right') =>
		`Girar la captura de la página ${side === 'left' ? 'par/verso' : 'impar/recto'} 90° en el sentido de las manecillas del reloj`,
	camcheck_turn_title: 'Girar 90° en el sentido de las manecillas del reloj',
	// ── The alignment card (NEH-462) ──────────────────────────────────────────
	// "Revisar la alineación con la tarjeta" in the camera check (no record),
	// and the alignment step (an administrator's, recorded). The gutter is
	// "pliegue central" and the card's gutter side "lado del pliegue", as
	// printed on the card.
	align_check_open: 'Revisar la alineación con la tarjeta',
	align_step_open: 'Registrar la alineación de las cámaras',
	align_intro:
		'Pon la tarjeta de cada cámara plana sobre la página que esa cámara fotografía, con el lado del pliegue contra el pliegue central y el extremo delantero contra la pared que bordea el vidrio por el lado más cercano a ti. Después, fotografía cada tarjeta con su cámara.',
	align_check_note:
		'Captua no registra el resultado de esta revisión, así que lo que está registrado para las cámaras no cambia.',
	align_step_note:
		'Captua registra la lectura de cada cámara. Mientras haya que ajustar una cámara, Captua solo permite capturar a un administrador.',
	align_print: 'Imprimir la tarjeta',
	align_print_left: 'Tarjeta de la cámara izquierda',
	align_print_right: 'Tarjeta de la cámara derecha',
	align_print_letter: 'Carta',
	align_print_a4: 'A4',
	align_print_hint:
		'Imprímela al 100 % y comprueba con una regla que la línea de 200 mm mida 200 mm.',
	align_take: 'Fotografiar la tarjeta',
	align_taking: 'Captua está fotografiando la tarjeta y leyéndola…',
	align_band: (band: 'good' | 'acceptable' | 'adjust'): string =>
		band === 'good' ? 'Bien' : band === 'acceptable' ? 'Aceptable' : 'Ajustar',
	align_not_read: (why: string): string =>
		why === 'one_marker'
			? 'Captua leyó solo uno de los cuadros de la tarjeta y necesita al menos dos. Revisa si hay reflejos o sombras sobre la tarjeta.'
			: why === 'wrong_card'
				? 'Esta es la tarjeta de la otra cámara. Cámbiala por la tarjeta de esta cámara.'
				: why === 'unreadable'
					? 'Captua no pudo leer la foto. Vuelve a fotografiar la tarjeta.'
					: why === 'inconsistent'
						? 'Captua no pudo interpretar la tarjeta en la foto. Revisa que la tarjeta esté plana y que nada tape sus cuadros, y vuelve a fotografiarla.'
						: 'Captua no encontró la tarjeta en la foto. Revisa que esté dentro de la foto, enfocada, con luz pareja y sin reflejos.',
	align_too_small:
		'La tarjeta ocupa una parte demasiado pequeña de la foto para que la lectura sea confiable. Acerca la cámara a la página o usa más zoom.',
	align_marker_unread:
		'Algunos cuadros de la tarjeta están en la foto, pero Captua no pudo leerlos. Revisa si tienen reflejos o sombras, o si algo los tapa.',
	align_focal_assumed:
		'Los datos de la foto no incluyen la distancia focal, así que Captua supuso una: las cifras calculadas pueden tener un error del 20 % o más.',
	align_details: 'Detalles',
	align_d_aim: 'Hacia dónde apunta la cámara (positivo: hacia el fondo)',
	align_d_yaw: 'Giro sobre el tornillo',
	align_d_position: 'Posición a lo largo del pliegue central',
	align_d_mm: (mm: number): string =>
		`${formatDecimal(mm, 'es', 1, 1)} mm (${formatDecimal(mm / 25.4, 'es', 2, 2)} in)`,
	align_d_rotation: 'Giro de la foto',
	align_d_tilt_gutter: 'Inclinación respecto al lado del pliegue',
	align_d_degrees: (deg: number): string => `${formatDecimal(deg, 'es', 2, 2)}°`,
	align_d_gutter: 'Lado del pliegue (positivo: dentro de la foto)',
	align_d_gutter_value: (middle: number, front: number, back: number): string =>
		`${formatDecimal(middle, 'es', 1, 1)} mm (${formatDecimal(middle / 25.4, 'es', 2, 2)} in); extremo delantero: ${formatDecimal(front, 'es', 1, 1)} mm (${formatDecimal(front / 25.4, 'es', 2, 2)} in); extremo trasero: ${formatDecimal(back, 'es', 1, 1)} mm (${formatDecimal(back / 25.4, 'es', 2, 2)} in)`,
	align_d_dpi: 'Resolución en la tarjeta',
	align_d_dpi_value: (along: number, across: number): string =>
		`${formatDecimal(along, 'es', 0)} DPI a lo largo del pliegue central y ${formatDecimal(across, 'es', 0)} DPI en sentido perpendicular`,
	align_d_fill: 'Parte de la foto que ocupa la tarjeta',
	align_d_percent: (pct: number): string => `${formatDecimal(pct, 'es', 0)} %`,
	align_d_markers: 'Cuadros leídos',
	align_d_markers_value: (n: number, of: number): string => `${n} de ${of}`,
	align_recorded: (date: string, by: string): string => `Registrada el ${date} por ${by}.`,
	align_not_recorded: 'Todavía no está registrada.',
	align_stale: 'Está registrada para otro par de cámaras. Vuelve a fotografiar la tarjeta.',
	align_stale_card:
		'Está registrada con una versión anterior de la tarjeta. Imprime las tarjetas actuales y vuelve a fotografiar la tarjeta.',
	align_failed:
		'Captua no pudo fotografiar la tarjeta. Revisa que la cámara esté encendida y conectada, y vuelve a intentarlo.',
	align_unavailable:
		'En este equipo, Captua no puede leer la tarjeta de alineación porque falta una parte del software. Avisa a quien instaló Captua en este equipo.',
	align_role_unknown:
		'Captua no sabe qué página fotografía esta cámara. Indica la página de cada cámara y vuelve a intentarlo.',
	align_done: 'Listo',
	align_overlay_alt: (camera: string): string =>
		`La foto que tomó ${camera}, con el contorno de la tarjeta en verde, el lado del pliegue en rojo y el extremo delantero en azul`,
	// The live alignment view: one camera at a time, read from its preview
	// while the person turns and slides it; a photograph confirms. The aim is
	// where the camera points along the gutter. A camera in align_live_next is
	// the camera itself, not its role.
	align_live_title: 'Alinear las cámaras',
	align_live_unchecked: 'Sin revisar',
	align_live_badge: 'En vivo',
	align_live_photo_badge: 'Foto',
	align_live_aim_title: 'Hacia dónde apunta la cámara',
	align_aim_ok: 'La cámara apunta al centro de la página',
	align_aim_figure: (mm: number): string =>
		Math.abs(mm) < 0.05
			? '0 mm'
			: `${formatDecimal(Math.abs(mm), 'es', 1)} mm ${mm > 0 ? 'más lejos de ti' : 'hacia ti'}`,
	// The figure and the advice are worded from the front of the scanner,
	// where the person stands: toward the front is toward you, toward the
	// back away from you. The drawing and the meter keep front and back.
	align_aim: (mm: number, direction: 'toward_front' | 'toward_back'): string =>
		`Apunta la cámara ${formatDecimal(mm, 'es', 1)} mm (${formatDecimal(mm / 25.4, 'es', 2)} in) ${direction === 'toward_front' ? 'más hacia ti' : 'más lejos de ti'}: deslízala o gírala sobre el tornillo.`,
	align_live_turn: (direction: 'toward_front' | 'toward_back'): string =>
		`Gira la cámara sobre el tornillo para que apunte ${direction === 'toward_front' ? 'más hacia ti' : 'más lejos de ti'}.`,
	align_live_front: 'frente',
	align_live_back: 'fondo',
	align_live_centered: 'centrada',
	align_live_gutter_title: 'Pliegue central',
	align_live_gutter_inside: (mm: number): string =>
		`La foto incluye ${formatDecimal(mm, 'es', 1, 1)} mm (${formatDecimal(mm / 25.4, 'es', 2, 2)} in) de la página de enfrente`,
	align_live_gutter_outside: (mm: number): string =>
		`A la foto le faltan ${formatDecimal(mm, 'es', 1, 1)} mm (${formatDecimal(mm / 25.4, 'es', 2, 2)} in) de esta página`,
	align_live_fixed_title: 'Dependen del escáner',
	align_live_fixed: (tilt: number, rotation: number): string =>
		`Inclinación ${formatDecimal(tilt, 'es', 1, 1)}° · giro de la foto ${formatDecimal(rotation, 'es', 1, 1)}°`,
	align_live_status: 'Captua lee la tarjeta en vivo mientras mueves la cámara.',
	align_live_status_good: 'Aprieta el tornillo sin mover la cámara y fotografía la tarjeta.',
	align_live_uncalibrated:
		'Fotografía la tarjeta una vez. Hasta entonces, las cifras en vivo son aproximadas.',
	align_live_starting: 'Captua está iniciando la lectura en vivo…',
	align_live_paused: 'La lectura en vivo está en pausa.',
	align_live_resume: 'Reanudar',
	align_live_photo_done: (recorded: boolean): string =>
		recorded ? 'Tarjeta fotografiada y lectura registrada.' : 'Tarjeta fotografiada.',
	align_live_back_to_live: 'Volver a la lectura en vivo',
	align_live_next: (camera: 'left' | 'right'): string =>
		`Siguiente: la cámara ${camera === 'left' ? 'izquierda' : 'derecha'}`,
	align_live_print_open: 'Imprimir las tarjetas',
	align_live_close: 'Cerrar',
	// ── "¿Qué cámara es cuál?" (NEH-343) ──────────────────────────────────────
	camwhich_open: 'Cambiar la página de cada cámara',
	camwhich_ask_title: '¿Cuál de las dos imágenes es la página impar/recto?',
	camwhich_identity_title: 'Captua no puede identificar una de las cámaras',
	camwhich_identity_body:
		'Avisa al administrador: tiene que configurar esta cámara para que Captua la pueda identificar. Mientras tanto, nadie puede capturar en este equipo.',
	// NEH-363: asignarle el identificador a una cámara CHDK desde "¿Qué cámara es cuál?"; cómo se identifica una cámara gphoto2.
	camwhich_identity_body_admin:
		'Captua distingue las cámaras por un identificador que escribe en la tarjeta de memoria de cada una, y una de ellas no lo tiene. Presiona "Asignarle un identificador a la cámara" para que Captua lo escriba. Después, Captua te preguntará qué página fotografía cada cámara.',
	camwhich_identity_assign: 'Asignarle un identificador a la cámara',
	camwhich_identity_assigning:
		'Captua está escribiendo el identificador en la tarjeta de la cámara…',
	camwhich_identity_err_failed:
		'Captua no pudo escribir el identificador en la tarjeta de la cámara. Revisa que la cámara esté encendida y conectada, y vuelve a intentarlo.',
	camwhich_identity_body_admin_none:
		'Captua no puede asignarle un identificador a la cámara desde esta pantalla. Puede ser que ya lea su número de serie, que cada página ya tenga una cámara asignada o que la cámara no aparezca en la lista. Revisa que solo estén conectadas las dos cámaras de este equipo y luego presiona "Reconectar cámaras". Mientras tanto, nadie puede capturar en este equipo.',
	camwhich_identity_err_conflict:
		'Captua no pudo escribir el identificador porque otra cámara ya tiene ese identificador o ya está asignada a la misma página. Presiona "Reconectar cámaras" y vuelve a intentarlo.',
	camwhich_identity_body_serial:
		'Captua identifica estas cámaras por su número de serie y no pudo leer el de una de ellas. Apaga y vuelve a encender esa cámara, revisa que el cable USB esté bien conectado y luego presiona "Reconectar cámaras". Mientras tanto, nadie puede capturar en este equipo.',
	camwhich_one_title: 'Captua necesita las dos cámaras conectadas',
	camwhich_one_body:
		'Revisa que las dos cámaras estén encendidas y que los cables USB estén conectados. Luego presiona "Reconectar cámaras".',
	camwhich_check_again: 'Reconectar cámaras',
	camwhich_rescanning: 'Captua está reconectando las cámaras…',
	camwhich_rescan_failed: 'Captua no pudo reconectar las cámaras.',
	camwhich_leave: 'Salir de la pantalla de captura',
	camwhich_loading: 'Captua está leyendo la lista de cámaras…',
	camwhich_lead_unconfirmed: 'Captua no sabe qué página fotografía cada cámara.',
	camwhich_lead_conflict: 'Captua tiene las dos cámaras registradas para la misma página.',
	camwhich_lead_pair_changed:
		'Estas no son las dos cámaras que se confirmaron la última vez en este equipo.',
	camwhich_lead_port:
		'Una cámara está conectada a un puerto USB distinto del que usaba cuando se confirmó su página. Revisa que cada imagen corresponda a la página que indica su etiqueta.',
	camwhich_how:
		'Presiona la imagen de la página impar/recto. Si una imagen está de lado o al revés, gírala.',
	camwhich_needed: 'Captua necesita esta respuesta antes de que puedas capturar.',
	camwhich_camera: (n: number) => `Cámara ${n}`,
	camwhich_pick_aria: (n: number) => `La cámara ${n} fotografía la página impar/recto`,
	camwhich_turn_aria: (n: number) =>
		`Girar la imagen de la cámara ${n} 90° en el sentido de las manecillas del reloj`,
	camwhich_guess: (side: 'left' | 'right') =>
		`Captua cree que es la página ${side === 'left' ? 'par/verso' : 'impar/recto'}`,
	camwhich_frame_busy: 'Pidiéndole una imagen a la cámara…',
	camwhich_frame_failed: 'Captua no pudo obtener una imagen de esta cámara.',
	camwhich_refresh: 'Actualizar',
	camwhich_confirm: 'Confirmar',
	camwhich_err_not_connected:
		'Captua no pudo guardar la respuesta porque una cámara ya no estaba conectada. Revisa que las dos cámaras estén conectadas y vuelve a presionar la imagen de la página impar/recto.',
	camwhich_err_identity:
		'Captua no pudo guardar la respuesta porque no puede identificar una de las cámaras. Un administrador tiene que configurar esa cámara para que Captua la pueda identificar.',
	camwhich_err_unavailable:
		'Captua no pudo guardar qué página fotografía cada cámara. Vuelve a intentarlo en un momento.',
	camwhich_err_failed: 'Captua no pudo guardar qué página fotografía cada cámara.',
	tb_go_to_review: 'Revisar',
	tb_go_to_review_title: 'Volver a la revisión de este volumen',
	tb_breadcrumb_nav: 'Proyecto y volumen en curso',
	tb_back: 'Volver',
	tb_current_user: 'Usuario actual',
	lvm_retake: 'Volver a capturar',
	lvm_retake_confirm:
		'¿Volver a capturar este registro? Captua guardará las imágenes actuales como versiones anteriores.',
	lvm_retaking: 'Capturando imagen de reemplazo…',
	// The retake modal opens on the thumbnails; these switch to full size and back (0.3.1).
	lvm_full_size: 'Ver en tamaño completo',
	lvm_thumbnails: 'Ver miniaturas',
	// `message` is a sentence of its own, with or without a final period.
	lvm_retake_error: (message: string) =>
		`No se pudo volver a capturar el registro. ${message.endsWith('.') ? message : `${message}.`} Se conservaron las imágenes originales.`,
	// A retake from the window refused because the record was retaken on another screen (NEH-406).
	lvm_retake_changed: (single: boolean): string =>
		single
			? 'Captua no hizo la captura: esta imagen se modificó en otra pantalla. Aquí la ves como quedó.'
			: 'Captua no hizo la captura: este par de páginas se modificó en otra pantalla. Aquí lo ves como quedó.',
	// The format of the file saved for each image, and its name (NEH-74).
	lvm_saved_format: (ext: string, raw: boolean): string => (raw ? `RAW · ${ext}` : ext),
	lvm_saved_file: (filename: string): string => `Se guardó como ${filename}`
};
