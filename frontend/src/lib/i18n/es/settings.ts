// Spanish message catalogue, part `settings`: the Settings screens. es.ts
// assembles the parts in order, and `en/settings.ts` is typed against this
// part.
//
// Version: 0.5.0

import { formatCount } from '../../format-count';
import { formatBytes } from '../../format-bytes';

export const settings = {
	// ── Settings ─────────────────────────────────────────────────────────────
	config_subtitle: 'Parámetros del sistema de digitalización',
	config_section_language: 'Idioma',
	config_section_capture_key: 'Tecla de captura',
	config_capture_key_error: 'No se pudo guardar la tecla de captura. Intenta de nuevo.',
	config_language_mine_label: 'Tu idioma',
	config_language_mine_desc:
		'El idioma en que Captua te muestra la interfaz, en cualquier dispositivo desde el que inicies sesión. Al cambiarlo, Captua recarga la página para aplicarlo, sin cerrar tu sesión.',
	config_language_unit_label: 'Idioma del equipo',
	config_language_unit_desc:
		'El idioma de la página de inicio de sesión. Cada persona elige el suyo la primera vez que inicia sesión.',
	config_language_error: 'No se pudo guardar el idioma. Intenta de nuevo.',
	config_section_storage: 'Almacenamiento',
	// Fragments around the <strong>{percentage}%</strong>
	config_storage_alert_pre: 'El almacenamiento está al ',
	config_storage_alert_post: '. Se recomienda liberar espacio o expandir la capacidad.',
	config_storage_used: 'Almacenamiento usado',
	config_storage_primary: 'Almacenamiento primario',
	config_storage_primary_desc: 'Ruta donde se guardan las imágenes',
	config_badge_external: 'externo',
	config_badge_experimental: 'experimental',
	config_badge_active: 'activo',
	config_storage_device: 'Unidad de almacenamiento',
	config_storage_device_desc:
		'Conecta un disco USB o una tarjeta SD para guardar allí las imágenes',
	config_external_active_pre:
		'Almacenamiento externo activo. Captua guarda las imágenes nuevas en ',
	config_storage_override_invalid:
		'La configuración del almacenamiento externo no es válida y no se pudo leer. Captua usa el almacenamiento interno.',
	config_restore_progress: 'Restaurando…',
	config_restore_default: 'Restaurar predeterminado',
	config_experimental_lead: 'Función experimental.',
	config_experimental_body:
		'La compatibilidad depende del formato del dispositivo (exFAT, ext4). Los discos formateados para Windows (NTFS) o macOS (APFS) pueden no funcionar correctamente. No uses la unidad como única copia de seguridad.',
	config_new_projects_note:
		'Mientras una unidad externa esté activa, Captua guarda en ella todas las imágenes nuevas, incluidas las de los volúmenes que empezaste en el almacenamiento interno. Activa una unidad o vuelve al almacenamiento interno solo entre un volumen y otro; si cambias con un volumen a medias, sus imágenes quedan repartidas en dos discos.',
	config_detecting_devices: 'Detectando dispositivos…',
	config_no_partitions: 'No se detectaron particiones disponibles.',
	config_not_mounted: 'no montado',
	config_activating: 'Activando…',
	config_activate: 'Activar',
	config_in_use: '✓ En uso',
	config_unmount_tooltip: 'Desmontar de forma segura antes de desconectar',
	config_unmounting: 'Desmontando…',
	config_unmount: 'Desmontar',
	config_mounting: 'Montando…',
	config_mount: 'Montar',
	config_refresh_list: 'Actualizar lista',
	config_err_read_devices: 'No se pudieron leer los dispositivos.',
	config_mounted_at: (mountpoint: string) => `Montado correctamente en ${mountpoint}.`,
	config_unknown_location: 'directorio desconocido',
	config_err_mount: 'Error al montar el dispositivo.',
	config_storage_active: (path: string) => `Almacenamiento activo: ${path}`,
	// NEH-380: the storage reserve (CAPTUA_STORAGE_RESERVE_GB) and the list of
	// volumes that can be freed, in Settings > Almacenamiento.
	config_storage_reserve: (gb: string) =>
		`Captua deja siempre libres ${gb} GB para seguir funcionando.`,
	// NEH-353: freed images downloaded again at full size, kept for 24 hours.
	config_storage_temporary_full_size: (files: string, size: string) =>
		`Imágenes descargadas de nuevo en tamaño completo por 24 horas: ${files} (${size}).`,
	// NEH-359: the offsite copy of the image files in Settings > Storage, and
	// a run of it started at once (POST /system/offsite/upload-run).
	config_upload_now_title: 'Copia externa de los archivos de imagen',
	config_upload_now_desc:
		'Captua copia los archivos de imagen a la copia externa cada cierto tiempo. Para copiar ya los que están pendientes, presiona "Copiar ahora".',
	config_upload_now_button: 'Copiar ahora',
	config_upload_now_started: 'Captua empezó a copiar los archivos pendientes.',
	config_upload_now_running: 'Captua está copiando los archivos de imagen a la copia externa.',
	config_upload_now_held:
		'La copia externa está en pausa en este equipo, así que Captua no copia nada hasta que se reanude.',
	config_upload_now_not_scheduled:
		'La copia externa de los archivos de imagen está configurada, pero Captua todavía no la ha puesto en marcha en este equipo. Avisa a quien administra la copia externa.',
	config_upload_now_error: 'Captua no pudo empezar la copia. Vuelve a intentarlo en un momento.',
	config_freeable_title: 'Volúmenes con espacio por liberar',
	config_freeable_intro:
		'Todos los archivos de estos volúmenes ya están verificados en la copia externa, así que puedes quitarlos de la tarjeta sin perderlos. La lista va de mayor a menor espacio por liberar.',
	config_freeable_space: (bytes: number): string => `${formatBytes(bytes, 'es')} por liberar`,
	config_freeable_total: (volumes: number, bytes: number): string =>
		volumes === 1
			? `1 volumen, ${formatBytes(bytes, 'es')} por liberar en total`
			: `${formatCount(volumes, 'es')} volúmenes, ${formatBytes(bytes, 'es')} por liberar en total`,
	config_freeable_free: 'Liberar espacio',
	config_freeable_free_aria: (name: string) => `Liberar espacio: ${name}`,
	config_freeable_empty:
		'Por ahora ningún volumen tiene espacio por liberar. Se puede liberar el espacio de un volumen cuando todos sus archivos están verificados en la copia externa.',
	config_freeable_error:
		'Captua no pudo revisar qué volúmenes tienen espacio por liberar. Intenta de nuevo en un momento.',
	config_freeable_mode_off:
		'En el modo actual, Captua guarda los archivos de imagen solo en este equipo, así que no se puede liberar espacio de ningún volumen.',
	config_freeable_unsent: (n: number): string =>
		n === 1
			? 'Captua deja fuera de la lista 1 volumen porque tiene registros que no se han enviado a revisión. Puedes liberar su espacio después de enviarlos.'
			: `Captua deja fuera de la lista ${formatCount(n, 'es')} volúmenes porque tienen registros que no se han enviado a revisión. Puedes liberar su espacio después de enviarlos.`,
	config_err_activate: 'Error al activar el almacenamiento.',
	config_err_unmount: 'Error al desmontar el dispositivo.',
	config_restored_default: 'Restaurado al almacenamiento predeterminado.',
	config_err_restore: 'Error al restaurar.',
	config_camera_backend: 'Sistema de captura',
	config_camera_backend_desc:
		'El controlador de cámara que Captua usa en este equipo. Un administrador elige el tipo de cámara en Configuración › Cámaras.',
	config_camera_backend_unknown: 'No disponible',
	// NEH-186: el aviso mientras el equipo no responde (UnitNotAnswering).
	unit_not_answering: 'El equipo no responde. Puede que lo que ves en pantalla no esté al día.',
	unit_not_answering_reload: 'Recargar',
	// El aviso sobre cualquier página cuando Captua rechazó una respuesta de
	// otra versión (BackendChangedNotice); su botón es unit_not_answering_reload.
	backend_changed_title: 'El equipo ahora usa otra versión de Captua',
	backend_changed_body:
		'Después de que abriste esta página, se instaló otra versión de Captua en este equipo. Recarga la página para continuar. Mientras no la recargues, Captua no le envía al equipo nada de lo que hagas en esta página.',
	// NEH-252/348: el tipo de cámara que usa el equipo (Configuración >
	// Cámaras, Diagnóstico y el panel de cámaras de la pantalla de captura).
	// Los nombres de los controladores (picamera2, gphoto2, chdk) solo
	// aparecen en Diagnóstico, junto a estos.
	config_section_cameras: 'Cámaras',
	camera_kind_picamera2: 'Cámaras Pi',
	camera_kind_gphoto2: 'Cámaras DSLR de Canon',
	camera_kind_chdk: 'Cámaras Canon A2500 (CHDK)',
	camera_kind_count_picamera2: (n: number) => (n === 1 ? '1 cámara Pi' : `${n} cámaras Pi`),
	camera_kind_count_gphoto2: (n: number) =>
		n === 1 ? '1 cámara DSLR de Canon' : `${n} cámaras DSLR de Canon`,
	camera_kind_count_chdk: (n: number) =>
		n === 1 ? '1 cámara Canon A2500 (CHDK)' : `${n} cámaras Canon A2500 (CHDK)`,
	camera_kind_mismatch: (set: string, connected: string, n: number) =>
		`Este equipo está configurado para ${set.charAt(0).toLowerCase()}${set.slice(1)}, pero hay ${connected} ${n === 1 ? 'conectada' : 'conectadas'}.`,
	camera_kind_no_driver: (connected: string, n: number) =>
		`Hay ${connected} ${n === 1 ? 'conectada' : 'conectadas'}, pero este equipo no tiene el controlador para ese tipo de cámara.`,
	camera_kind_mixed: (parts: string[]) =>
		`Hay conectadas cámaras de ${parts.length === 2 ? 'dos' : 'tres'} tipos: ${
			parts.length === 2
				? `${parts[0]} y ${parts[1]}`
				: `${parts.slice(0, -1).join(', ')} y ${parts[parts.length - 1]}`
		}. Captua usa un solo tipo a la vez.`,
	camera_kind_ignored_environment: (value: string) =>
		`La configuración de instalación del equipo indica un tipo de cámara que Captua no reconoce ("${value}"). Captua no usó ese valor y eligió el tipo de cámara de la misma manera que cuando no se indica ninguno.`,
	camera_kind_notice_link: 'Elige el tipo de cámara en Configuración',
	camera_kind_notice_tell_admin: 'Avisa al administrador.',
	camera_kind_desc:
		'Qué tipo de cámara usa Captua en este equipo y qué cámaras están conectadas ahora.',
	camera_kind_in_use: 'En uso',
	camera_kind_source_stored: 'Un administrador eligió este tipo.',
	camera_kind_source_environment: 'La configuración de instalación del equipo indica este tipo.',
	camera_kind_source_detected:
		'Captua eligió este tipo según las cámaras que estaban conectadas en el último inicio.',
	camera_kind_source_last_used:
		'En el último inicio, Captua no pudo deducir de las cámaras conectadas qué tipo usar, así que siguió con el que usaba antes.',
	camera_kind_source_default:
		'En el último inicio, Captua no pudo deducir de las cámaras conectadas qué tipo usar, y no había usado ninguno antes, así que usa cámaras Pi.',
	camera_kind_connected: 'Conectadas ahora',
	camera_kind_count_unknown: 'no se sabe',
	camera_kind_err_load:
		'Captua no pudo consultar qué tipo de cámara usa este equipo. Vuelve a intentarlo en un momento.',
	camera_kind_choose_legend: 'Tipo de cámara',
	camera_kind_follow: 'Según las cámaras conectadas',
	camera_kind_follow_desc:
		'En cada inicio, Captua usa el tipo de las cámaras que estén conectadas en ese momento.',
	camera_kind_lacks_driver: 'Este equipo no tiene el controlador para estas cámaras.',
	camera_kind_confirm_title: '¿Reiniciar Captua?',
	camera_kind_confirm_body:
		'Para aplicar el cambio hay que reiniciar Captua. Nadie podrá capturar durante alrededor de un minuto.',
	camera_kind_confirm_btn: 'Reiniciar Captua',
	camera_kind_pending: (name: string) =>
		`Hay un reinicio pendiente. Después del reinicio, Captua usará ${name.charAt(0).toLowerCase()}${name.slice(1)}.`,
	camera_kind_pending_follow:
		'Hay un reinicio pendiente. Después del reinicio, Captua usará el tipo de las cámaras que estén conectadas.',
	camera_kind_restart_now: 'Reiniciar ahora',
	camera_kind_restart_needed:
		'El cambio quedó guardado, pero no se pudo reiniciar Captua. Reinicia el equipo para aplicarlo.',
	camera_kind_refused_busy_capturing:
		'Hay una captura en curso. Vuelve a intentarlo cuando termine.',
	camera_kind_refused_offsite_job_running:
		'Se está liberando o restaurando un volumen. Vuelve a intentarlo cuando termine.',
	camera_kind_refused_usb_copy_running:
		'Captua está copiando fotos a una memoria USB. Vuelve a intentarlo cuando termine.',
	camera_kind_refused_backend_restarting:
		'Hay un reinicio de Captua en curso. Vuelve a intentarlo en un minuto.',
	camera_kind_refused_driver_unavailable: 'Este equipo no tiene el controlador para estas cámaras.',
	camera_kind_refused_other: 'Captua no pudo guardar el cambio. Vuelve a intentarlo en un momento.',
	diag_camera_kind: 'Tipo de cámara en uso',
	diag_camera_kind_source: 'Por qué',
	diag_camera_kind_stored: 'Opción guardada',
	diag_camera_kind_stored_none: 'Ninguna: Captua usa el tipo de las cámaras conectadas',
	diag_camera_kind_connected: 'Cámaras conectadas',
	diag_camera_kind_available: 'Controladores de cámara instalados en este equipo',
	diag_camera_kind_available_none: 'Ninguno',
	config_section_diagnostics: 'Diagnóstico',
	// Not "registro": in this interface a registro is a record.
	config_system_logs: 'Actividad del sistema',
	config_system_logs_desc: (n: number): string =>
		`Los ${n} eventos más recientes, del más nuevo al más antiguo.`,
	config_logs_loading: 'Cargando actividad reciente…',
	config_logs_empty: 'Sin actividad registrada todavía.',
	config_err_logs: 'No se pudo cargar la actividad del sistema.',
	// Activity log message templates (fragments around the bold actor or
	// subject; in Spanish the gender agrees with the noun)
	// The wording of each event in System activity (NEH-452), by its action.
	log_event_login_success: (a: string): string => `${a} inició sesión.`,
	log_event_login_failed: (a: string): string => `Intento fallido de iniciar sesión como ${a}.`,
	log_event_login_throttled: (a: string): string =>
		`Captua rechazó un inicio de sesión como ${a} por demasiados intentos fallidos.`,
	log_event_user_created: (a: string, s: string): string => `${a} creó la cuenta ${s}.`,
	log_event_user_deleted: (a: string, s: string): string => `${a} eliminó la cuenta ${s}.`,
	log_event_user_activated: (a: string, s: string): string => `${a} activó la cuenta ${s}.`,
	log_event_user_deactivated: (a: string, s: string): string => `${a} desactivó la cuenta ${s}.`,
	log_event_user_password_set: (a: string, s: string): string =>
		`${a} le asignó una contraseña nueva a ${s}.`,
	log_event_user_password_changed: (a: string): string => `${a} cambió su propia contraseña.`,
	log_event_testing_account_created: (a: string, s: string): string =>
		`${a} creó la cuenta de pruebas ${s}.`,
	log_event_testing_account_changed: (a: string, s: string): string =>
		`${a} cambió la cuenta de pruebas ${s}.`,
	log_event_project_created: (a: string, s: string): string => `${a} creó el proyecto ${s}.`,
	log_event_project_deleted: (a: string, s: string): string => `${a} eliminó el proyecto ${s}.`,
	log_event_project_rename_not_completed:
		'Captua no pudo terminar de cambiarle el nombre a un proyecto.',
	log_event_default_project_set: (a: string, s: string): string =>
		`${a} fijó ${s} como proyecto predeterminado.`,
	log_event_collection_created: (a: string, s: string): string => `${a} creó el volumen ${s}.`,
	log_event_volume_created_override: (a: string, s: string): string =>
		`${a} creó el volumen ${s} en el equipo, aunque en el equipo los volúmenes vienen de la cola de Fisqua.`,
	log_event_collection_renamed: (a: string, s: string): string =>
		`${a} le cambió el nombre al volumen ${s}.`,
	log_event_volume_code_override: (a: string, s: string): string =>
		`${a} cambió el código del volumen ${s}, aunque en el equipo los volúmenes vienen de la cola de Fisqua.`,
	log_event_collection_moved: (a: string, s: string): string => `${a} movió el volumen ${s}.`,
	log_event_collections_moved: (a: string, s: string): string =>
		`${a} movió volúmenes de un proyecto a otro: ${s}.`,
	log_event_collection_deleted: (a: string, s: string): string => `${a} eliminó el volumen ${s}.`,
	log_event_collection_promoted: (a: string, s: string): string =>
		`${a} envió el volumen ${s} a revisión.`,
	log_event_collection_taken_back: (a: string, s: string): string =>
		`${a} retiró el volumen ${s} de revisión.`,
	log_event_images_renumbered: (a: string, s: string): string =>
		`${a} renumeró las imágenes del volumen ${s}.`,
	log_event_export_started: (a: string, s: string): string =>
		`${a} inició una exportación del volumen ${s}.`,
	log_event_capture_manifest_exported: (a: string, s: string): string =>
		`${a} exportó el manifiesto de captura de ${s}.`,
	log_event_annotation_deleted: (a: string, s: string): string =>
		`${a} eliminó una anotación (${s}).`,
	log_event_missing_page_marked: (a: string, s: string): string =>
		`${a} marcó una página que falta en el registro ${s}.`,
	log_event_missing_record_closed: (a: string, s: string): string =>
		`${a} cerró la página que falta del registro ${s}.`,
	log_event_missing_record_reopened: (a: string, s: string): string =>
		`${a} reabrió la página que falta del registro ${s}.`,
	log_event_missing_openings_marked: (a: string, s: string): string =>
		`${a} marcó pares de páginas que faltan en ${s}.`,
	log_event_digitisation_list_imported: (a: string, s: string): string =>
		`${a} importó la lista de digitalización ${s}.`,
	log_event_list_import_override: (a: string, s: string): string =>
		`${a} importó la lista de digitalización ${s}, aunque en el equipo los volúmenes vienen de la cola de Fisqua.`,
	log_event_digitisation_list_item_marked_done: (a: string, s: string): string =>
		`${a} marcó como terminado un elemento de la lista ${s}.`,
	log_event_digitisation_list_item_unmarked: (a: string, s: string): string =>
		`${a} le quitó la marca de terminado a un elemento de la lista ${s}.`,
	log_event_fisqua_queue_applied: (a: string, s: string): string =>
		`Captua actualizó los volúmenes del equipo con la cola de Fisqua: ${s}.`,
	log_event_fisqua_decisions_applied: (a: string, s: string): string =>
		`Captua aplicó a ${s} las decisiones de revisión de Fisqua.`,
	log_event_fisqua_decisions_stale: (a: string, s: string): string =>
		`Captua no aplicó a ${s} unas decisiones de revisión de Fisqua: se tomaron sobre otra versión del volumen.`,
	log_event_fisqua_object_missing: (a: string, s: string): string =>
		`Fisqua no encontró en la copia externa algunos archivos de ${s} que Captua ya había verificado allí.`,
	log_event_new_volume_started: (a: string, s: string): string =>
		`${a} empezó a capturar el volumen ${s}.`,
	log_event_recapture_volume_completed: (a: string, s: string): string =>
		`${a} terminó las recapturas del volumen ${s}.`,
	log_event_rescan_volume_completed: (a: string, s: string): string =>
		`${a} terminó el reescaneo del volumen ${s}.`,
	log_event_capture_counter_raised: (a: string, s: string): string =>
		`Captua subió el contador de capturas de ${s}.`,
	log_event_capture_format_mismatch: (a: string, s: string): string =>
		`Una cámara capturó en un formato distinto del configurado (${s}).`,
	log_event_capture_format_restore_failed: (a: string, s: string): string =>
		`Captua no pudo volver a poner una cámara en el formato que tenía antes de una foto de captura rápida (${s}).`,
	log_event_capture_exposure_set_back: (a: string, s: string): string =>
		`La exposición se cambió en una cámara y Captua volvió a fijar en ella los valores elegidos para el equipo (${s}).`,
	log_event_capture_exposure_not_set_back: (a: string, s: string): string =>
		`La exposición se cambió en una cámara y Captua no pudo volver a fijar en ella los valores elegidos para el equipo (${s}).`,
	log_event_volume_rebuilt: (a: string, s: string): string =>
		`Captua reconstruyó los registros de ${s} a partir de sus archivos.`,
	log_event_preview_digests_backfilled: (a: string, s: string): string =>
		`Captua registró los checksums que les faltaban a las vistas previas de ${s}.`,
	log_event_volume_captures_adopted: (a: string, s: string): string =>
		`${a} movió las capturas al volumen ${s}.`,
	log_event_volume_captures_adoption_reverted: (a: string, s: string): string =>
		`Captua dejó de mover las capturas a ${s} y las devolvió a su lugar.`,
	log_event_volume_captures_adoption_finish_pending: (a: string, s: string): string =>
		`Captua movió las capturas a ${s} y dejó el último paso para la próxima vez que arranque.`,
	log_event_volume_captures_adoption_not_restored: (a: string, s: string): string =>
		`Captua no pudo devolver a su lugar algunas capturas que estaba moviendo a ${s}.`,
	log_event_volume_captures_adoption_outcome_unknown: (a: string, s: string): string =>
		`Captua no sabe si terminó de mover las capturas a ${s}.`,
	log_event_volume_captures_adoption_completed_at_startup: (a: string, s: string): string =>
		`Al arrancar, Captua terminó de mover las capturas a ${s}.`,
	log_event_volume_captures_adoption_reverted_at_startup: (a: string, s: string): string =>
		`Al arrancar, Captua devolvió a su lugar las capturas que estaba moviendo a ${s}.`,
	log_event_volume_captures_adoption_unfinished: (a: string, s: string): string =>
		`Captua no pudo ni terminar ni deshacer el movimiento de las capturas a ${s}.`,
	log_event_volume_captures_adoption_repaired: (a: string, s: string): string =>
		`${a} reparó las capturas que quedaron a medio mover a ${s}.`,
	log_event_volume_freed: (a: string, s: string): string =>
		`Se liberó en la tarjeta el espacio del volumen ${s}.`,
	log_event_volume_restored: (a: string, s: string): string =>
		`Se restauraron en la tarjeta archivos del volumen ${s} desde la copia externa.`,
	log_event_volume_kept_on_unit: (a: string, s: string): string =>
		`${a} eligió conservar solo en el equipo las imágenes del volumen ${s}.`,
	log_event_volume_released_from_unit: (a: string, s: string): string =>
		`${a} dejó de conservar las imágenes del volumen ${s} solo en el equipo.`,
	log_event_pages_exchanged: (a: string, s: string): string =>
		`${a} intercambió las páginas pares e impares del volumen ${s}.`,
	log_event_kept_volumes_kept: (a: string): string =>
		`Al salir del modo "Solo en el escáner", ${a} eligió conservar solo en el equipo las imágenes de algunos volúmenes.`,
	log_event_kept_volumes_released: (a: string): string =>
		`${a} dejó de conservar las imágenes de algunos volúmenes solo en el equipo.`,
	log_event_image_upload_run: (a: string, s: string): string =>
		`Captua hizo una subida a la copia externa (${s}).`,
	log_event_image_upload_refused: (a: string, s: string): string =>
		`Captua no pudo subir un archivo a la copia externa: ${s}.`,
	log_event_image_upload_adopted: (a: string, s: string): string =>
		`Captua asoció con ${s} unos archivos que ya estaban en la copia externa.`,
	log_event_catalogue_backup_verified: (a: string, s: string): string =>
		`Captua verificó la copia externa del catálogo ${s}.`,
	log_event_catalogue_backup_failed: 'Captua no pudo hacer la copia externa del catálogo.',
	log_event_integrity_check: (a: string): string => `${a} hizo una verificación de integridad.`,
	log_event_storage_mount: (a: string, s: string): string => `${a} montó el disco ${s}.`,
	log_event_storage_unmount: (a: string, s: string): string => `${a} desmontó ${s}.`,
	log_event_storage_activated: (a: string, s: string): string =>
		`${a} eligió ${s} para guardar las capturas.`,
	log_event_storage_reset: (a: string): string =>
		`${a} volvió al almacenamiento interno para las capturas.`,
	log_event_network_join: (a: string, s: string): string => `${a} conectó el equipo a la red ${s}.`,
	log_event_network_forget: (a: string, s: string): string => `${a} quitó la red ${s} del equipo.`,
	log_event_power_poweroff: (a: string): string => `${a} apagó el equipo.`,
	log_event_power_reboot: (a: string): string => `${a} reinició el equipo.`,
	log_event_camera_kind_changed: (a: string, s: string): string =>
		`${a} cambió el tipo de cámara a ${s}.`,
	log_event_camera_kind_cleared: (a: string): string =>
		`${a} cambió el tipo de cámara a "Según las cámaras conectadas", así que Captua lo detecta en cada inicio.`,
	log_event_unit_mode_initialised: 'Captua fijó el primer modo del equipo.',
	log_event_unit_mode_changed: (a: string): string => `${a} cambió el modo del equipo.`,
	log_event_unit_mode_resent: (a: string): string =>
		`${a} volvió a enviar a Fisqua el modo del equipo.`,
	log_event_unit_projects_changed: (a: string): string => `${a} cambió la opción "Usar proyectos".`,
	log_event_unit_timezone_changed: (a: string): string => `${a} cambió la zona horaria del equipo.`,
	log_event_unit_default_language_changed: (a: string): string =>
		`${a} cambió el idioma del equipo.`,
	log_event_unit_capture_key_changed: (a: string): string => `${a} cambió la tecla de captura.`,
	log_event_unit_colour_card_shots_changed: (a: string): string =>
		`${a} cambió la opción "Pedir fotos de la tarjeta de color".`,
	log_event_offsite_settings_saved: (a: string): string =>
		`${a} guardó la configuración de la copia externa.`,
	log_event_offsite_settings_refused: 'Captua no guardó la configuración de la copia externa.',
	log_event_testing_space_changed: (a: string): string =>
		`${a} cambió la configuración de pruebas.`,
	log_event_testing_space_cleared: (a: string): string => `${a} vació el espacio de pruebas.`,
	log_event_testing_expired_purged: 'Captua eliminó el material de pruebas cuyo plazo venció.',
	log_event_testing_purge_failed: 'Captua no pudo eliminar el material de pruebas.',
	log_event_testing_purge_file_left: 'Captua no pudo eliminar un archivo de pruebas.',
	log_event_testing_purge_item_failed: 'Captua no pudo eliminar parte del material de pruebas.',
	log_event_testing_purge_root_unreadable:
		'Captua no pudo leer una ubicación con material de pruebas y la dejó para después.',
	log_event_testing_usb_copy_started: (a: string, s: string): string =>
		`${a} empezó a copiar ${s} a una memoria USB.`,
	log_event_testing_usb_copy_ended: (a: string, s: string): string =>
		`Captua terminó de copiar ${s} a una memoria USB.`,
	log_event_login_failed_inactive: (a: string): string =>
		`Intento fallido de iniciar sesión como ${a}: la cuenta está desactivada.`,
	log_event_user_role_changed: (a: string, s: string, from?: string, to?: string): string =>
		from && to ? `${a} cambió el rol de ${s} de ${from} a ${to}.` : `${a} cambió el rol de ${s}.`,
	log_event_user_quick_scan_changed: (a: string, s: string): string =>
		`${a} cambió el acceso de ${s} a la captura rápida.`,
	log_event_quick_scan_collected: (a: string, s: string): string =>
		`${a} confirmó la descarga de las fotos de la captura rápida de ${s}, y Captua las borró del equipo.`,
	log_event_quick_scan_discarded: (a: string, s: string): string =>
		`${a} borró las fotos de la captura rápida de ${s} sin recogerlas.`,
	log_event_quick_scan_collected_usb: (a: string, s: string): string =>
		`${a} copió las fotos de la captura rápida de ${s} a una memoria USB, y Captua las borró del equipo.`,
	log_event_quick_scan_usb_copy_started: (a: string, s: string): string =>
		`${a} empezó a copiar las fotos de la captura rápida de ${s} a una memoria USB.`,
	log_event_quick_scan_usb_copy_ended: (a: string, s: string): string =>
		`Captua terminó de copiar las fotos de la captura rápida de ${s} a una memoria USB.`,
	log_event_quick_scan_hold_released: (a: string, s: string): string =>
		`${a} liberó las cámaras que ${s} estaba usando para una captura rápida.`,
	log_event_quick_scan_expired: (_a: string, s: string): string =>
		`Captua borró las fotos de la captura rápida de ${s}: nadie las recogió a tiempo.`,
	log_event_quick_scan_opened_by_admin: (a: string, s: string): string =>
		`${a} abrió las fotos de la captura rápida de ${s}.`,
	log_event_quick_scan_deleted_by_admin: (a: string, s: string): string =>
		`${a} borró las fotos de la captura rápida de ${s}.`,
	log_event_quick_scan_picture_opened_by_admin: (a: string, s: string): string =>
		`${a} abrió una foto de la captura rápida de ${s}.`,
	log_event_quick_scan_downloaded_by_admin: (a: string, s: string): string =>
		`${a} descargó las fotos de la captura rápida de ${s}.`,
	log_event_quick_scan_expiry_root_unavailable: (_a: string, s: string): string =>
		`Captua no borró en la fecha prevista las fotos de la captura rápida de ${s}: están en un disco distinto del que usa ahora para guardar las capturas.`,
	log_event_quick_scan_unnamed_removed:
		'Captua borró unas fotos antiguas de captura rápida guardadas en una carpeta que no corresponde a ninguna captura rápida del equipo.',
	log_event_quick_scan_remove_refused: (_a: string, s: string): string =>
		`Captua no borró las fotos de la captura rápida de ${s}: la carpeta donde deberían estar no es la que Captua espera encontrar.`,
	log_event_quick_scan_expiry_failed:
		'Captua no pudo borrar las fotos de captura rápida que nadie recogió a tiempo.',
	log_detail_suffix: (detail: string) => ` — ${detail}`,
	log_actor_system: 'sistema',
	config_section_maintenance: 'Mantenimiento',
	config_tmp_files: 'Archivos temporales de previsualización',
	// Fragments around the <code> elements (captua_preview_c*.jpg and /tmp)
	config_tmp_files_desc_p1: 'Elimina los archivos ',
	config_tmp_files_desc_p2: ' de ',
	config_tmp_files_desc_p3: ' que pueden quedar si el servidor se reinicia inesperadamente',
	config_cleaning: 'Limpiando…',
	config_clean_tmp: 'Limpiar /tmp',
	config_tmp_none: 'No había archivos temporales pendientes.',
	config_tmp_deleted: (n: number) =>
		n === 1
			? '1 archivo eliminado correctamente.'
			: `${formatCount(n, 'es')} archivos eliminados correctamente.`,
	config_err_clean: 'Error al limpiar los archivos.',
	config_section_power: 'Energía',
	config_shutdown_label: 'Apagar el equipo',
	config_shutdown_desc:
		'Apaga el equipo de forma segura. Úsalo siempre antes de desconectar la corriente para no dañar la tarjeta de memoria.',
	config_shutdown_btn: 'Apagar',
	config_reboot_label: 'Reiniciar el equipo',
	config_reboot_desc:
		'Reinicia el equipo. La aplicación se recargará automáticamente cuando vuelva a estar disponible.',
	config_reboot_btn: 'Reiniciar',
	config_offline_note:
		'Para capturar y revisar no hace falta conexión a internet. La copia externa y el envío a Fisqua sí la necesitan.',
	config_confirm_reboot_title: '¿Reiniciar el equipo?',
	config_confirm_shutdown_title: '¿Apagar el equipo?',
	config_confirm_reboot_desc:
		'El equipo se reiniciará y la aplicación volverá en un momento. No desconectes la corriente durante el reinicio.',
	config_confirm_shutdown_desc:
		'Espera a que la pantalla se apague antes de desconectar la corriente. Cualquier captura en curso debe terminar primero.',
	config_sending: 'Enviando…',
	config_confirm_reboot_btn: 'Sí, reiniciar',
	config_confirm_shutdown_btn: 'Sí, apagar',
	config_shutting_down: 'Apagando el equipo…',
	config_shutdown_overlay_desc: 'Ya puedes desconectar la corriente cuando la pantalla se apague.',
	config_rebooting: 'Reiniciando el equipo…',
	config_reboot_overlay_desc: 'La aplicación volverá en un momento. No desconectes la corriente.',
	config_err_power_unavailable: 'El control de energía no está disponible en este equipo.',
	config_err_session_expired: 'Tu sesión expiró. Vuelve a iniciar sesión para apagar o reiniciar.',
	config_err_operation: 'No se pudo completar la operación.'
};
