// Spanish message catalogue, part `projects`: users, the project list, project
// detail with its volumes, the volume workspace, sending for review and the
// capture manifest for Fisqua. es.ts assembles the parts in order, and
// `en/projects.ts` is typed against this part.
//
// Version: 0.5.0

import { formatCount } from '../../format-count';

export const projects = {
	// ── Users ────────────────────────────────────────────────────────────────
	users_title: 'Gestión de Usuarios',
	users_subtitle: 'Control de acceso y roles del personal',
	users_new: 'Nuevo Usuario',
	users_search_placeholder: 'Buscar usuario…',
	users_filter_role: 'Rol',
	users_status_active: 'Activo',
	users_status_inactive: 'Inactivo',
	users_loading: 'Cargando usuarios…',
	users_err_load: 'Error al cargar usuarios',
	users_empty_filtered: 'Sin resultados para los filtros aplicados',
	users_empty: 'No hay usuarios aún',
	users_col_registered: 'Registrado',
	// The account's last successful sign-in (NEH-226).
	users_col_last_sign_in: 'Último inicio de sesión',
	users_never_signed_in: 'Nunca',
	// La captura rápida, que se activa por administrador u operario (NEH-354).
	users_col_quick_scan: 'Captura rápida',
	users_quick_scan_only_not_operator: 'Esta persona dejará de ser operario en Fisqua.',
	users_quick_scan_for: (name: string) => `Captura rápida para ${name}`,
	users_err_quick_scan: 'No se pudo cambiar el acceso de este usuario a la captura rápida.',
	users_modal_edit_title: 'Editar usuario',
	users_modal_create_title: 'Crear nuevo usuario',
	users_modal_edit_subtitle: 'Modifica los datos del usuario',
	users_modal_create_subtitle: 'Agregar usuario al sistema',
	users_field_username: 'Nombre de usuario',
	users_ph_username: 'Ej: maria.garcia',
	users_ph_email: 'Ej: maria@archivo.org',
	users_ph_password: 'Escribe la contraseña',
	users_ph_confirm: 'Repite la contraseña',
	users_field_account_status: 'Estado de la cuenta',
	users_field_assign_role: 'Asignar rol',
	users_create_btn: 'Crear usuario',
	users_err_create: 'Error al crear usuario',
	users_err_save: 'Error al guardar',
	users_val_username_required: 'El nombre de usuario es obligatorio.',
	users_val_password_required: 'La contraseña es obligatoria.',
	users_val_password_mismatch: 'Las contraseñas no coinciden.',
	users_val_email_format: 'Formato de correo no válido',
	users_delete_title: '¿Eliminar usuario?',
	// Fragment before the <strong>{username}</strong>; " ({email})" follows only
	// when the account has an email address, and the "?" comes last.
	users_delete_confirm_pre: '¿Estás seguro que quieres eliminar a ',
	users_delete_btn: 'Sí, eliminar',
	// Las fotos de captura rápida sin recoger de la persona (NEH-354), contadas en el diálogo de eliminar.
	users_delete_quick_scan: (pictures: number, sessions: number): string =>
		pictures === 1
			? 'Esta persona tiene en el equipo 1 foto sin recoger, de 1 captura rápida. Si eliminas la cuenta, Captua no la borra: sigue en el equipo, y puedes verla en Configuración › Almacenamiento hasta que Captua la borre o la borres tú.'
			: `Esta persona tiene en el equipo ${formatCount(pictures, 'es')} fotos sin recoger, de ${sessions === 1 ? '1 captura rápida' : `${formatCount(sessions, 'es')} capturas rápidas`}. Si eliminas la cuenta, Captua no las borra: siguen en el equipo, y puedes verlas en Configuración › Almacenamiento hasta que Captua las borre o las borres tú.`,
	// Refusals of the edit, create and delete forms (NEH-451), by the backend's code.
	users_err_delete: 'Captua no pudo eliminar al usuario. Intenta de nuevo.',
	users_err_exists: 'Ya existe un usuario con ese nombre de usuario o ese correo.',
	users_err_own_role: 'No puedes cambiar tu propio rol. Otro administrador sí puede.',
	users_err_own_deactivation: 'No puedes desactivar tu propia cuenta. Otro administrador sí puede.',
	users_err_own_deletion: 'No puedes eliminar tu propia cuenta. Otro administrador sí puede.',
	users_err_last_admin:
		'Este es el último administrador activo. Antes de eliminarlo, haz administrador a otro usuario.',
	users_err_testing_account: 'Esta es la cuenta de pruebas. Se cambia en Configuración › Pruebas.',
	users_own_account_note:
		'Esta es tu cuenta. Otro administrador puede cambiarle el rol y el estado.',
	// Set password (NEH-395): an administrator gives another user a new password.
	users_password_action: 'Asignar contraseña',
	users_password_title: (name: string) => `Contraseña nueva para ${name}`,
	users_password_new_label: 'Contraseña nueva',
	users_password_repeat_label: 'Confirmar contraseña nueva',
	users_password_signout_note: 'Al guardar, Captua cierra todas las sesiones de esta persona.',
	users_password_done: (name: string) =>
		`${name} ya tiene una contraseña nueva. Captua cerró todas las sesiones de esta persona.`,
	users_password_err_user_not_found: 'Este usuario ya no existe. Vuelve a cargar la lista.',
	users_password_err_testing_account:
		'Esta es la cuenta de pruebas. Su contraseña se asigna en Configuración › Pruebas.',
	users_password_err_own_account:
		'Esta es tu cuenta. Para cambiar tu contraseña, abre el menú de tu cuenta y elige Cambiar contraseña. Vas a necesitar la contraseña actual.',
	users_password_err_not_permitted:
		'Solo un administrador puede asignarle una contraseña a otra persona.',
	users_password_err_invalid: 'Captua no aceptó esta contraseña. Prueba con otra.',
	users_password_err_generic: 'No se pudo guardar la contraseña. Intenta de nuevo.',
	// Change password (NEH-395): the signed-in user changes their own, from the account menu.
	account_password_action: 'Cambiar contraseña',
	account_password_title: 'Cambiar tu contraseña',
	account_password_current_label: 'Contraseña actual',
	account_password_new_label: 'Contraseña nueva',
	account_password_repeat_label: 'Confirmar contraseña nueva',
	account_password_signout_note:
		'Al guardar, Captua cierra todas tus sesiones, incluida la que estás usando.',
	account_password_val_current_required: 'Escribe tu contraseña actual.',
	account_password_done_title: 'Ya tienes una contraseña nueva',
	account_password_done:
		'Captua cerró todas tus sesiones. Vuelve a iniciar sesión con la contraseña nueva.',
	account_password_err_wrong_current: 'La contraseña actual no es correcta.',
	account_password_err_testing_account:
		'La contraseña de la cuenta de pruebas la asigna un administrador, en Configuración › Pruebas.',
	account_password_err_invalid: 'Captua no aceptó esta contraseña. Prueba con otra.',
	account_password_err_generic: 'No se pudo cambiar tu contraseña. Intenta de nuevo.',

	// ── Projects (list) ──────────────────────────────────────────────────────
	proj_title: 'Gestión de Proyectos',
	proj_subtitle: 'Fondos, series, secciones',
	proj_new: 'Nuevo proyecto',
	proj_search_placeholder: 'Buscar por nombre, código…',
	proj_loading: 'Cargando proyectos…',
	proj_empty_search: 'Sin resultados para tu búsqueda',
	proj_empty: 'No hay proyectos aún',
	proj_create_first: 'Crear primer proyecto',
	proj_col_project: 'Proyecto',
	proj_col_reference: 'Referencia',
	proj_col_start_date: 'Fecha Inicio',
	proj_modal_edit_title: 'Editar Proyecto',
	proj_field_name: 'NOMBRE DEL PROYECTO',
	proj_ph_name: 'Ej: Fondo Colonial 2024',
	proj_field_description: 'DESCRIPCIÓN',
	proj_ph_description: 'Breve descripción del contenido',
	proj_field_fonds: 'FONDO',
	proj_ph_fonds: 'Ej: Archivo Anexo: Grupo I',
	proj_field_series: 'SERIE / SECCIÓN',
	proj_ph_series: 'Ej: Aduanas',
	proj_field_refcode: 'SIGNATURA ARCHIVÍSTICA',
	proj_ph_refcode: 'Ej: CO.AGN.SAA-I.1.1.1',
	proj_create_btn: 'Crear proyecto',
	proj_err_create: (msg: string) => `No se pudo crear el proyecto: ${msg}`,
	proj_err_delete: (msg: string) => `No se pudo eliminar el proyecto: ${msg}`,
	// The sentence after proj_err_delete's colon, for each coded refusal of a delete.
	// A part whose count is 0 is left out; the caller never passes 0 for both.
	proj_err_delete_not_empty: (volumes: number, records: number) => {
		const vols = volumes === 1 ? '1 volumen' : `${formatCount(volumes, 'es')} volúmenes`;
		const recs = records === 1 ? '1 registro' : `${formatCount(records, 'es')} registros`;
		if (volumes > 0 && records > 0)
			return `todavía tiene ${vols} y ${recs}. Muévelos o elimínalos primero.`;
		const count = volumes > 0 ? volumes : records;
		return `todavía tiene ${volumes > 0 ? vols : recs}. ${count === 1 ? 'Muévelo o elimínalo primero.' : 'Muévelos o elimínalos primero.'}`;
	},
	proj_err_delete_files_held:
		'Captua todavía guarda en este proyecto archivos que pertenecen a otros registros. Mueve primero esos registros.',
	proj_err_delete_manifest_foreign:
		'en su carpeta hay un manifiesto de captura que no es de este proyecto. Sácalo primero de esa carpeta.',
	proj_delete_title: 'Eliminar proyecto',
	proj_checking_contents: 'Verificando contenido…',
	proj_not_empty: 'Este proyecto no está vacío',
	proj_contains_pre: 'Contiene ',
	proj_volumes_count: (n: number) => (n === 1 ? '1 volumen' : `${formatCount(n, 'es')} volúmenes`),
	proj_contains_mid: ' con ',
	proj_images_count: (n: number) => (n === 1 ? '1 imagen' : `${formatCount(n, 'es')} imágenes`),
	proj_delete_warning:
		'Si lo eliminas sin mover, todo el contenido se perderá de forma permanente.',
	proj_move_label: 'MOVER VOLÚMENES A OTRO PROYECTO (OPCIONAL)',
	proj_move_none: '— Eliminar sin mover —',
	proj_move_hint: (n: number) =>
		n === 1
			? 'El volumen se moverá antes de eliminar el proyecto.'
			: `Los ${formatCount(n, 'es')} volúmenes se moverán antes de eliminar el proyecto.`,
	proj_delete_confirm_pre: '¿Estás seguro de que deseas eliminar ',
	proj_deleting_moving: 'Moviendo y eliminando…',
	proj_move_and_delete: 'Mover y eliminar',
	proj_delete_without_moving: 'Eliminar sin mover',

	// ── Project detail (volumes) ───────────────────────────────────
	pd_subtitle: 'Gestión de volúmenes del proyecto',
	pd_new_volume: 'Nuevo volumen',
	pd_back: 'Volver a Proyectos',
	pd_kpi_total_records: 'Total registros',
	pd_members: 'Colaboradores',
	pd_loading: 'Cargando volúmenes…',
	pd_empty_search: 'Sin resultados',
	pd_empty: 'No hay volúmenes aún',
	pd_create_first: 'Crear primer volumen',
	pd_col_volume: 'Volumen',
	pd_col_records: 'Núm. Registros',
	pd_col_date: 'Fecha',
	pd_status_active: 'Activa',
	pd_status_completed: 'Completada',
	pd_modal_edit_title: 'Editar volumen',
	pd_modal_create_title: 'Nuevo volumen',
	pd_modal_project: (name: string) => `Proyecto: ${name}`,
	pd_field_title: 'TÍTULO',
	pd_ph_title: 'Ej: Misiones Religiosas',
	pd_field_refcode: 'SIGNATURA',
	pd_ph_refcode: 'Ej: CO.AGN.SAA-I.1.1.2',
	pd_field_creator: 'NOMBRE DEL CREADOR',
	pd_ph_creator: 'Persona o institución que creó los documentos',
	pd_field_dates: 'FECHAS DE CREACIÓN',
	pd_date_from: 'DESDE',
	pd_date_to: 'HASTA (opcional)',
	pd_ph_date_from: 'Ej: 1987, 1987-04 o 1987-04-15',
	pd_ph_date_to: 'Ej: 1990, 1990-12 o 1990-12-31',
	pd_field_notes: 'NOTAS / DESCRIPCIÓN',
	pd_ph_notes: 'Descripción breve u observaciones…',
	pd_create_btn: 'Crear volumen',
	pd_val_start_date:
		'Fecha de inicio inválida. Acepta año (AAAA), año-mes (AAAA-MM) o fecha completa (AAAA-MM-DD).',
	pd_val_end_date:
		'Fecha de fin inválida. Acepta año (AAAA), año-mes (AAAA-MM) o fecha completa (AAAA-MM-DD).',
	pd_val_date_range: 'La fecha de fin no puede ser anterior a la fecha de inicio.',
	pd_err_create_volume: 'No se pudo guardar el volumen. Intenta de nuevo.',
	pd_err_delete_volume: 'No se pudo eliminar el volumen. Intenta de nuevo.',
	pd_err_delete_has_subvolumes:
		'Este volumen no se puede eliminar porque todavía contiene otros volúmenes.',
	pd_err_move_under_review: (n: number) =>
		n === 1
			? 'Un registro de este volumen está en revisión, así que no se puede mover. Primero retira el volumen con "Retirar de revisión".'
			: `Hay ${formatCount(n, 'es')} registros de este volumen en revisión, así que no se pueden mover. Primero retira el volumen con "Retirar de revisión".`,
	pd_err_delete_not_empty:
		'Este volumen todavía tiene registros. Muévelos a otro volumen antes de eliminarlo.',
	// A records move between a volume Captua keeps on the unit and one it does not (NEH-320).
	pd_err_move_kept_line:
		'Captua guarda solo en este equipo uno de los dos volúmenes y el otro no, así que no puede mover los registros de uno al otro. Elige un volumen de destino que Captua guarde igual que este, o incluye primero en el modo actual el que Captua guarda solo en este equipo.',
	// Refusals of a file change while another process reads the files
	// (volume-refusals.ts).
	vol_err_volume_busy:
		'En el momento en que pediste el cambio, se estaban agregando o quitando registros en este volumen, así que Captua no cambió nada. Intenta de nuevo en un momento.',
	vol_err_files_being_read:
		'Captua está preparando un archivo de este volumen para la copia externa. Intenta de nuevo en un momento.',
	vol_err_files_being_read_project:
		'Captua está preparando un archivo de un volumen de este proyecto para la copia externa. Intenta de nuevo en un momento.',
	vol_err_export_running:
		'Captua está exportando este volumen. Espera a que termine la exportación y vuelve a intentarlo.',
	vol_err_export_in_subtree:
		'Captua está exportando este volumen o uno de los volúmenes que contiene. Espera a que termine la exportación y vuelve a intentarlo.',
	vol_err_export_in_project:
		'Captua está exportando un volumen de este proyecto. Espera a que termine la exportación y vuelve a intentarlo.',
	vol_err_files_changing:
		'Captua está moviendo, renombrando o eliminando archivos de este volumen. Vuelve a intentar la exportación en un momento.',
	vol_err_stored_offsite: (n: number): string =>
		n === 1
			? 'Un registro tiene archivos que ya están guardados en la copia externa como parte de este volumen, así que no se puede mover a otro volumen.'
			: `Hay ${formatCount(n, 'es')} registros con archivos que ya están guardados en la copia externa como parte de este volumen, así que no se pueden mover a otro volumen.`,
	vol_err_move_published: (n: number): string =>
		n === 1
			? 'Fisqua ya publicó un registro de este volumen, así que Captua no puede moverlo a otro volumen. Captua tiene que seguir incluyéndolo cada vez que vuelva a enviar este volumen a Fisqua. Captua no movió ningún registro.'
			: `Fisqua ya publicó ${formatCount(n, 'es')} registros de este volumen, así que Captua no puede moverlos a otro volumen. Captua tiene que seguir incluyéndolos cada vez que vuelva a enviar este volumen a Fisqua. Captua no movió ningún registro.`,
	pd_member_implicit: 'Acceso implícito (no se puede eliminar)',
	pd_member_remove: 'Eliminar colaborador',
	pd_member_add: 'Añadir colaborador',
	pd_member_select: '— Elige un usuario —',
	pd_member_adding: 'Añadiendo…',
	pd_member_add_btn: 'Añadir',
	pd_err_member_add: 'Error al añadir colaborador',
	pd_err_member_remove: 'Error al eliminar colaborador',
	pd_delete_volume_title: 'Eliminar volumen',
	pd_delete_loading: 'Cargando información…',
	pd_col_not_empty: 'Este volumen no está vacío',
	pd_records_count: (n: number) => (n === 1 ? '1 registro' : `${formatCount(n, 'es')} registros`),
	pd_delete_warning: 'Para eliminarlo, primero muévelos a otro volumen.',
	pd_move_label: 'MOVER LOS REGISTROS A',
	pd_move_none: '— Elige un volumen —',
	pd_move_hint_none: 'Elige un volumen de destino para poder eliminar este.',
	pd_move_hint_selected:
		'Los registros se moverán al volumen seleccionado antes de eliminar este volumen.',
	pd_delete_confirm_pre: '¿Estás seguro de que quieres eliminar el volumen ',
	pd_field_stem: 'RAÍZ',
	pd_ph_stem: 'Ej: co-ahrb-aht-003',
	pd_stem_help:
		'El nombre de cada archivo de este volumen empieza con la raíz. Por lo general, es el código de referencia del volumen en Fisqua. No se puede cambiar después de capturar imágenes.',
	pd_stem_locked:
		'Ya se capturaron imágenes de este volumen con esta raíz, así que ya no se puede cambiar.',
	pd_val_stem_required: 'La raíz es obligatoria.',
	pd_val_stem_too_long: (max: number) => `La raíz no puede tener más de ${max} caracteres.`,
	pd_val_stem_pattern:
		'Usa solo minúsculas sin tildes ni eñe (a–z) y números. Puedes separar partes con un guion, pero sin dos guiones seguidos ni guion al comienzo o al final.',
	pd_err_stem_differs_from_reference_code: (externalId: string, stem: string): string =>
		`La raíz tiene que coincidir con el código de referencia del volumen en Fisqua: usa "${externalId}" en lugar de "${stem}".`,
	pd_err_stem_taken: 'Otro volumen ya usa esta raíz.',
	pd_err_stem_fixed:
		'Ya se capturaron imágenes de este volumen, así que ya no se puede cambiar la raíz.',
	pd_no_stem_badge: 'Sin raíz',
	pd_no_stem_title: 'Este volumen no tiene raíz. Asígnale una antes de capturar.',
	pd_delete_stem_reserved:
		'Este volumen no se puede eliminar porque tiene raíz y ya tiene imágenes capturadas. Captua lo conserva para que esa raíz nunca se le asigne a otro volumen.',

	// ── Volume workspace (review) ──────────────────────────────────
	vol_back_to_project: 'Volver al proyecto',
	vol_breadcrumb_nav: 'Navegación',
	vol_open_in_camera: 'Abrir la pantalla de captura para este volumen',
	vol_live_preview: 'Capturar',
	vol_current_user: 'Usuario actual',
	vol_loading_images: 'Cargando imágenes…',
	status_captured_plural: 'Capturados',
	status_rejected_plural: 'Rechazados',
	status_approved_plural: 'Aprobados',
	vol_no_records: 'Sin registros',
	vol_approve: 'Aprobar',
	vol_reject: 'Rechazar',
	vol_mark_error_btn: 'Marcar error',
	vol_add_note: 'Agregar nota',
	vol_reason_done: 'Listo',
	vol_reject_error: 'No se pudo rechazar el registro. Intenta de nuevo.',
	vol_reject_needs_reason: 'Debes seleccionar al menos un error.',
	vol_reject_other_needs_note:
		'Para rechazar por "Otro" hace falta una nota. Usa "Agregar nota" para describir el problema.',
	vol_reject_comment_too_long: (max: number): string =>
		`No se pudo rechazar el registro: Fisqua guarda notas de hasta ${formatCount(max, 'es')} caracteres. Acorta la nota y vuelve a intentarlo.`,
	vol_annotation_note_count: (n: number, max: number): string =>
		`${formatCount(n, 'es')} de ${formatCount(max, 'es')} caracteres`,
	vol_reject_other_note_error:
		'No se pudo rechazar el registro: si eliges "Otro", debes agregar una nota que describa el problema.',
	vol_review_approve_error: 'No se pudo aprobar el registro. Intenta de nuevo.',
	// ── Send for review (NEH-260) ───────────────────────────────────
	vol_handover_send: 'Enviar a revisión',
	vol_handover_send_new: (n: number) =>
		n === 1 ? 'Enviar 1 registro nuevo' : `Enviar ${formatCount(n, 'es')} registros nuevos`,
	vol_handover_take_back: 'Retirar de revisión',
	vol_handover_confirm_title: '¿Enviar el volumen a revisión?',
	vol_handover_confirm_body: (n: number) =>
		n === 1
			? 'El registro capturado quedará en revisión. Mientras lo esté, no podrás moverlo a otro volumen.'
			: `Los ${formatCount(n, 'es')} registros capturados quedarán en revisión. Mientras lo estén, no podrás moverlos a otro volumen.`,
	vol_handover_confirm_keep:
		'Ten el volumen a la mano hasta que se termine de revisar. Si en la revisión se rechaza una imagen, vas a necesitar el volumen para capturarla de nuevo.',
	vol_handover_confirm_undo: (n: number): string =>
		n === 1
			? 'Si te equivocas, puedes retirarlo con "Retirar de revisión".'
			: 'Si te equivocas, puedes retirarlos con "Retirar de revisión".',
	vol_handover_confirm_submit: 'Enviar',
	vol_handover_refused_title: 'No se pudo enviar el volumen',
	vol_handover_refused_body: (n: number) =>
		n === 1
			? 'Hay un registro que todavía no se puede enviar porque le falta la imagen o la que tiene fue rechazada. Vuelve a capturar su imagen y envía el volumen de nuevo.'
			: `Hay ${formatCount(n, 'es')} registros que todavía no se pueden enviar porque les falta la imagen o la que tienen fue rechazada. Vuelve a capturar sus imágenes y envía el volumen de nuevo.`,
	vol_handover_refused_unchanged: 'No se cambió el estado de ningún registro.',
	vol_handover_sent: (n: number) =>
		n === 1
			? 'Se envió 1 registro a revisión.'
			: `Se enviaron ${formatCount(n, 'es')} registros a revisión.`,
	vol_handover_nothing_to_send: 'No había registros capturados para enviar.',
	// After a send (NEH-463): the captured records with no image and no missing
	// side, which promote leaves captured while it sends the others.
	vol_handover_left_without_image: (n: number) =>
		n === 1
			? 'Captua no envió 1 registro porque no tiene imagen. Captura lo que falta o elimina el registro.'
			: `Captua no envió ${formatCount(n, 'es')} registros porque no tienen imagen. Captura lo que falta o elimina esos registros.`,
	vol_handover_send_error: 'No se pudo enviar el volumen a revisión. Intenta de nuevo.',
	vol_takeback_confirm_title: '¿Retirar el volumen de revisión?',
	vol_takeback_confirm_body: (n: number) =>
		n === 1
			? 'El registro en revisión quedará otra vez en estado Capturado y podrás seguir trabajando en él.'
			: `Los ${formatCount(n, 'es')} registros en revisión quedarán otra vez en estado Capturado y podrás seguir trabajando en ellos.`,
	// Approved (a) and rejected (r) records that taking the volume back leaves
	// alone. The component does not call this when a = r = 0.
	vol_takeback_confirm_kept: (a: number, r: number) => {
		if (a > 0 && r > 0) {
			const ap =
				a === 1 ? 'El registro aprobado' : `Los ${formatCount(a, 'es')} registros aprobados`;
			const rp = r === 1 ? 'el rechazado' : `los ${formatCount(r, 'es')} rechazados`;
			return `${ap} y ${rp} se quedan como están, porque ya se revisaron.`;
		}
		const n = a > 0 ? a : r;
		const word = a > 0 ? 'aprobado' : 'rechazado';
		return n === 1
			? `El registro ${word} se queda como está, porque ya se revisó.`
			: `Los ${formatCount(n, 'es')} registros ${word}s se quedan como están, porque ya se revisaron.`;
	},
	vol_takeback_confirm_submit: 'Retirar',
	vol_takeback_done: (n: number) =>
		n === 1
			? 'Se retiró 1 registro de revisión.'
			: `Se retiraron ${formatCount(n, 'es')} registros de revisión.`,
	vol_takeback_nothing: 'No había registros en revisión para retirar.',
	vol_takeback_error: 'No se pudo retirar el volumen de revisión. Intenta de nuevo.',
	vol_review_not_sent_hint:
		'Este registro no está en revisión. Podrás aprobarlo o rechazarlo cuando se envíe a revisión.',
	// Only after a send or take-back that succeeded.
	vol_records_reload_error:
		'El cambio se guardó, pero no se pudo actualizar la lista de registros. Recarga la página para ver el estado actual de los registros.',
	vol_recapture_btn: 'Recapturar imagen',
	vol_annotation_comment_placeholder: 'Agrega un comentario (opcional)…',
	vol_annotation_note_required_placeholder: 'Describe el problema (obligatorio para "Otro")…',
	vol_review_confirm_approve: '¿Confirmas que quieres aprobar esta imagen?',
	vol_review_confirm_reject: '¿Confirmas que quieres rechazar esta imagen?',
	vol_review_confirm_undo_approve: '¿Confirmas que quieres deshacer la aprobación de esta imagen?',
	vol_review_confirm_undo_reject: '¿Confirmas que quieres deshacer el rechazo de esta imagen?',
	vol_pending_recapture: 'Pendiente de recaptura',
	vol_approved_badge: 'Aprobada',
	vol_renumber: 'Renumerar',
	vol_reorder_done: 'Listo',
	vol_reorder: 'Reordenar',
	vol_thumb_size: 'Tamaño de las miniaturas',
	vol_columns_aria: 'Número de columnas',
	vol_filter_by_status: 'Filtrar por estado:',
	vol_clear_filter: '× Limpiar',
	vol_filters_disabled_reorder:
		'Los filtros se desactivan durante el reordenamiento para no alterar la secuencia',
	vol_image_n: (i: number) => `Imagen ${i}`,
	vol_renumber_modal_title: '¿Renumerar los registros?',
	vol_renumber_desc:
		'Captua numerará los registros de este volumen a partir de 1, en el orden en que aparecen ahora, sin cambiar el nombre de ningún archivo.',
	vol_renumbering: 'Renumerando…',
	vol_renumber_error: 'Captua no pudo renumerar los registros de este volumen. Intenta de nuevo.',
	vol_renumber_done: (n: number) =>
		n === 0
			? 'Este volumen no tiene registros para renumerar.'
			: n === 1
				? 'Se renumeró 1 registro.'
				: `Se renumeraron ${formatCount(n, 'es')} registros.`,
	vol_reorder_stale:
		'Mientras reordenabas, se agregaron o se quitaron registros en este volumen, así que Captua no guardó el orden nuevo. Captua volvió a cargar el orden guardado.',
	vol_reorder_error:
		'Captua no pudo guardar el orden nuevo. Captua volvió a cargar el orden guardado.',
	vol_reorder_published:
		'Fisqua ya publicó algunos registros de este volumen, así que Captua no puede cambiar el orden de esos registros entre sí. Los registros nuevos sí pueden ir en cualquier lugar entre ellos. Captua volvió a cargar el orden guardado.',
	vol_delete_record_error_title: 'No se pudo eliminar el registro',
	vol_delete_record_retry: 'Intenta de nuevo en un momento.',
	vol_delete_published:
		'Fisqua ya publicó este registro, así que Captua no puede eliminarlo. Captua tiene que seguir incluyéndolo cada vez que vuelva a enviar el volumen a Fisqua.',
	vol_delete_image_published:
		'Fisqua ya publicó este registro, así que Captua no puede eliminar las imágenes del registro. Para cambiar una imagen, vuelve a capturar el registro. La captura nueva reemplaza la imagen anterior.',
	vol_role_published:
		'Fisqua ya publicó este registro, así que Captua no puede cambiar a qué página corresponde una imagen. Para hacer ese cambio, vuelve a capturar el registro.',
	vol_upload_published:
		'Fisqua ya publicó este registro, así que Captua no puede agregar imágenes al registro. Para agregar o cambiar una imagen, vuelve a capturar el registro.',
	vol_missing_page_published:
		'Fisqua ya publicó este registro, así que Captua no puede marcar como faltante una página del registro. Para cambiar la imagen de una página, vuelve a capturar el registro.',
	vol_prev: 'Anterior',
	vol_next: 'Siguiente',
	vol_left_page_short: 'Cámara derecha · par/verso',
	vol_right_page_short: 'Cámara izquierda · impar/recto',
	vol_left_page: 'Página par/verso',
	vol_right_page: 'Página impar/recto',
	vol_image_alt: (id: number | string) => `Imagen ${id}`,
	vol_record_locked: (statusLabel: string) => `Registro bloqueado (${statusLabel})`,
	vol_status_in_review_lc: 'en revisión',
	vol_status_approved_lc: 'aprobado',
	vol_retake: 'Volver a capturar',
	vol_retake_confirm:
		'¿Volver a capturar este registro desde la pantalla de captura? Captua guardará las imágenes actuales como versiones anteriores.',
	vol_delete_record_confirm: '¿Eliminar permanentemente este registro y todas sus imágenes?',
	// A picture of a page names the camera and the page. Role `right` is the
	// odd/recto page, photographed by the left camera; role `left` is the
	// even/verso page, photographed by the right camera.
	cam_page_odd: 'Cámara izquierda · impar/recto',
	cam_page_even: 'Cámara derecha · par/verso',
	page_term_odd: 'impar/recto',
	page_term_even: 'par/verso',
	badge_cam_left: 'I',
	badge_cam_right: 'D',
	vol_err_blurry: 'Imagen movida',
	vol_err_glare: 'Reflejo/Brillo',
	vol_err_shadows: 'Sombras',
	vol_err_focus: 'Fuera de foco',
	vol_err_exposure: 'Exposición',
	vol_err_debris: 'Impurezas en superficie',
	vol_err_framing: 'Encuadre',
	vol_err_obstruction: 'Obstrucción',
	vol_err_other: 'Otro',
	// One line beneath each reason in "Mark error", saying what it covers.
	vol_err_blurry_gloss:
		'La cámara o la página se movió durante la captura y los trazos se ven arrastrados.',
	vol_err_glare_gloss: 'La luz rebota en la página y no deja ver una parte.',
	vol_err_shadows_gloss: 'Una sombra cae sobre la página y oscurece o tapa una parte.',
	vol_err_focus_gloss:
		'La cámara enfocó por delante o por detrás de la página y por eso el texto no se ve nítido.',
	vol_err_exposure_gloss: 'Toda la imagen está tan oscura o tan clara que no se puede leer.',
	vol_err_debris_gloss:
		'En la imagen se ve polvo, un pelo o suciedad que había en la página o delante del lente.',
	vol_err_framing_gloss:
		'Una parte de la página está por fuera del cuadro o la página está mal ubicada dentro del cuadro.',
	vol_err_obstruction_gloss: 'Un dedo, una pesa u otro objeto tapa parte de la página.',
	vol_err_other_gloss: 'Cualquier otro problema. Descríbelo en la nota.',
	vol_tab_info: 'Información de la imagen',
	vol_tab_edit: 'Controles de previsualización',
	vol_tab_comments: 'Anotaciones',
	vol_no_images: 'Sin imágenes',
	vol_info_format: 'Formato',
	vol_info_dimensions: 'Dimensiones',
	vol_info_size: 'Tamaño',
	vol_info_sequence: 'Secuencia',
	vol_info_file: 'Archivo',
	vol_info_captured: 'Capturada',
	vol_select_record: 'Selecciona un registro',
	vol_rotate: 'Girar',
	vol_rotate_left: 'Izquierda',
	vol_rotate_right: 'Derecha',
	vol_slider_reset: 'Volver a cero',
	vol_brightness: 'Brillo',
	vol_contrast: 'Contraste',
	vol_saturation: 'Saturación',
	vol_no_annotations: 'Sin anotaciones — agrega una nota o marca un error',
	vol_delete_annotation: 'Eliminar anotación',
	vol_annotation_load_error: 'No se pudieron cargar las anotaciones. Intenta de nuevo.',
	vol_annotation_save_error: 'No se pudo guardar la anotación. Intenta de nuevo.',
	vol_annotation_delete_error: 'No se pudo eliminar la anotación. Intenta de nuevo.',
	vol_role_left: 'Imagen de la página par/verso',
	vol_role_right: 'Imagen de la página impar/recto',
	vol_role_overview: 'Vista general',
	vol_empty_volume: 'Sin imágenes en este volumen',
	vol_col_title: 'Título',
	vol_col_images: 'Imágenes',
	vol_col_captures: 'Capturas',
	// When and by whom the record's current images were captured (NEH-224).
	vol_col_captured_at: 'Última captura',
	vol_view_list: 'Vista lista',
	vol_view_spread: 'Vista libro',
	vol_view_spread_aria: 'Vista libro abierto',
	vol_view_grid: 'Vista cuadrícula',
	vol_zoom_in: 'Acercar',
	vol_zoom_out: 'Alejar',
	vol_fit_screen: 'Ajustar pantalla',
	vol_fit_screen_aria: 'Ajustar a pantalla',
	vol_zoom_actual: 'Tamaño real (1:1)',
	vol_zoom_actual_aria: 'Tamaño real (1:1)',
	vol_export_available: 'Exportar BagIt (todos aprobados)',
	vol_export_unavailable: 'Exportar BagIt (requiere todos aprobados)',
	vol_export: 'Exportar BagIt',
	vol_err_export: 'Error al exportar',
	vol_export_generating: 'Generando BagIt…',
	// "Checksum" stays: it is the term BagIt and archival preservation use,
	// and the rest of this catalogue uses it.
	vol_export_copying: 'Copiando imágenes y calculando checksums',
	vol_export_done: 'Exportación completada',
	vol_download_zip: 'Descargar ZIP',
	vol_download_image: 'Descargar imagen',
	// NEH-139: RAW images in the inspection viewers
	raw_preview_hint:
		'El navegador no puede mostrar archivos RAW. Esta es la vista previa JPEG guardada junto al original.',
	raw_thumbnail_hint:
		'El navegador no puede mostrar archivos RAW, y este archivo no tiene vista previa en tamaño completo. Esta es su miniatura, en baja resolución.',
	raw_unviewable_title: 'No se puede mostrar este formato',
	raw_unviewable_body:
		'El navegador no puede mostrar archivos RAW, y este archivo no tiene vista previa.',
	image_original_stored: 'El archivo original está guardado en el equipo.',
	image_file_missing: 'No se encontró el archivo de esta imagen.',
	// NEH-139: non-RAW images the browser cannot display (TIFF) or that fail to load
	image_thumbnail_hint_format: (ext: string) =>
		`El navegador no puede mostrar archivos ${ext}. Esta es la miniatura de este archivo, en baja resolución.`,
	image_thumbnail_hint:
		'No se pudo mostrar este archivo en tamaño completo. Esta es su miniatura, en baja resolución.',
	image_unviewable_title: 'No se puede mostrar esta imagen',
	image_unviewable_body_format: (ext: string) =>
		`El navegador no puede mostrar archivos ${ext}, y la miniatura de este archivo tampoco se pudo mostrar.`,
	image_unviewable_body: 'No se pudo mostrar este archivo ni su miniatura.',
	// NEH-248: an image freed from the card (RecordImageDisplay.svelte)
	freed_title: 'Imagen guardada en la copia externa',
	freed_where:
		'Este archivo está guardado fuera del equipo, en la copia externa, para liberar espacio en la tarjeta de memoria.',
	freed_nothing_lost:
		'No se perdió nada: Captua verificó la copia externa antes de quitar el archivo de la tarjeta.',
	freed_restore_hint:
		'Si necesitas verlo en tamaño completo, un administrador puede restaurar el volumen en la tarjeta.',
	// NEH-380: instead of freed_restore_hint on a unit that cannot restore (`restorable` false).
	freed_no_restore_hint:
		'Este equipo no puede leer la copia externa, así que la imagen en tamaño completo no se puede ver aquí.',
	// NEH-380: the export, or the image ZIP, of a volume with freed files on a unit that cannot restore.
	export_freed_no_restore:
		'Las imágenes de este volumen están solo en la copia externa, que este equipo no puede leer. Por eso, el volumen no se puede exportar desde aquí.',
	freed_thumbnail_note: 'Lo que ves es la miniatura, que Captua conserva en el equipo.',
	// NEH-353: the four sizes a viewer can show, named on the image, and the
	// full-size file of a freed image downloaded again for 24 hours.
	image_level_original: 'Original',
	image_level_temporary: 'Tamaño completo temporal',
	image_level_reduced: 'Vista previa reducida (1.600 px)',
	image_level_thumbnail: 'Miniatura (600 px)',
	image_level_reduced_hint:
		'El archivo en tamaño completo no está en la tarjeta. Esta es una copia de 1.600 píxeles en su lado más largo, que Captua conserva en el equipo.',
	image_level_temporary_hint: (when: string) =>
		`Esta imagen en tamaño completo se volvió a descargar de la copia externa. Captua la borra del equipo el ${when}.`,
	freed_reduced_note: 'Lo que ves es la vista previa reducida, que Captua conserva en el equipo.',
	freed_temporary_note: (when: string) =>
		`Lo que ves es la imagen en tamaño completo, que se volvió a descargar de la copia externa. Captua la borra del equipo el ${when}.`,
	full_size_fetch: 'Volver a descargar en tamaño completo',
	full_size_fetching: 'Descargando en tamaño completo…',
	full_size_failed:
		'No se pudo descargar la imagen en tamaño completo. Vuelve a intentarlo más tarde.',
	full_size_busy: 'Se están descargando otras imágenes. Vuelve a intentarlo en un momento.',
	full_size_no_space:
		'No hay suficiente espacio libre en el equipo para descargar la imagen en tamaño completo.',
	vol_export_blocked_title: 'Aún no se puede exportar',
	vol_export_blocked_desc:
		'Todos los registros deben estar aprobados antes de exportar. Los siguientes aún no lo están:',
	vol_download_choose_title: 'Exportar o descargar',
	vol_download_choose_desc: 'Elige qué quieres obtener de este volumen',
	vol_bagit_option_title: 'Paquete de archivo (BagIt)',
	vol_bagit_option_desc: 'Versión final certificada: imágenes, checksums y manifiesto.',
	vol_bagit_requires_approval: 'Requiere todos aprobados',
	vol_images_option_title: 'Imágenes (ZIP)',
	vol_images_option_desc: 'Solo los archivos de imagen, sin metadatos de preservación.',
	vol_images_always: 'Disponible en cualquier momento',
	vol_zip_generating: 'Preparando ZIP de imágenes…',
	vol_zip_error: 'No se pudo generar el ZIP',
	vol_zip_freed:
		'Algunas imágenes de este volumen están guardadas en la copia externa y ya no están en la tarjeta, así que no se pueden incluir en el ZIP. Un administrador puede restaurar el volumen desde "Espacio en la tarjeta".',
	vol_export_freed: (n: number): string =>
		`${n === 1 ? 'Un archivo de este volumen está guardado en la copia externa y ya no está' : `${formatCount(n, 'es')} archivos de este volumen están guardados en la copia externa y ya no están`} en la tarjeta, así que Captua no puede armar el paquete. Para exportar el volumen, primero un administrador debe restaurarlo desde "Espacio en la tarjeta", junto a la línea de la copia externa.`,
	// ── Capture manifest for Fisqua ─────────────────────────────────────────
	vol_manifest_option_title: 'Manifiesto de captura (Fisqua)',
	vol_manifest_option_desc:
		'Un archivo JSON que le indica a Fisqua qué páginas de este volumen están en la copia externa.',
	vol_manifest_requires: 'Requiere envío a revisión y copia externa completa',
	vol_manifest_preparing: 'Preparando el manifiesto de captura…',
	vol_manifest_refused_title: 'Todavía no se puede exportar el manifiesto de captura',
	vol_manifest_refused_body:
		'Fisqua rechazaría este archivo. Corrige lo siguiente y vuelve a exportarlo.',
	vol_manifest_records: (ids: number[]): string => {
		const shown = ids.slice(0, 20).join(', ');
		const rest = ids.length - 20;
		return `${ids.length === 1 ? 'Registro' : 'Registros'} ${shown}${rest > 0 ? ` y ${formatCount(rest, 'es')} más` : ''}`;
	},
	vol_manifest_rule_tenant_missing:
		'En este equipo no está configurada la carpeta de la institución en la copia externa, así que el manifiesto no puede indicar dónde está el volumen. Un administrador tiene que definir CAPTUA_OFFSITE_TENANT y reiniciar Captua.',
	vol_manifest_rule_tenant_invalid:
		'La carpeta de la institución configurada en este equipo para la copia externa no es válida. Un administrador tiene que corregir CAPTUA_OFFSITE_TENANT y reiniciar Captua.',
	vol_manifest_rule_no_stem:
		'El volumen no tiene raíz, así que sus imágenes no tienen nombres que Fisqua pueda leer. Asígnale una raíz al volumen: su código de referencia en Fisqua.',
	vol_manifest_rule_no_project:
		'El volumen no pertenece a ningún proyecto, y el manifiesto tiene que indicar a cuál pertenece. Mueve el volumen a un proyecto.',
	vol_manifest_rule_records_captured:
		'Algunos registros siguen en estado Capturado, así que el volumen todavía no está en revisión. Envíalo a revisión cuando termines de capturarlo.',
	vol_manifest_rule_sequence_missing:
		'Algunos registros no tienen número de secuencia. Renumera el volumen.',
	vol_manifest_rule_sequence_repeated:
		'Algunos registros tienen el mismo número de secuencia. Renumera el volumen.',
	vol_manifest_rule_roles_invalid:
		'Algunos registros no tienen una imagen única, ni tampoco una imagen de la página par/verso, una de la impar/recto o las dos. Vuelve a capturarlos para que cada uno tenga una imagen única o dos imágenes: una de la página par/verso y otra de la impar/recto.',
	vol_manifest_rule_capture_id_missing:
		'Algunas imágenes no tienen identificador de captura, así que el manifiesto de captura no tiene el checksum de esas imágenes. Vuelve a capturar esos registros.',
	vol_manifest_rule_not_uploaded:
		'Algunas imágenes todavía no están verificadas en la copia externa. Espera a que Captua termine de copiarlas y verificarlas, y vuelve a exportar.',
	vol_manifest_rule_preview_not_uploaded:
		'Las vistas previas de algunas imágenes RAW todavía no están verificadas en la copia externa. Espera a que Captua termine de copiarlas y verificarlas, y vuelve a exportar.',
	vol_manifest_rule_raw_without_preview:
		'Algunas imágenes RAW no tienen vista previa, ni en la copia externa ni en la tarjeta. Fisqua no puede leer un archivo RAW, así que hay que volver a capturar esos registros.',
	vol_manifest_rule_upload_refused:
		'Captua no pudo subir algunos archivos a la copia externa: aparecen como "requieren atención" en la línea de la copia externa del volumen. Resuélvelos y vuelve a exportar.',
	vol_manifest_rule_key_outside:
		'Algunos archivos están guardados en la copia externa fuera de las carpetas de este volumen. Captua nunca cambia el nombre de un archivo en la copia externa, así que hay que volver a capturar esos registros.',
	vol_manifest_rule_filename_form:
		'Algunas imágenes están guardadas en la copia externa con nombres que no corresponden a los nombres de archivo de este volumen. Captua nunca cambia el nombre de un archivo en la copia externa, así que hay que volver a capturar esos registros.',
	vol_manifest_rule_page_key_repeated:
		'Hay más de una imagen guardada con el mismo nombre, y Fisqua usa ese nombre para identificar cada página. Hay que volver a capturar los registros de esas imágenes.',
	vol_manifest_rule_sha256_missing:
		'El manifiesto de captura no tiene un checksum SHA-256 válido para algunas imágenes. Un administrador tiene que ejecutar en el equipo la verificación de integridad del volumen y resolver lo que encuentre.',
	vol_manifest_rule_preview_sha256_missing:
		'Las vistas previas de algunas imágenes RAW no tienen checksum SHA-256 registrado, porque esas imágenes se capturaron antes de que Captua empezara a registrarlo. Un administrador tiene que ejecutar backfill-preview-digests para este volumen en el equipo. Después, vuelve a exportar.',
	vol_manifest_rule_no_pages:
		'Ningún registro en revisión o aprobado tiene imágenes, así que Fisqua no tiene páginas que registrar. Envía a revisión registros con imágenes.',
	vol_manifest_rule_reference_code_differs:
		'El código de referencia del volumen en Fisqua no coincide con la raíz del volumen, así que Captua no lo envía a Fisqua. Desde aquí no se puede cambiar el código de referencia. Un administrador tiene que hacer que el código de referencia y la raíz coincidan. Después, retira el volumen con "Retirar de revisión" y vuelve a enviarlo a revisión.',
	vol_manifest_rule_other: 'Fisqua rechazaría el archivo por otro motivo.',
	vol_manifest_err_title: 'No se pudo descargar el manifiesto de captura',
	vol_manifest_err_not_found:
		'Captua no encontró este volumen. Vuelve al proyecto y ábrelo de nuevo.',
	vol_manifest_err: 'Captua no pudo preparar el manifiesto de captura. Intenta de nuevo.',
	bug_report_button: 'Reportar un problema',
	bug_report_title: 'Reportar un problema',
	bug_report_desc: 'Cuéntanos qué pasó. Se abrirá GitHub con un reporte prellenado.',
	bug_field_what: '¿Qué pasó?',
	bug_field_what_ph: 'Describe el problema (mínimo 10 caracteres)',
	bug_field_expected: '¿Qué esperabas que pasara?',
	bug_field_steps: 'Pasos para reproducirlo',
	bug_field_optional: 'Opcional',
	bug_attach_title: 'Qué vamos a adjuntar',
	bug_attach_context: 'Información del entorno (ruta, versión, navegador, etc.)',
	bug_attach_errors: 'Errores recientes (con datos sensibles ocultos)',
	bug_min_chars: 'Escribe al menos 10 caracteres.',
	bug_submit: 'Abrir reporte en GitHub',
	bug_crash_title: 'Algo salió mal',
	bug_crash_desc: 'Puedes reportar este problema para que lo revisemos.',
	bug_report_this: 'Reportar este problema'
};
