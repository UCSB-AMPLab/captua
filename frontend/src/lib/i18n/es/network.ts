// Spanish message catalogue, part `network`: the settings sections and
// Network, colour card shots, and the cameras' exposure settings. es.ts
// assembles the parts in order, and `en/network.ts` is typed against this
// part.
//
// Version: 0.5.0

import { formatCount } from '../../format-count';

export const network = {
	// ── Settings sections and Network (NEH-253) ─────────────────────────────
	// Provisional Spanish, to be reviewed.
	config_section_network: 'Red',
	config_sections_label: 'Secciones de la configuración',
	config_group_unit: 'Equipo',
	config_subtitle_personal: 'Tu configuración y la red del equipo',
	network_connections_title: 'Conexiones',
	network_wifi_title: 'Wi-Fi',
	network_card_ethernet: 'Ethernet',
	network_card_wifi: 'Wi-Fi',
	network_card_named: (kind: string, device: string) => `${kind} (${device})`,
	network_badge_connected: 'Conectado',
	network_badge_attention: 'Requiere atención',
	network_badge_connecting: 'Conectando',
	network_badge_no_cable: 'Sin cable',
	network_badge_not_connected: 'Sin conexión',
	network_badge_not_available: 'No disponible',
	network_badge_off: 'Desactivado',
	network_badge_sign_in: 'Falta iniciar sesión',
	network_badge_not_installed: 'No instalado',
	network_remote_title: 'Acceso remoto',
	network_remote_desc:
		'Con el acceso remoto, el soporte técnico puede conectarse a este equipo por internet.',
	network_remote_not_connected:
		'El acceso remoto está activado, pero no está conectado. Se vuelve a conectar cuando el equipo tenga conexión a internet.',
	network_remote_off:
		'El acceso remoto está desactivado en este equipo, así que el soporte técnico no puede conectarse.',
	network_remote_needs_login:
		'El acceso remoto está instalado, pero falta iniciar sesión, así que el soporte técnico no puede conectarse. Pregúntale a quien instaló el equipo.',
	network_remote_not_installed: 'El acceso remoto no está instalado en este equipo.',
	network_remote_unavailable:
		'El servicio de acceso remoto no responde. Intenta de nuevo en un momento.',
	network_remote_warnings: (n: number) =>
		n === 1
			? 'El acceso remoto reporta 1 problema.'
			: `El acceso remoto reporta ${formatCount(n, 'es')} problemas.`,
	network_fact_name: 'Nombre',
	network_fact_addresses: 'Direcciones',
	network_eth_empty:
		'Para usar una conexión por cable, conecta un cable de red al equipo. Si hay un cable disponible, es la mejor opción: la conexión por cable es más estable que el Wi-Fi y no necesita contraseña.',
	network_wifi_empty_can: 'Elige una red de la lista de abajo para conectar el equipo.',
	network_wifi_empty_ro: 'El equipo no está conectado a ninguna red Wi-Fi.',
	network_fact_network: 'Red',
	network_fact_wired: 'Por cable',
	network_fact_signal: 'Señal',
	network_fact_ip: 'Dirección IP',
	network_fact_gateway: 'Puerta de enlace',
	network_fact_dns: 'DNS',
	network_fact_mac: 'Dirección MAC',
	network_fact_none: 'No hay',
	network_signal_value: (percent: number, word: string) => `${percent}% (${word})`,
	network_signal_strong: 'fuerte',
	network_signal_good: 'buena',
	network_signal_fair: 'regular',
	network_signal_weak: 'débil',
	network_signal_label: (percent: number) => `Señal ${percent}%`,
	network_warn_try: (text: string) => `Qué puedes hacer: ${text}`,
	network_warn_no_connection_title: 'Sin conexión de red.',
	network_warn_no_connection_body:
		'El equipo no está conectado ni por cable ni por Wi-Fi. Puedes seguir capturando y revisando.',
	network_warn_no_connection_try:
		'Conecta un cable de red o elige una de las redes Wi-Fi de abajo.',
	network_warn_no_address_title: 'Conectado, pero sin dirección IP.',
	network_warn_no_address_body:
		'La red aceptó el equipo, pero no le asignó una dirección. Sin ella, el equipo no se puede comunicar con ningún otro dispositivo, ni ningún dispositivo con él.',
	network_warn_no_address_try: (wifi: boolean): string =>
		wifi
			? 'Olvida la red y vuelve a conectar el equipo a ella. Si eso no funciona, pregúntale a quien administra la red si la red limita qué dispositivos se pueden conectar o exige registrarlos, y dale la dirección MAC que aparece en este recuadro.'
			: 'Desconecta el cable y vuelve a conectarlo. Si eso no funciona, pregúntale a quien administra la red si la red limita qué dispositivos se pueden conectar o exige registrarlos, y dale la dirección MAC que aparece en este recuadro.',
	network_warn_link_local_only_title: 'El equipo solo tiene una dirección local.',
	network_warn_link_local_only_body:
		'Ningún dispositivo de esta red le asignó una dirección, así que el equipo generó una por su cuenta (169.254…). Solo un computador conectado a la misma red local puede comunicarse con el equipo.',
	network_warn_link_local_only_try: (wifi: boolean): string =>
		wifi
			? 'Olvida la red y vuelve a conectar el equipo a ella. Si eso no funciona, pregúntale a quien administra la red.'
			: 'Revisa que el cable esté conectado a un punto de red o a un router encendido. Si es así, pregúntale a quien administra la red.',
	network_warn_no_gateway_title: 'Sin puerta de enlace.',
	network_warn_no_gateway_body:
		'El equipo tiene una dirección, pero no tiene cómo salir de esta red. Desde un dispositivo de la misma red se puede abrir Captua, pero el equipo no tiene acceso a internet.',
	network_warn_no_gateway_try: (wifi: boolean): string =>
		wifi
			? 'Olvida la red y vuelve a conectar el equipo a ella. Si sigue sin puerta de enlace, pregúntale a quien administra la red.'
			: 'Desconecta el cable y vuelve a conectarlo. Si sigue sin puerta de enlace, pregúntale a quien administra la red.',
	network_warn_no_dns_title: 'Sin servidor DNS.',
	network_warn_no_dns_body:
		'El equipo está conectado a la red, pero no puede ubicar sitios por su nombre (por ejemplo, github.com), así que la copia externa y el envío a Fisqua no funcionan.',
	network_warn_no_dns_try: (wifi: boolean): string =>
		wifi
			? 'Olvida la red y vuelve a conectar el equipo a ella. Si eso no funciona, pregúntale a quien administra la red.'
			: 'Desconecta el cable y vuelve a conectarlo. Si eso no funciona, pregúntale a quien administra la red.',
	network_warn_other_title: 'Hay un problema con la conexión.',
	network_readonly:
		'Puedes ver el estado de la red. Los administradores y los operarios pueden conectar el equipo a una red y olvidar redes.',
	network_not_permitted_notice:
		'El sistema de este equipo no le permite a Captua cambiar la red, así que desde aquí no puedes conectar el equipo a una red ni olvidar redes. Para corregirlo, actualiza Captua o pregúntale a quien instaló el equipo.',
	network_not_available:
		'La configuración de red no está disponible en este dispositivo. Solo funciona en un equipo Captua, no en una máquina de desarrollo.',
	network_service_unavailable:
		'El servicio de red del equipo no responde. Intenta de nuevo en un momento.',
	network_err_read: 'Captua no pudo leer el estado de la red.',
	network_err_wifi: 'Captua no pudo leer la lista de redes Wi-Fi.',
	network_no_wifi_device: 'Este equipo no tiene Wi-Fi.',
	network_wifi_list_title: 'Redes Wi-Fi',
	network_wifi_list_desc: 'Redes al alcance del equipo. Elige una para conectarlo.',
	network_wifi_list_desc_ro: 'Redes al alcance del equipo.',
	network_refreshing: 'Actualizando…',
	network_not_rescanned:
		'El sistema de este equipo no le permite a Captua volver a buscar redes, así que la lista muestra las redes que Captua encontró en la última búsqueda.',
	network_wifi_none: 'No hay redes Wi-Fi al alcance.',
	network_kind_open: 'Abierta',
	network_kind_password: 'Con contraseña',
	network_kind_enterprise: 'Con cuenta institucional',
	network_saved_mark: 'Guardada',
	network_connected_mark: '✓ Conectada',
	network_join: 'Conectar',
	network_join_aria: (ssid: string) => `Conectar a ${ssid}`,
	network_saved_title: 'Redes guardadas',
	network_saved_desc: 'El equipo se conecta automáticamente a estas redes cuando están al alcance.',
	network_saved_desc_forget:
		'El equipo se conecta automáticamente a estas redes cuando están al alcance. Al presionar "Olvidar", se borra del equipo la contraseña de esa red.',
	network_saved_none: 'No hay redes guardadas.',
	network_saved_active: 'Conectada ahora',
	network_saved_in_range: 'Al alcance',
	network_saved_out_of_range: 'Fuera de alcance',
	network_saved_meta: (kind: string, where: string) => `${kind} · ${where}`,
	network_forget: 'Olvidar',
	network_forget_aria: (ssid: string) => `Olvidar ${ssid}`,
	network_forgetting: 'Olvidando…',
	network_forget_active_title: (ssid: string) => `¿Olvidar ${ssid}?`,
	network_forget_active_body:
		'El equipo está conectado a esta red en este momento. Si la olvidas, se desconecta de ella y borra la contraseña guardada.',
	network_forget_active_confirm: 'Olvidar y desconectar',
	network_forget_not_permitted: 'El sistema de este equipo no le permitió a Captua olvidar la red.',
	network_forget_gone: 'Esta red ya no estaba guardada.',
	network_forget_failed: 'Captua no pudo olvidar la red. Intenta de nuevo.',
	network_join_title: (ssid: string) => `Conectar a ${ssid}`,
	network_join_open_body: 'Esta red es abierta: no necesita contraseña.',
	network_join_password_body: 'Esta red necesita contraseña.',
	network_join_enterprise_body:
		'Esta red pide iniciar sesión con tu cuenta institucional. Los datos que necesitas están en las instrucciones de tu institución para esta red.',
	network_password_placeholder: 'Contraseña de la red',
	network_enterprise_password_placeholder: 'Tu contraseña institucional',
	network_password_note:
		'La contraseña queda guardada en este equipo. Cualquier persona con acceso de administrador al equipo puede leerla.',
	network_username_hint: 'Por lo general, tu correo institucional completo.',
	network_server_label: 'Nombre del servidor de autenticación',
	network_server_hint:
		'Antes de enviar tu contraseña, el equipo verifica que el servidor con el que se comunica tenga este nombre.',
	network_more_options: 'Más opciones',
	network_outer_identity: 'Identidad anónima',
	network_outer_identity_hint: 'Déjala en blanco, a menos que tu institución te pida una.',
	network_method: 'Método',
	network_method_peap: 'PEAP con MSCHAPv2 (el más común)',
	network_method_ttls_pap: 'TTLS con PAP',
	network_method_ttls_mschapv2: 'TTLS con MSCHAPv2',
	network_joining_title: (ssid: string) => `Conectando a ${ssid}`,
	network_joining_body:
		'El equipo se está conectando y le pide una dirección a la red. Puede tardar unos minutos.',
	network_joining_no_answer: 'El equipo todavía no responde. Puede estar cambiando de red.',
	network_joined_title: (ssid: string) => `Conectado a ${ssid}`,
	network_joined_body: 'El equipo está conectado.',
	network_joined_address: (address: string) =>
		`El equipo está conectado y tiene la dirección ${address}.`,
	network_joined_saved:
		'La red quedó guardada: el equipo se conectará automáticamente a ella cuando esté al alcance.',
	network_failed_title: (ssid: string) => `No se pudo conectar a ${ssid}`,
	network_fail_wrong_password:
		'La red no aceptó la contraseña. Revísala (fíjate en las mayúsculas y minúsculas) y vuelve a intentarlo.',
	network_fail_wrong_credentials:
		'La red no aceptó el usuario o la contraseña. Revisa los dos; muchas instituciones piden el correo completo, como nombre@ejemplo.edu.',
	network_fail_server_name_mismatch:
		'El servidor de autenticación de esta red tiene un nombre distinto del que escribiste. Revisa el nombre del servidor en las instrucciones de tu institución para esta red.',
	network_fail_server_names: (names: string) =>
		`El servidor se identificó con estos nombres: ${names}.`,
	network_fail_server_not_trusted:
		'Este equipo no confía en el certificado del servidor de autenticación. Revisa el nombre del servidor; si es correcto, pregúntale al área de sistemas de tu institución qué certificado usa la red.',
	network_fail_timeout:
		'La red no respondió a tiempo. Acerca el equipo al punto de acceso o vuelve a intentarlo en un minuto.',
	network_fail_not_permitted:
		'El sistema del equipo no permitió el cambio. Reinicia el equipo y vuelve a intentarlo; si pasa otra vez, presiona "Reportar un problema". Para enviar el reporte se necesita conexión a internet.',
	network_fail_failed:
		'El equipo no pudo conectarse a la red. Vuelve a intentarlo; si pasa otra vez, presiona "Reportar un problema". Para enviar el reporte se necesita conexión a internet.',
	network_restored_true: 'El equipo volvió a conectarse a la red Wi-Fi que tenía antes.',
	network_restored_false: 'El equipo no pudo volver a conectarse a la red Wi-Fi que tenía antes.',
	network_lost_title: 'Captua no puede comunicarse con el equipo',
	network_lost_body:
		'El equipo dejó de responder. Puede que ahora esté en otra red. Para ver a qué red está conectado, ve a Configuración › Red en la pantalla del propio equipo.',
	network_refusal_ssid_invalid:
		'No se puede usar el nombre de esta red: debe tener entre 1 y 32 caracteres, sin saltos de línea.',
	network_refusal_password_required: 'Escribe la contraseña.',
	network_refusal_password_invalid: 'La contraseña no puede tener saltos de línea.',
	network_refusal_password_length: 'Una contraseña de Wi-Fi tiene entre 8 y 63 caracteres.',
	network_refusal_identity_required: 'Escribe tu usuario.',
	network_refusal_identity_invalid: 'El usuario no puede tener saltos de línea.',
	network_refusal_anonymous_identity_invalid:
		'La identidad anónima no puede tener saltos de línea.',
	network_refusal_method_required: 'Elige un método.',
	network_refusal_server_name_required: 'Escribe el nombre del servidor de autenticación.',
	network_refusal_server_name_invalid:
		'Escribe un nombre de servidor como radius.ejemplo.edu, no una dirección IP.',
	network_refusal_inner_method_invalid: 'PEAP solo funciona con MSCHAPv2. Elige otro método.',
	network_refusal_not_permitted: 'El sistema de este equipo no le permite a Captua cambiar la red.',
	network_refusal_join_in_progress:
		'El equipo ya se está conectando a una red. Espera a que termine y vuelve a intentarlo.',
	network_refusal_other:
		'El equipo no aceptó la solicitud. Revisa los campos y vuelve a intentarlo.',
	network_err_request:
		'Captua no pudo comunicarse con el equipo. Revisa la conexión y vuelve a intentarlo.',
	network_ind_connected: 'Conectado',
	network_ind_problem: 'Problema de red',
	network_ind_offline: 'Sin conexión de red',
	network_ind_label: (state: string, name: string | null, signal: number | null) =>
		name === null
			? state
			: signal === null
				? `${state} · ${name}`
				: `${state} · ${name} · señal ${signal}%`,
	network_ind_unknown: 'Estado de la red desconocido',
	network_ind_connecting: 'Conectando',
	network_stale: (time: string) =>
		`No se pudo actualizar el estado de la red. Lo que ves es de la última actualización: ${time}.`,
	network_unknown_title: 'Captua no pudo saber si el equipo se conectó',
	network_unknown_body:
		'Revisa el estado de la red en esta página para ver a qué red está conectado el equipo.',
	network_not_received_title: 'El equipo no recibió la solicitud',
	network_not_received_body: 'Presiona "Reintentar" para enviarla de nuevo.',

	// ── Colour card shots (NEH-340) ──────────────────────────────────────────
	cc_title: 'Tarjeta de color',
	cc_heading: 'Toma las fotos de la tarjeta de color',
	cc_reason_start:
		'Este volumen todavía no tiene páginas. Antes de capturar la primera, toma una foto de la tarjeta de color con cada cámara.',
	cc_reason_begun_without:
		'Este volumen ya tiene páginas, pero no tiene fotos de la tarjeta de color. Tómalas ahora con cada cámara.',
	cc_reason_settings_changed:
		'Después de las últimas fotos de la tarjeta de color se cambió la configuración de las cámaras. Tómalas de nuevo con cada cámara.',
	cc_how:
		'Pon la tarjeta de color bajo cada cámara, con la misma luz que usas para las páginas, y tómale una foto.',
	cc_take: 'Tomar foto',
	cc_take_again: 'Tomar de nuevo',
	cc_taking: 'Tomando la foto…',
	cc_no_shot: 'Todavía no hay foto',
	// A camera on automatic exposure (NEH-412): named, with what is automatic;
	// the shots are not refused.
	cc_exposure_automatic: (camera: string, settings: string, n: number) =>
		`${camera}: ${settings} ${n === 1 ? 'está' : 'están'} en automático, así que la cámara puede usar una exposición distinta para esta foto y para las páginas.`,
	cc_shot_raw: 'La foto quedó guardada. Es un archivo RAW y no se puede mostrar aquí.',
	cc_shot_unshown: 'La foto quedó guardada, pero Captua no pudo mostrarla aquí.',
	cc_shot_alt: (camera: string) => `Foto de la tarjeta de color tomada con ${camera}`,
	cc_continue: 'Continuar',
	cc_skip: 'Omitir',
	cc_skip_title: '¿Omitir las fotos de la tarjeta de color?',
	cc_skip_body:
		'Captua le pondrá a este volumen una marca que indica que no tiene fotos de la tarjeta de color.',
	cc_skip_confirm: 'Omitir las fotos',
	cc_discard_title: '¿Descartar las fotos de este intento?',
	cc_discard_body:
		'Captua borrará las fotos que tomaste en este intento. Las fotos de la tarjeta de color seguirán registradas como omitidas.',
	cc_discard_confirm: 'Descartar las fotos',
	cc_discard_keep: 'Conservar las fotos',
	cc_opening: 'Captua está preparando las fotos de la tarjeta de color…',
	cc_needed: 'Toma u omite las fotos de la tarjeta de color antes de capturar.',
	cc_err_camera_busy:
		'Esta cámara está tomando otra foto. Espera un momento y vuelve a intentarlo.',
	cc_err_not_connected: (camera: string) =>
		`Captua no puede comunicarse con ${camera}. Revisa el cable de la cámara y vuelve a intentarlo.`,
	cc_err_capture_failed: (camera: string) =>
		`No se tomó ninguna foto con ${camera}. Vuelve a intentarlo con esa cámara.`,
	cc_err_set_gone:
		'En otra pantalla ya se tomaron u omitieron estas fotos de la tarjeta de color. Esta pantalla muestra ahora lo que hay en el equipo.',
	cc_err_first_set:
		'Captua no puede cancelar, porque este volumen no tiene fotos anteriores de la tarjeta de color a las que volver. Toma las fotos u omítelas.',
	cc_err_shots_missing: 'Antes de continuar, toma una foto con cada cámara.',
	cc_err_volume_gone: 'Este volumen ya no está en el equipo.',
	cc_err_timeout:
		'Captua no recibió a tiempo el resultado de la foto. Esta pantalla muestra ahora lo que hay en el equipo.',
	cc_err_unread: 'Captua no pudo leer las fotos de la tarjeta de color de este volumen.',
	cc_err_failed: 'La solicitud no se completó. Vuelve a intentarlo.',
	cc_err_busy: 'Espera a que termine la captura en curso y vuelve a intentarlo.',
	cc_flag_none: 'Sin fotos de la tarjeta de color',
	cc_flag_skipped: 'Fotos de la tarjeta de color omitidas',
	cc_flag_title:
		'Captua envía este volumen a Fisqua con una marca que indica que no tiene fotos de la tarjeta de color.',
	cc_sets_open: 'Fotos de la tarjeta de color',
	cc_sets_title: 'Fotos de la tarjeta de color',
	cc_sets_empty: 'Este volumen no tiene fotos de la tarjeta de color.',
	cc_set_heading: (n: number, date: string) => `Grupo ${n} · ${date}`,
	cc_set_by: (name: string) => `Por ${name}`,
	cc_outcome_taken: 'Tomadas',
	cc_outcome_skipped: 'Omitidas',
	cc_outcome_open: 'Sin terminar',
	cc_shot_camera: (n: number) => `Cámara ${n}`,
	cc_delivery_sent: 'Enviadas a la copia externa',
	cc_delivery_waiting: 'Pendientes de envío a la copia externa',
	cc_delivery_waiting_because: (reason: string) =>
		`Pendientes de envío a la copia externa: ${reason}`,
	cc_delivery_undeliverable: (reason: string) =>
		`No se pueden enviar a la copia externa: ${reason}`,
	cc_reason_staging_failed: 'Captua no pudo preparar un archivo para el envío',
	cc_reason_file_unstable: 'un archivo todavía se estaba escribiendo',
	cc_reason_listed_without_sha1:
		'un archivo aparece en la copia externa sin checksum para compararlo',
	cc_reason_unverified: 'todavía no se pudo verificar la copia de un archivo',
	cc_reason_file_missing: 'falta en el equipo un archivo de las fotos',
	cc_reason_upload_refused: 'la copia externa rechazó una de las fotos',
	cc_setting_label: 'Pedir fotos de la tarjeta de color',
	cc_setting_desc:
		'Con esta opción activada, la pantalla de captura pide una foto de la tarjeta de color con cada cámara al empezar cada volumen y cada vez que se cambia la configuración de las cámaras. Captua envía a Fisqua los volúmenes que se capturen con la opción desactivada, con una marca que indica que no tienen fotos de la tarjeta de color.',
	cc_setting_error: 'Captua no pudo guardar el cambio. Vuelve a intentarlo.',

	// ── Settings > Cameras, "Exposure" (NEH-346): the white balance, ISO,
	// shutter speed and aperture Captua sets on both cameras. Camera names
	// are the cameras', not the pages'. exposure_names writes a list of
	// settings inside a sentence.
	exposure_setting_title: 'Exposición',
	exposure_setting_desc:
		'El balance de blancos, el ISO, la velocidad de obturación y la apertura que Captua fija en las dos cámaras al abrirlas. Si eliges "Lo decide la cámara", Captua no cambia ese valor.',
	exposure_setting_not_set:
		'Todavía no se ha elegido una exposición: cada cámara conserva su propia configuración.',
	exposure_white_balance: 'Balance de blancos',
	exposure_iso: 'ISO',
	exposure_shutter_speed: 'Velocidad de obturación',
	exposure_aperture: 'Apertura',
	exposure_left_to_camera: 'Lo decide la cámara',
	exposure_save: 'Guardar',
	exposure_saved:
		'Exposición guardada. Captua fijó estos valores en las cámaras que están abiertas.',
	exposure_save_failed: 'No se pudo guardar la exposición. Vuelve a intentarlo.',
	exposure_read_failed: 'Captua no pudo leer la configuración de exposición.',
	exposure_refused:
		'Uno de los valores no está entre las opciones de las cámaras. Vuelve a elegir los valores en las listas.',
	exposure_no_choices:
		'Captua todavía no ha leído las opciones de las cámaras. Abre la pantalla de captura y vuelve aquí.',
	exposure_unsupported:
		'Captua todavía no puede fijar la exposición de estas cámaras: cada cámara conserva su propia configuración.',
	exposure_camera_left: 'Cámara izquierda',
	exposure_camera_right: 'Cámara derecha',
	exposure_camera_n: (n: number) => `Cámara ${n}`,
	exposure_camera_not_read: 'Captua todavía no ha leído la configuración de esta cámara.',
	exposure_camera_differs: (settings: string) =>
		`No coincide con lo elegido para el equipo: ${settings}.`,
	exposure_camera_unconfirmed: (settings: string) =>
		`Captua no pudo fijar estos valores: ${settings}.`,
	// A setting the camera chooses itself, in the line of values read from it
	// (NEH-519). exposure_auto_value stands in a row that names its setting.
	exposure_auto_white_balance: 'Balance de blancos en automático',
	exposure_auto_iso: 'ISO en automático',
	exposure_auto_shutter: 'Obturación en automático',
	exposure_auto_aperture: 'Apertura en automático',
	exposure_auto_shutter_aperture: 'Obturación y apertura en automático',
	exposure_auto_value: 'En automático',
	// The same in the Compact capture screen's rail, one line of about 13
	// characters each.
	exposure_short_white_balance: 'Balance auto',
	exposure_short_iso: 'ISO auto',
	exposure_short_shutter: 'Obtur. auto',
	exposure_short_aperture: 'Apertura auto',
	exposure_short_shutter_aperture: 'Exp. auto',
	// White balance or ISO left to cameras that read it as automatic (NEH-513);
	// `n` counts the settings named.
	exposure_stays_automatic: (settings: string, n: number) =>
		`Las cámaras seguirán con ${n === 1 ? 'este ajuste' : 'estos ajustes'} en automático: ${settings}. Cada cámara ajusta ${n === 1 ? 'ese valor' : 'esos valores'} por su cuenta en cada foto, así que las páginas pueden salir con brillo y color distintos.`,
	exposure_names: (keys: string[]) => {
		const names = keys.map(
			(k) =>
				({
					white_balance: 'balance de blancos',
					iso: 'ISO',
					shutter_speed: 'velocidad de obturación',
					aperture: 'apertura'
				})[k] ?? k
		);
		if (names.length <= 1) return names[0] ?? '';
		// "e" before an /i/ sound: "balance de blancos e ISO".
		const last = names[names.length - 1];
		const conj = /^(i|hi)(?![aeou])/i.test(last) ? 'e' : 'y';
		return `${names.slice(0, -1).join(', ')} ${conj} ${last}`;
	}
};
