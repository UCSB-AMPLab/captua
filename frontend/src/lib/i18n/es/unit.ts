// Spanish message catalogue, part `unit`: the unit's mode, version, time zone
// and kind of camera, the testing space and account, the USB copy of a testing
// volume, and connecting to Fisqua. es.ts assembles the parts in order, and
// `en/unit.ts` is typed against this part.
//
// Version: 0.5.2

import { formatCount } from '../../format-count';
import { formatDecimal } from '../../format-number';

export const unit = {
	// ── The unit's mode and projects setting (NEH-311, NEH-313) ─────────────
	// The three mode labels are shared with Fisqua.
	unit_mode_offline: 'Solo en el escáner',
	unit_mode_backup: 'Solo copia externa',
	unit_mode_fisqua: 'Fisqua',
	unit_section_title: 'Este equipo',
	unit_section_desc:
		'Aquí están el modo, la versión de Captua, la zona horaria y el tipo de cámara de este equipo.',
	unit_mode_card_desc:
		'Define qué envía Captua fuera de este equipo y de dónde vienen los volúmenes. Cambiar el modo no mueve ningún volumen ni registro.',
	// ── Este equipo: versión, zona horaria, tipo de cámara (NEH-347) ───────
	this_unit_version: 'Versión de Captua',
	this_unit_version_unknown: 'No disponible',
	this_unit_tz_label: 'Zona horaria',
	this_unit_tz_desc:
		'Captua usa esta zona horaria para las fechas y horas de la pantalla del propio equipo. La zona se conserva cuando se actualiza Captua.',
	this_unit_tz_unknown: 'No disponible',
	this_unit_tz_save: 'Guardar la zona horaria',
	this_unit_tz_saved: 'Zona horaria guardada.',
	this_unit_tz_err_unknown: 'Captua no reconoce esa zona horaria. Elige una de la lista.',
	this_unit_tz_err_unavailable:
		'Este equipo tiene una versión de Captua que no permite cambiar la zona horaria. Actualiza Captua y vuelve a intentarlo.',
	this_unit_tz_err_failed: 'No se pudo cambiar la zona horaria. Vuelve a intentarlo.',
	this_unit_camera_kind: 'Tipo de cámara',
	this_unit_camera_kind_unknown: 'No disponible',
	this_unit_camera_kind_link: 'Cámbialo en Configuración › Cámaras',
	unit_mode_legend: 'Modo',
	unit_mode_offline_desc:
		'Captua guarda las imágenes y el catálogo solo en este equipo. Los volúmenes se crean aquí.',
	unit_mode_backup_desc:
		'Captua guarda una copia externa de las imágenes y del catálogo. Los volúmenes se crean en este equipo.',
	unit_mode_fisqua_desc:
		'Los volúmenes vienen de la cola de Fisqua. Por el enlace con Fisqua, Captua envía los volúmenes a revisión, consulta en qué estado están y recibe los resultados de la revisión. Los operarios no pueden crear volúmenes; un administrador sí, y Captua deja constancia de cada cambio.',
	unit_current: 'Modo actual',
	unit_mode_set_by: (name: string, date: string) => `Lo eligió ${name} el ${date}.`,
	unit_mode_set_by_unit: (date: string) =>
		`Captua lo eligió al arrancar el equipo por primera vez, el ${date}.`,
	unit_mode_set_before:
		'Se eligió con una versión de Captua anterior a la 0.4.0, que no dejaba constancia de quién lo elegía ni de cuándo.',
	unit_projects_title: 'Proyectos',
	unit_projects_desc:
		'Disponible únicamente en el modo "Solo en el escáner". Si no usas proyectos, todos los volúmenes se muestran en una sola lista.',
	unit_projects_toggle: 'Usar proyectos',
	unit_try_again: 'Reintentar',
	unit_leave_fisqua_title: 'Salir del modo Fisqua',
	unit_leave_fisqua_body:
		'Captua conserva en el equipo los envíos a revisión pendientes para Fisqua, y los envía si un administrador vuelve a poner el equipo en modo Fisqua. No se borra nada.',
	unit_leave_fisqua_confirm: (label: string) => `Cambiar a "${label}"`,
	unit_refused_title: (target: string, current: string) =>
		`No se pudo cambiar el equipo al modo ${target}. Sigue en el modo ${current}.`,
	// One line per problem of a refused switch (the 409 of PUT /system/unit).
	unit_problem_offsite_not_configured:
		'La copia externa de las imágenes no está configurada en este equipo. Se configura al instalar el equipo.',
	unit_problem_catalogue_dump_not_configured:
		'La copia externa del catálogo no está configurada o no tiene clave de cifrado. Se configura al instalar el equipo.',
	unit_problem_fisqua_not_configured:
		'El enlace con Fisqua no está configurado en este equipo. Se configura al instalar el equipo.',
	unit_problem_fisqua_unreachable:
		'Captua no pudo comunicarse con Fisqua. Revisa la conexión del equipo e intenta de nuevo.',
	unit_problem_offsite_held:
		'Mientras la copia externa esté en pausa en este equipo, Captua no puede enviar nada a Fisqua.',
	unit_problem_mode_changed:
		'Alguien más cambió la configuración del equipo mientras tanto. Captua volvió a cargarla: revisa el modo e intenta de nuevo.',
	unit_problem_other: 'Captua no pudo cambiar el modo por un motivo que no reconoce.',
	// Leaving "Solo en el escáner" with volumes Captua keeps on the unit (NEH-320).
	unit_problem_kept_volumes_decision:
		'Captua guarda solo en este equipo los volúmenes creados en el modo "Solo en el escáner". Elige si Captua los incluye o los sigue guardando aquí.',
	unit_kept_title: 'Volúmenes que Captua guarda solo en este equipo',
	unit_kept_body: (label: string) =>
		`Captua guarda solo en este equipo estos volúmenes, creados en el modo "Solo en el escáner". Elige si Captua los incluye en el modo "${label}" o los sigue guardando aquí.`,
	unit_kept_catalogue:
		'Si eliges seguir guardándolos aquí, Captua copia sus registros con el catálogo y guarda sus imágenes solo en este equipo.',
	unit_kept_files: (n: number) => (n === 1 ? '1 archivo' : `${formatCount(n, 'es')} archivos`),
	unit_kept_include: 'Incluirlos',
	unit_kept_keep: 'Seguir guardándolos aquí',
	unit_err_save: 'Captua no pudo guardar el modo del equipo. Intenta de nuevo.',
	unit_err_load: 'Captua no pudo leer el modo del equipo.',
	// Volúmenes: every volume in one list while projects are hidden.
	nav_volumes: 'Volúmenes',
	vols_count: (n: number) => (n === 1 ? '1 volumen' : `${formatCount(n, 'es')} volúmenes`),
	vols_search_label: 'Buscar',
	vols_search_placeholder: 'Título, raíz o código de referencia',
	vols_stage_label: 'Etapa',
	vols_stage_all: 'Todas las etapas',
	vols_col_stem: 'Raíz',
	vols_empty: 'No hay volúmenes en este equipo.',
	vols_load_error: 'Captua no pudo cargar los volúmenes.',
	vol_back_to_volumes: 'Volver a Volúmenes',
	// The volume form in Fisqua mode.
	pd_field_stem_fisqua: 'RAÍZ (CÓDIGO DE REFERENCIA DE FISQUA)',
	pd_fisqua_admin_note:
		'El equipo está en modo Fisqua, así que los volúmenes suelen venir de la cola de Fisqua. La raíz tiene que ser un código de referencia que exista en Fisqua: Captua lo comprueba al guardar y deja constancia del cambio.',
	pd_fisqua_codes_readonly:
		'El equipo está en modo Fisqua: la raíz viene de Fisqua y solo un administrador puede cambiarla.',
	pd_err_unknown_reference_code: (code: string) =>
		`Fisqua no tiene ninguna descripción con el código ${code}. Revisa el código en Fisqua.`,
	pd_err_stem_required_fisqua:
		'En modo Fisqua, la raíz de un volumen es su código de referencia en Fisqua, así que no puede quedar vacía.',
	pd_fisqua_unreachable_title: 'Captua no pudo comunicarse con Fisqua para comprobar el código',
	pd_fisqua_no_lookup_title:
		'El Fisqua conectado a este equipo no permite comprobar códigos de referencia',
	pd_fisqua_list_instead:
		'Por ahora no se puede guardar el volumen. En su lugar, puedes exportar de Fisqua una lista de digitalización e importarla en Cola.',
	pd_err_volumes_from_fisqua:
		'En modo Fisqua, los volúmenes vienen de la cola de Fisqua. Solo un administrador puede crear un volumen o cambiar su raíz o su código de referencia.',
	// The new-volume form's search of Fisqua's descriptions (NEH-321).
	pd_search_list_label: 'Descripciones de Fisqua',
	pd_search_searching: 'Captua está buscando en Fisqua…',
	pd_search_none: 'Fisqua no tiene ninguna descripción que coincida con lo que escribiste.',
	pd_search_count: (n: number) =>
		n === 1 ? '1 descripción' : `${formatCount(n, 'es')} descripciones`,
	pd_search_unavailable:
		'Captua no puede buscar en Fisqua en este momento. De todos modos, puedes escribir el código de referencia completo.',
	pd_stem_search_help:
		'Escribe al menos 3 caracteres del código de referencia o del título y elige la descripción de Fisqua que corresponda.',
	// Fisqua's description levels (ISAD(G)), with Fisqua's own Spanish labels.
	pd_level_fonds: 'Fondo',
	pd_level_subfonds: 'Subfondo',
	pd_level_series: 'Serie',
	pd_level_subseries: 'Subserie',
	pd_level_file: 'Unidad documental compuesta',
	pd_level_item: 'Unidad documental simple',
	pd_level_collection: 'Colección',
	pd_level_section: 'Sección',
	pd_level_volume: 'Volumen',
	// Cola.
	queue_unit_mode: (label: string) => `Modo del equipo: ${label}`,
	queue_fisqua_volumes_line:
		'Los volúmenes vienen de la cola de Fisqua. Para agregar un volumen, pide que lo incluyan en la cola de Fisqua.',
	queue_import_err_volumes_from_fisqua:
		'En modo Fisqua, solo un administrador puede importar una lista: los volúmenes vienen de la cola de Fisqua.',

	// ── Settings → Testing: the testing space (NEH-391) ──
	config_section_testing: 'Pruebas',
	testing_desc:
		'El espacio de pruebas es una cuenta compartida para practicar y hacer ensayos. Sus proyectos y volúmenes se quedan en este equipo y nunca se envían a Fisqua ni a la copia externa. Los volúmenes de pruebas se eliminan cuando vence el plazo que defines aquí.',
	testing_state_label: 'Estado',
	testing_state_on: 'Activado',
	testing_state_off: 'Desactivado',
	testing_account_label: 'Cuenta de pruebas',
	testing_account_none: 'Todavía no hay una cuenta de pruebas',
	testing_counts: (projects: number, volumes: number): string =>
		`${formatCount(projects, 'es')} ${projects === 1 ? 'proyecto' : 'proyectos'} y ${formatCount(volumes, 'es')} ${volumes === 1 ? 'volumen' : 'volúmenes'} de pruebas`,
	testing_username_label: 'Usuario',
	testing_password_label: 'Contraseña',
	testing_expiry_label:
		'Días sin capturas nuevas antes de que Captua elimine un volumen de pruebas',
	testing_expiry_hint: 'Un número entero de 1 a 365.',
	testing_switch_on: 'Activar',
	testing_switch_off: 'Desactivar',
	testing_off_confirm_text:
		'La cuenta de pruebas ya no podrá iniciar sesión y se cerrarán todas las sesiones abiertas con ella. Sus proyectos y volúmenes se conservan hasta que venza el plazo.',
	testing_off_confirm: 'Desactivar el espacio de pruebas',
	testing_term_save: 'Guardar plazo',
	testing_new_username_label: 'Usuario nuevo',
	testing_rename: 'Cambiar nombre de usuario',
	testing_new_password_label: 'Contraseña nueva',
	testing_password_set: 'Guardar contraseña nueva',
	testing_password_signout:
		'Al cambiar la contraseña, se cierra la sesión de quienes estén usando la cuenta de pruebas.',
	testing_saved: 'Se guardó el cambio.',
	testing_err_username: 'Escribe un nombre de usuario de 1 a 150 caracteres.',
	testing_err_password_empty: 'Escribe una contraseña.',
	testing_err_days: 'Escribe un número entero de días de 1 a 365.',
	testing_err_account_required:
		'Escribe un nombre de usuario y una contraseña para crear la cuenta de pruebas.',
	testing_err_space_off: 'El espacio de pruebas está desactivado. Actívalo primero.',
	testing_err_username_taken: 'Ese nombre de usuario ya está en uso. Elige otro.',
	testing_err_account_exists: 'La cuenta de pruebas ya existe.',
	testing_err_no_account: 'Todavía no hay una cuenta de pruebas.',
	testing_err_password_invalid:
		'Esa contraseña tiene caracteres que no se pueden guardar. Elige otra.',
	testing_err_generic: 'No se pudo guardar el cambio. Intenta de nuevo.',
	testing_err_load:
		'Captua no pudo cargar el espacio de pruebas. Recarga la página para intentar de nuevo.',

	// ── The testing account's own screens (NEH-391) ──
	testing_expires_on: (date: string): string => `Captua eliminará este volumen el ${date}.`,
	testing_expires_due:
		'Captua eliminará este volumen en la próxima limpieza, en menos de una hora.',
	testing_err_reserve:
		'No queda suficiente espacio libre para capturar en los volúmenes de pruebas: lo que queda se reserva para el trabajo real.',
	testing_err_project_directory_taken:
		'Ya hay un proyecto con este nombre o con uno que solo cambia en mayúsculas, tildes o signos de puntuación. Elige otro nombre.',
	testing_err_project_name_invalid:
		'Ese nombre no se puede usar. Elige uno más corto, con al menos una letra o un número.',
	testing_err_volume_codes:
		'Con la cuenta de pruebas no se pueden asignar la raíz ni el código de referencia de un volumen.',
	testing_err_not_found:
		'Esto no está en el espacio de pruebas o ya no existe. Captua elimina los volúmenes de pruebas cuando vence su plazo.',
	testing_err_other: 'Captua no pudo hacerlo. Intenta de nuevo.',
	testing_err_project_not_empty:
		'Este proyecto todavía tiene volúmenes. Muévelos o elimínalos primero y después elimina el proyecto.',
	testing_err_project_files_held:
		'Captua todavía guarda en este proyecto archivos que pertenecen a otros registros. Avisa al administrador: tiene que mover esos registros.',
	testing_err_project_storage:
		'En este momento Captua no puede leer uno de los discos donde guarda los archivos de pruebas. Avisa al administrador: tiene que revisar el disco.',
	testing_err_volume_busy:
		'Captua no pudo eliminar el volumen: está ocupado o Captua no puede leer sus archivos. Intenta de nuevo más tarde.',
	testing_delete_volume_confirm:
		'Captua va a eliminar este volumen, con sus registros y sus imágenes. Esta acción no se puede deshacer.',
	testing_download_pictures: 'Descargar imágenes',
	testing_cameras_not_set_up:
		'Las cámaras todavía no están configuradas, así que no se puede capturar. Avisa al administrador: tiene que configurarlas.',
	testing_overview_title: 'Espacio de pruebas',
	testing_overview_body:
		'Aquí puedes practicar: crea proyectos y volúmenes, captura en ellos y descarga las imágenes. Todo se queda en este equipo, y Captua elimina cada volumen de pruebas cuando se cumple un número fijo de días desde su última captura.',
	testing_overview_go: 'Ir a Proyectos',
	testing_reserve_label: 'Espacio libre reservado para el trabajo real, en GB',
	testing_reserve_hint:
		'Un número entero de 1 a 10000. Cuando el espacio libre baja de esa cifra, no se puede capturar en los volúmenes de pruebas.',
	testing_reserve_free: (gb: number): string => `Libre ahora: ${formatDecimal(gb, 'es', 1)} GB`,
	testing_reserve_free_unknown: 'Captua no pudo leer el espacio libre.',
	testing_reserve_save: 'Guardar reserva',
	testing_err_reserve_value: 'Escribe un número entero de GB de 1 a 10000.',
	testing_clear: 'Vaciar el espacio de pruebas',
	testing_clear_confirm_text:
		'Captua va a eliminar ahora mismo todos los proyectos y volúmenes de pruebas, con sus imágenes. La cuenta de pruebas y esta configuración se conservan. Esta acción no se puede deshacer.',
	testing_clear_confirm: 'Vaciar ahora',
	testing_cleared: (projects: number, volumes: number): string =>
		`Captua eliminó ${formatCount(projects, 'es')} ${projects === 1 ? 'proyecto' : 'proyectos'} y ${formatCount(volumes, 'es')} ${volumes === 1 ? 'volumen' : 'volúmenes'}.`,
	testing_cleared_skipped: (n: number): string =>
		n === 1
			? `Captua no eliminó ${formatCount(n, 'es')} volumen porque se estaba capturando en él.`
			: `Captua no eliminó ${formatCount(n, 'es')} volúmenes porque se estaba capturando en ellos.`,
	testing_format_jpeg: 'Solo JPEG',
	testing_format_raw: 'RAW y JPEG',
	testing_format_note:
		'Los archivos RAW pesan mucho más, así que el espacio del equipo se llena más rápido.',
	testing_format_applies: 'El cambio solo se aplica a las capturas que se hagan después.',
	testing_format_current: (format: string): string => `Formato de captura: ${format}`,
	testing_err_capture_format_unavailable: 'Las cámaras de este equipo no ofrecen este formato.',
	testing_err_clear: 'Captua no pudo vaciar el espacio de pruebas. Intenta de nuevo.',
	testing_err_purge_running:
		'En este momento Captua está eliminando los volúmenes de pruebas cuyo plazo venció. Intenta de nuevo en unos minutos.',

	// ── Copy a testing volume's pictures to a USB drive (NEH-391) ──
	testing_usb_copy: 'Copiar a una memoria USB',
	testing_usb_start: 'Copiar',
	testing_usb_loading: 'Buscando memorias USB…',
	testing_usb_refresh: 'Actualizar',
	testing_usb_none:
		'No hay ninguna memoria USB conectada. Conecta una con formato FAT32 o exFAT y presiona "Actualizar".',
	testing_usb_list_label: 'Memorias USB',
	testing_usb_drive: (name: string, size: string, fileSystem: string): string =>
		`${name}, ${size}, ${fileSystem}`,
	testing_usb_err_list:
		'Captua no pudo buscar las memorias USB. Presiona "Actualizar" para volver a intentarlo.',
	testing_usb_starting: 'Iniciando la copia…',
	testing_usb_files: (done: number, total: number): string =>
		`${formatCount(done, 'es')} de ${formatCount(total, 'es')} archivos copiados`,
	testing_usb_bytes: (done: string, total: string): string => `${done} de ${total}`,
	testing_usb_progress_label: 'Avance de la copia',
	testing_usb_close_note: 'Captua sigue copiando aunque cierres esta ventana.',
	testing_usb_done: (folder: string): string =>
		`Captua copió las imágenes en la carpeta ${folder} de la memoria USB.`,
	testing_usb_safe: 'Ya puedes sacar la memoria USB.',
	testing_usb_err_not_eligible:
		'Captua no puede copiar a esta memoria. Tiene que ser una memoria USB con formato FAT32 o exFAT. Presiona "Actualizar" y elige de nuevo.',
	testing_usb_err_copy_busy:
		'Captua ya está copiando a una memoria USB. Espera a que termine esa copia y vuelve a intentarlo.',
	testing_usb_err_mount:
		'Captua no pudo abrir la memoria USB. Sácala, vuelve a conectarla y presiona "Actualizar".',
	testing_usb_err_full:
		'La memoria USB no tiene espacio libre suficiente para estas imágenes. Usa una con más espacio.',
	testing_usb_err_write:
		'Captua no pudo escribir en la memoria USB. Revísala y vuelve a intentarlo.',
	testing_usb_err_name:
		'Uno de los archivos de imagen tiene un nombre que no se puede usar en este tipo de memoria. Un administrador tiene que revisar ese archivo.',
	testing_usb_err_unmount:
		'Captua copió las imágenes, pero no pudo desmontar la memoria USB. No la saques: un administrador tiene que desmontarla.',
	testing_usb_err_volume_empty: 'Este volumen no tiene imágenes para copiar.',
	testing_usb_err_real_volume: 'Captua solo copia a una memoria USB los volúmenes de pruebas.',
	testing_usb_err_volume_busy:
		'Captua está haciendo otra operación con este volumen. Espera un momento y vuelve a intentarlo.',
	testing_usb_err_read:
		'Captua no pudo leer una de las imágenes guardadas en el equipo. Un administrador tiene que revisarla.',
	testing_usb_err_exists:
		'La memoria USB ya tiene una carpeta con el nombre que Captua iba a usar. Espera un minuto y vuelve a intentarlo.',
	testing_usb_skipped: (n: number): string =>
		`${n === 1 ? 'No se pudo copiar 1 imagen' : `No se pudieron copiar ${formatCount(n, 'es')} imágenes`}. Un administrador tiene que averiguar por qué.`,
	testing_usb_status_unreachable:
		'Captua no puede consultar el avance de la copia en este momento, pero es posible que siga copiando. No saques la memoria USB.',
	testing_usb_err_lost:
		'Captua perdió el rastro de esta copia. No saques la memoria USB: un administrador tiene que desmontarla.',

	// ── Connect to Fisqua: linking the unit to a workspace by a code (NEH-345) ──
	fisqua_link_title: 'Vincular con Fisqua',
	fisqua_link_desc:
		'Vincula este equipo con un espacio de trabajo de Fisqua. Un administrador de ese espacio de trabajo aprueba el código en la página "Escáner" de Fisqua.',
	fisqua_link_restart_warning:
		'Cuando vincules el equipo, habrá un reinicio de Captua, y el reinicio tarda alrededor de un minuto. No lo vincules durante una captura.',
	fisqua_link_name_label: 'Nombre del equipo',
	fisqua_link_name_hint: 'Por ejemplo, el del archivo o el de la sala. Hasta 64 caracteres.',
	fisqua_link_name_invalid: 'Escribe un nombre de 1 a 64 caracteres.',
	fisqua_link_start: 'Obtener un código',
	fisqua_link_requesting: 'Captua le está pidiendo un código a Fisqua…',
	fisqua_link_code_label: 'Código',
	fisqua_link_device_label: 'Identificador del dispositivo',
	fisqua_link_expires: (s: number) => `Vence en ${s} s`,
	fisqua_link_waiting: 'Esperando la aprobación en Fisqua…',
	fisqua_link_lapsed: 'El código venció.',
	fisqua_link_new_code: 'Obtener un código nuevo',
	fisqua_link_applying: 'Código aprobado. Captua está vinculando este equipo…',
	fisqua_link_restarting:
		'Equipo vinculado. Hay un reinicio de Captua en curso; el reinicio tarda alrededor de un minuto.',
	fisqua_link_restart_manual: 'Equipo vinculado. Reinicia el equipo para terminar.',
	fisqua_link_restart_btn: 'Reiniciar el equipo',
	fisqua_link_linked: (tenant: string, staging: boolean) =>
		`Equipo vinculado con ${tenant}${staging ? ' (servicio de pruebas de Fisqua)' : ''}.`,
	fisqua_link_current: (tenant: string) => `Este equipo está vinculado con ${tenant}.`,
	fisqua_link_mode_hint:
		'El equipo no está en el modo "Fisqua". Mientras no cambies a ese modo, Captua no se comunica con Fisqua: no le envía volúmenes ni recibe los resultados de la revisión.',
	fisqua_link_switch_mode: 'Cambiar al modo Fisqua',
	fisqua_link_busy: (s: number) => `Fisqua está ocupado. Captua lo vuelve a intentar en ${s} s.`,
	fisqua_link_retry: (s: number) => `Captua lo vuelve a intentar en ${s} s.`,
	fisqua_link_network: 'Captua no pudo comunicarse con Fisqua. Revisa la conexión del equipo.',
	fisqua_link_cannot_pair:
		'Esta instalación de Fisqua no permite vincular equipos con un código. Pregúntale a quien instaló el equipo.',
	fisqua_link_lost:
		'Fisqua envió los datos de la vinculación, pero no llegaron a este equipo. Obtén un código nuevo y vuelve a aprobarlo.',
	fisqua_link_unknown: 'Fisqua no reconoce este código. Obtén un código nuevo.',
	fisqua_link_wrong_env: 'La respuesta llegó de otro servicio de Fisqua. Captua no cambió nada.',
	fisqua_link_other_workspace: (tenant: string | null) =>
		tenant
			? `Este equipo ya está vinculado con ${tenant} y solo se puede volver a vincular con ese espacio de trabajo. Para pasarlo a otro, pregúntale a quien instaló el equipo.`
			: 'Este equipo ya está vinculado con un espacio de trabajo y solo se puede volver a vincular con ese mismo. Para pasarlo a otro, pregúntale a quien instaló el equipo.',
	fisqua_link_bad_payload:
		'Captua no pudo leer la respuesta de Fisqua y no cambió nada. Obtén un código nuevo.',
	fisqua_link_failed: 'Captua no pudo guardar los datos de la vinculación y no cambió nada.',
	fisqua_link_unverified:
		'Captua guardó los datos de la vinculación, pero no pudo comprobarlos. Reinicia el equipo y vuelve a revisar esta sección.',
	fisqua_link_overridden:
		'Un ajuste del archivo .env del equipo tiene prioridad sobre la vinculación. Pregúntale a quien instaló el equipo.',
	fisqua_link_not_eligible:
		'Se puede vincular un equipo que esté en el modo "Fisqua", o en el modo "Solo en el escáner" si todavía no está vinculado.',
	fisqua_link_held: 'La copia externa está en pausa en este equipo. Vincúlalo cuando se reanude.',
	fisqua_link_rclone_missing:
		'A este equipo le falta el programa que sube los archivos a la copia externa, así que no se puede vincular con un código. Pregúntale a quien instaló el equipo.',
	fisqua_link_busy_capturing: 'Hay una captura en curso. Vincula el equipo cuando termine.',
	fisqua_link_device_id_invalid:
		'El identificador de este dispositivo no es válido. Pregúntale a quien instaló el equipo.',
	fisqua_link_script_too_old:
		'La instalación de este equipo es demasiado antigua para vincularlo con un código. Actualiza Captua o pregúntale a quien instaló el equipo.',
	fisqua_link_script_missing:
		'A este equipo le falta el programa que guarda los datos de la vinculación. Actualiza Captua o pregúntale a quien instaló el equipo.',
	fisqua_link_finishing_uploads:
		'Código aprobado. Antes de vincular el equipo, Captua está terminando una subida. Puede tardar unos minutos.',
	fisqua_link_uploads_still_running:
		'La subida en curso no terminó y Captua no cambió nada. Las subidas quedan en pausa hasta que reinicies el equipo. Después, obtén un código nuevo.',
	fisqua_link_restart_required:
		'Reinicia el equipo antes de obtener un código nuevo. Puede que Captua haya guardado los datos de la vinculación, que solo tienen efecto después de reiniciar el equipo.',
	fisqua_link_last_outcome: (text: string) => `Último intento: ${text}`,
	fisqua_link_offsite_job_running:
		'Captua está liberando espacio en la tarjeta o restaurando archivos en ella. Vincula el equipo cuando termine.',
	fisqua_link_offsite_save_running:
		'Captua está guardando la configuración de la copia externa. Vincula el equipo cuando termine.',
	fisqua_link_finishing_offsite_jobs:
		'Código aprobado. Antes de vincular el equipo, Captua está terminando de liberar espacio en la tarjeta o de restaurar archivos en ella. Puede tardar unos minutos.',
	fisqua_link_offsite_jobs_still_running:
		'Después de diez minutos, Captua todavía estaba liberando espacio en la tarjeta o restaurando archivos en ella, así que no cambió nada. Obtén un código nuevo cuando termine.',
	fisqua_link_prepare_failed:
		'Captua no pudo preparar los datos de la vinculación y no cambió nada. Obtén un código nuevo.',
	fisqua_link_shutting_down:
		'Captua no cambió nada: la aprobación llegó durante el apagado. Obtén un código nuevo cuando Captua vuelva a estar en marcha.',
	fisqua_link_cancel_failed: 'Captua no pudo cancelar el código. Intenta de nuevo.',
	fisqua_link_generic: 'Captua no pudo vincular el equipo por un motivo que no reconoce.',
	fisqua_link_err_read:
		'Captua no pudo comprobar si el equipo está vinculado. Lo vuelve a intentar cada pocos segundos.'
};
