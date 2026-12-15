// Spanish message catalogue, part `quickScan`: quick scan (NEH-354). es.ts
// assembles the parts in order, and `en/quick-scan.ts` is typed against this
// part.
//
// Version: 0.5.0

import { formatCount } from '../../format-count';
import { formatBytes } from '../../format-bytes';

export const quickScan = {
	// ── Captura rápida (NEH-354) ─────────────────────────────────────────────
	// Las cámaras se nombran como cámaras: la cámara izquierda fotografía la
	// página impar/recto y la derecha la página par/verso.
	qs_cameras_legend: 'Cámaras',
	qs_both_cameras: 'Las dos cámaras',
	qs_left_camera: 'Cámara izquierda',
	qs_right_camera: 'Cámara derecha',
	qs_capture: 'Tomar foto',
	qs_capturing: 'Tomando la foto…',
	qs_count: (n: number) => (n === 1 ? '1 foto' : `${formatCount(n, 'es')} fotos`),
	qs_size: (bytes: number) => formatBytes(bytes, 'es'),
	qs_empty: 'Todavía no hay fotos.',
	// NEH-491: la captura rápida desactivada para alguien que todavía tiene fotos en el equipo.
	qs_switched_off:
		'Un administrador te desactivó la captura rápida. Puedes recoger las fotos que ya tomaste, pero no puedes tomar más.',
	qs_picture_alt: (n: number) => `Foto ${formatCount(n, 'es')}`,
	qs_enlarge: (n: number) => `Ampliar la foto ${formatCount(n, 'es')}`,
	qs_delete_picture: (n: number) => `Borrar la foto ${formatCount(n, 'es')}`,
	qs_back: 'Volver a Resumen',
	qs_language: 'Idioma',
	qs_account: 'Tu cuenta',
	qs_download: 'Descargar (ZIP)',
	qs_confirm_question: (n: number) =>
		n === 1
			? '¿Pudiste abrir el archivo ZIP y ver la foto?'
			: `¿Pudiste abrir el archivo ZIP y ver las ${formatCount(n, 'es')} fotos?`,
	qs_confirm_yes: (n: number): string =>
		n === 1 ? 'Sí, borrarla del equipo' : 'Sí, borrarlas del equipo',
	qs_download_again: 'Descargar de nuevo',
	qs_discard: 'Borrar sin recoger',
	qs_discard_question: (n: number) =>
		n === 1
			? '¿Borrar esta foto del equipo sin recogerla? No se puede deshacer.'
			: `¿Borrar estas ${formatCount(n, 'es')} fotos del equipo sin recogerlas? No se puede deshacer.`,
	qs_discard_yes: 'Borrar',
	qs_removed: (n: number): string =>
		n === 1 ? 'Captua borró la foto del equipo.' : 'Captua borró las fotos del equipo.',
	qs_err_setup_needed:
		'Las cámaras no están configuradas. Solo un operario o un administrador puede configurarlas.',
	qs_err_camera_missing: 'Captua no encuentra esta cámara. Revisa que esté conectada y encendida.',
	qs_err_not_jpeg:
		'La foto que tomó la cámara no está en JPEG, así que Captua la borró. Configura la cámara en JPEG y vuelve a tomar la foto.',
	qs_err_full: `Esta captura rápida tiene ${formatCount(9999, 'es')} fotos, el máximo posible. Recógelas y luego toma más.`,
	qs_err_reserve:
		'Captua no tomó la foto: el almacenamiento está casi lleno y Captua necesita lo que queda para seguir funcionando. Recoge o borra fotos. Si con eso no basta, un operario o un administrador tiene que liberar espacio.',
	qs_err_root_changed:
		'Captua ahora guarda las capturas en otro disco. Recoge estas fotos y luego toma otras.',
	qs_err_capture_failed: 'Captua no pudo tomar la foto. Revisa las cámaras y vuelve a intentarlo.',
	// One camera failed (NEH-484), named by lv_camera_in_sentence.
	qs_err_camera_failed: (camera: string): string =>
		`Captua no pudo tomar la foto con ${camera}. Revísala y vuelve a intentarlo.`,
	qs_err_format_unavailable:
		'Captua no pudo configurar una cámara en JPEG, así que no tomó ninguna foto. Revisa las cámaras y vuelve a intentarlo.',
	qs_err_format_not_chosen:
		'Todavía no se ha elegido el formato de captura de esta cámara, así que Captua no puede usarla para la captura rápida. Solo un operario o un administrador puede elegirlo, en la pantalla de captura: Controles de cámara › Formato.',
	qs_err_other: 'Algo salió mal. Vuelve a intentarlo.',
	qs_err_capture_running:
		'Captua todavía está tomando una foto. Espera a que termine y vuelve a intentarlo.',
	// El bloqueo de las cámaras: una sola persona las usa mientras alguien hace una captura rápida.
	qs_err_holds_cameras: (name: string): string =>
		`${name} está usando las cámaras para una captura rápida. Podrás capturar cuando termine o cuando lleve 10 minutos sin tomar fotos.`,
	qs_err_cameras_in_use: (name: string): string =>
		`${name} está usando las cámaras. Vuelve a intentarlo en unos minutos.`,
	qs_finish: 'Terminar',
	qs_finished:
		'Terminaste. Otras personas ya pueden usar las cámaras. Captua guarda tus fotos en el equipo hasta que las recojas.',
	qs_release_cameras: 'Liberar las cámaras',
	// Recoger en el equipo: una copia a una memoria USB, o los pasos para recoger en otro dispositivo.
	qs_copy_usb: 'Copiar a una memoria USB',
	qs_collect_elsewhere: 'Recoger en otro dispositivo',
	qs_usb_done: (n: number, folder: string): string =>
		n === 1
			? `Captua copió la foto en la carpeta ${folder} de la memoria USB y comprobó que coincide con la del equipo.`
			: `Captua copió las ${formatCount(n, 'es')} fotos en la carpeta ${folder} de la memoria USB y comprobó que cada una coincide con la del equipo.`,
	qs_usb_removed: (n: number): string =>
		n === 1 ? 'Captua la borró del equipo.' : 'Captua las borró del equipo.',
	qs_usb_kept_changed:
		'Durante la copia se tomaron o se borraron fotos, así que Captua no borró nada del equipo. Vuelve a copiarlas para recogerlas todas.',
	qs_usb_kept_other:
		'Captua no pudo borrar las fotos del equipo, así que siguen ahí. Vuelve a copiarlas, o bórralas con "Borrar sin recoger".',
	qs_usb_err_read:
		'Captua no pudo leer una de las fotos del equipo, así que no borró nada. Vuelve a intentarlo.',
	qs_usb_err_verify:
		'Una de las fotos copiadas a la memoria USB no coincide con la del equipo, así que Captua no borró nada. Vuelve a intentarlo o usa otra memoria.',
	qs_usb_err_unmount:
		'Captua copió las fotos, pero no pudo desmontar la memoria USB, así que no borró nada del equipo. No saques la memoria hasta que un administrador la desmonte en Configuración › Almacenamiento.',
	qs_usb_err_empty: 'No hay fotos para copiar.',
	qs_usb_err_restarting: 'Hay un reinicio de Captua en curso. Vuelve a intentarlo en un minuto.',
	qs_usb_err_removing: 'Estas fotos ya se borraron del equipo.',
	qs_usb_err_being_removed: 'Captua está borrando estas fotos del equipo.',
	qs_usb_err_exists:
		'Esta memoria USB ya tiene 20 copias de estas fotos, el máximo. Usa otra memoria o borra de esta memoria las copias anteriores.',
	qs_usb_err_full:
		'La memoria USB no tiene espacio para estas fotos. Libera espacio en la memoria o usa otra.',
	qs_usb_err_unverifiable:
		'En este equipo, Captua no puede comprobar las copias en una memoria USB con este formato, así que no copió nada. Usa una memoria con formato FAT32.',
	qs_usb_err_unit_only:
		'Solo puedes copiar las fotos a una memoria USB desde la pantalla del equipo, con la memoria conectada a él.',
	qs_elsewhere_loading: 'Buscando la dirección del equipo…',
	qs_elsewhere_unavailable:
		'Captua no pudo encontrar la dirección del equipo. Cierra esta ventana y vuelve a presionar "Recoger en otro dispositivo".',
	qs_elsewhere_step_network: 'Conecta tu celular o tu computador a la misma red que este equipo.',
	qs_elsewhere_step_open: 'Abre en el navegador una de estas direcciones:',
	qs_elsewhere_step_sign_in: 'Inicia sesión con la cuenta que usas en este equipo.',
	qs_elsewhere_step_download: 'Abre Captura rápida y presiona "Descargar (ZIP)".',
	// Cuánto tiempo guarda Captua las fotos que nadie recoge; {date} va en la zona horaria del equipo.
	qs_expires: (date: string): string =>
		`Si no las recoges, Captua las guarda por lo menos hasta el ${date} y después las borra del equipo.`,
	qs_expires_note:
		'Cuando las descargas, Captua las guarda por lo menos 24 horas para que confirmes que las tienes. Las horas con el equipo apagado no se cuentan.',
	qs_expires_download: (date: string): string =>
		`Si no confirmas que las tienes, Captua las guarda por lo menos hasta el ${date} y después las borra del equipo.`,
	// Configuración › Almacenamiento: las fotos de captura rápida sin recoger de todas las personas.
	qs_admin_title: 'Capturas rápidas en este equipo',
	qs_admin_intro:
		'Fotos de captura rápida que nadie ha recogido. Captua las borra cuando el equipo lleva 7 días encendido desde la última foto, o 24 horas encendido desde una descarga sin confirmar. Una persona con la cuenta desactivada, o que ahora tiene el rol Revisor, no puede ver sus fotos: puedes abrirlas aquí y descargarlas, o borrarlas. Cada vez que abres o descargas las fotos de otra persona, Captua lo registra en Actividad del sistema.',
	qs_admin_empty: 'No hay fotos de captura rápida pendientes en este equipo.',
	qs_admin_error: 'Captua no pudo leer la lista de capturas rápidas. Vuelve a intentarlo.',
	qs_admin_owner_deleted: (name: string): string => `${name} (cuenta eliminada)`,
	qs_admin_kept_until: (date: string): string => `Captua las guarda por lo menos hasta el ${date}`,
	qs_admin_downloaded: 'Descargadas, sin confirmar',
	qs_admin_removing: 'Borrando…',
	qs_admin_open: 'Abrir',
	qs_admin_pictures_of: (name: string): string => `Fotos de la captura rápida de ${name}`,
	qs_admin_open_picture: (n: number): string =>
		`Abrir la foto ${formatCount(n, 'es')} en una pestaña nueva`,
	qs_admin_log_failed:
		'Captua no pudo registrar en Actividad del sistema que pediste abrir estas fotos, así que no las mostró. Vuelve a intentarlo.',
	qs_admin_open_error: 'Captua no pudo abrir estas fotos. Vuelve a intentarlo.',
	qs_admin_delete_question: (name: string, n: number): string =>
		n === 1
			? `¿Borrar del equipo la foto de la captura rápida de ${name}? No se puede deshacer.`
			: `¿Borrar del equipo las ${formatCount(n, 'es')} fotos de la captura rápida de ${name}? No se puede deshacer.`,
	qs_release_failed: 'Captua no pudo liberar las cámaras. Vuelve a intentarlo.'
};
