// English message catalogue, part `network`: the settings sections and
// Network, colour card shots, and the cameras' exposure settings. en.ts
// assembles the parts in order; this part is typed against `es/network.ts`, so
// a key missing from it or extra in it is a type error in `npm run check`.
//
// Version: 0.5.0

import type { network as networkEs } from '../es/network';
import { formatCount } from '../../format-count';

export const network: typeof networkEs = {
	// ── Settings sections and Network (NEH-253) ─────────────────────────────
	config_section_network: 'Network',
	config_sections_label: 'Settings sections',
	config_group_unit: 'Unit',
	config_subtitle_personal: "Your settings and the unit's network",
	network_connections_title: 'Connections',
	network_wifi_title: 'Wi-Fi',
	network_card_ethernet: 'Ethernet',
	network_card_wifi: 'Wi-Fi',
	network_card_named: (kind: string, device: string) => `${kind} (${device})`,
	network_badge_connected: 'Connected',
	network_badge_attention: 'Needs attention',
	network_badge_connecting: 'Connecting',
	network_badge_no_cable: 'No cable',
	network_badge_not_connected: 'Not connected',
	network_badge_not_available: 'Not available',
	network_badge_off: 'Off',
	network_badge_sign_in: 'Needs sign-in',
	network_badge_not_installed: 'Not installed',
	network_remote_title: 'Remote access',
	network_remote_desc: 'How the support team reaches this unit over the internet.',
	network_remote_not_connected:
		'Remote access is on but not connected. It connects again when the unit is online.',
	network_remote_off:
		'Remote access is turned off on this unit, so the support team cannot reach it.',
	network_remote_needs_login:
		'Remote access is installed but not signed in, so the support team cannot reach this unit. Ask whoever installed the unit.',
	network_remote_not_installed: 'Remote access is not installed on this unit.',
	network_remote_unavailable: 'The remote access service is not answering. Try again in a moment.',
	network_remote_warnings: (n: number) =>
		n === 1
			? 'Remote access reports 1 problem.'
			: `Remote access reports ${formatCount(n, 'en')} problems.`,
	network_fact_name: 'Name',
	network_fact_addresses: 'Addresses',
	network_eth_empty:
		'Plug in a network cable to use a wired connection. When a cable is available it is the recommended option: it is steadier than Wi-Fi and needs no password.',
	network_wifi_empty_can: 'Join a network from the list below.',
	network_wifi_empty_ro: 'The unit is not connected to any Wi-Fi network.',
	network_fact_network: 'Network',
	network_fact_wired: 'Wired',
	network_fact_signal: 'Signal',
	network_fact_ip: 'IP address',
	network_fact_gateway: 'Gateway',
	network_fact_dns: 'DNS',
	network_fact_mac: 'MAC address',
	network_fact_none: 'None',
	network_signal_value: (percent: number, word: string) => `${percent}% (${word})`,
	network_signal_strong: 'strong',
	network_signal_good: 'good',
	network_signal_fair: 'fair',
	network_signal_weak: 'weak',
	network_signal_label: (percent: number) => `Signal ${percent}%`,
	network_warn_try: (text: string) => `What to try: ${text}`,
	network_warn_no_connection_title: 'No network connection.',
	network_warn_no_connection_body:
		'The unit is not connected by cable or by Wi-Fi. Capturing and reviewing still work.',
	network_warn_no_connection_try: 'Plug in a network cable, or join a Wi-Fi network below.',
	network_warn_no_address_title: 'Connected, but no IP address.',
	network_warn_no_address_body:
		'The network accepted the unit but did not give it an address, so nothing can reach it and it cannot reach anything.',
	network_warn_no_address_try: (wifi: boolean): string =>
		wifi
			? 'Forget the network and join it again. If that does not help, ask whoever manages the network whether it limits or registers devices, and give them the MAC address on this card.'
			: 'Unplug the cable and plug it in again. If that does not help, ask whoever manages the network whether it limits or registers devices, and give them the MAC address on this card.',
	network_warn_link_local_only_title: 'Only a local address.',
	network_warn_link_local_only_body:
		'No device on this network handed out an address, so the unit made one up (169.254…). Only a computer on the same local network can reach it.',
	network_warn_link_local_only_try: (wifi: boolean): string =>
		wifi
			? 'Forget the network and join it again. If that does not help, ask whoever manages the network.'
			: 'Check that the cable goes to a network socket or router that is switched on. If it does, ask whoever manages the network.',
	network_warn_no_gateway_title: 'No gateway.',
	network_warn_no_gateway_body:
		'The unit has an address but no route out of this network. Devices on the same network can open Captua; the unit cannot reach the internet.',
	network_warn_no_gateway_try: (wifi: boolean): string =>
		wifi
			? 'Forget the network and join it again. If the gateway is still missing, ask whoever manages the network.'
			: 'Unplug the cable and plug it in again. If the gateway is still missing, ask whoever manages the network.',
	network_warn_no_dns_title: 'No DNS server.',
	network_warn_no_dns_body:
		'The unit is on the network but cannot look up names such as github.com, so the offsite copy and sending to Fisqua cannot work.',
	network_warn_no_dns_try: (wifi: boolean): string =>
		wifi
			? 'Forget the network and join it again. If that does not help, ask whoever manages the network.'
			: 'Unplug the cable and plug it in again. If that does not help, ask whoever manages the network.',
	network_warn_other_title: 'The connection has a problem.',
	network_readonly:
		'You can see the network state. Administrators and operators can join and forget networks.',
	network_not_permitted_notice:
		"This unit's system does not allow Captua to change the network, so joining and forgetting networks are not offered. To fix this, update Captua, or ask whoever installed the unit.",
	network_not_available:
		'Network settings are not available on this device. They work only on a Captua unit, not on a development machine.',
	network_service_unavailable:
		"The unit's network service is not answering. Try again in a moment.",
	network_err_read: 'Captua could not read the network state.',
	network_err_wifi: 'Captua could not read the list of Wi-Fi networks.',
	network_no_wifi_device: 'This unit has no Wi-Fi device.',
	network_wifi_list_title: 'Wi-Fi networks',
	network_wifi_list_desc: 'Networks in range of the unit. Choose one to join it.',
	network_wifi_list_desc_ro: 'Networks in range of the unit.',
	network_refreshing: 'Refreshing…',
	network_not_rescanned:
		"This unit's system does not allow Captua to scan again, so the list shows the networks found last.",
	network_wifi_none: 'No Wi-Fi networks in range.',
	network_kind_open: 'Open',
	network_kind_password: 'Password',
	network_kind_enterprise: 'Institutional sign-in',
	network_saved_mark: 'Saved',
	network_connected_mark: '✓ Connected',
	network_join: 'Join',
	network_join_aria: (ssid: string) => `Join ${ssid}`,
	network_saved_title: 'Saved networks',
	network_saved_desc: 'The unit joins these by itself when they are in range.',
	network_saved_desc_forget:
		'The unit joins these by itself when they are in range. Forgetting a network deletes its password from the unit.',
	network_saved_none: 'No saved networks.',
	network_saved_active: 'Connected now',
	network_saved_in_range: 'In range',
	network_saved_out_of_range: 'Not in range',
	network_saved_meta: (kind: string, where: string) => `${kind} · ${where}`,
	network_forget: 'Forget',
	network_forget_aria: (ssid: string) => `Forget ${ssid}`,
	network_forgetting: 'Forgetting…',
	network_forget_active_title: (ssid: string) => `Forget ${ssid}?`,
	network_forget_active_body:
		'The unit is connected to this network now. Forgetting it disconnects the unit from it and deletes its password from the unit.',
	network_forget_active_confirm: 'Forget and disconnect',
	network_forget_not_permitted: "This unit's system did not allow Captua to forget the network.",
	network_forget_gone: 'This network had already been forgotten.',
	network_forget_failed: 'Captua could not forget the network. Try again.',
	network_join_title: (ssid: string) => `Join ${ssid}`,
	network_join_open_body: 'This network is open: it needs no password.',
	network_join_password_body: 'This network needs a password.',
	network_join_enterprise_body:
		"This network asks for your institution's sign-in. Your institution's instructions for this network give the details.",
	network_password_placeholder: 'Network password',
	network_enterprise_password_placeholder: 'Your institutional password',
	network_password_note:
		'The password is saved on this unit. Anyone with administrator access to the unit can read it.',
	network_username_hint: 'Usually your full institutional address.',
	network_server_label: 'Sign-in server name',
	network_server_hint:
		'The unit checks that the server it talks to has this name before it sends your password.',
	network_more_options: 'More options',
	network_outer_identity: 'Outer identity',
	network_outer_identity_hint: 'Leave blank unless your institution asks for one.',
	network_method: 'Method',
	network_method_peap: 'PEAP with MSCHAPv2 (most common)',
	network_method_ttls_pap: 'TTLS with PAP',
	network_method_ttls_mschapv2: 'TTLS with MSCHAPv2',
	network_joining_title: (ssid: string) => `Joining ${ssid}`,
	network_joining_body:
		'Connecting and asking the network for an address. This can take a few minutes.',
	network_joining_no_answer: 'The unit is not answering yet. It may be changing network.',
	network_joined_title: (ssid: string) => `Joined ${ssid}`,
	network_joined_body: 'The unit is connected.',
	network_joined_address: (address: string) =>
		`The unit is connected and has the address ${address}.`,
	network_joined_saved: 'The network is saved: the unit joins it by itself when it is in range.',
	network_failed_title: (ssid: string) => `Could not join ${ssid}`,
	network_fail_wrong_password:
		'The password was not accepted. Check it, including capital letters, and try again.',
	network_fail_wrong_credentials:
		'The username or password was not accepted. Check both; many institutions ask for the full address, such as name@example.edu.',
	network_fail_server_name_mismatch:
		"The sign-in server's name does not match the name you entered. Check the server name in your institution's instructions for this network.",
	network_fail_server_names: (names: string) => `The server gave these names: ${names}.`,
	network_fail_server_not_trusted:
		"This unit does not trust the sign-in server's certificate. Check the server name; if it is right, ask your institution's IT staff which certificate the network uses.",
	network_fail_timeout:
		'The network did not answer in time. Move the unit closer to the access point, or try again in a minute.',
	network_fail_not_permitted:
		'The unit\'s system did not allow the change. Restart the unit and try again; if it happens again, press "Report a problem". Sending the report needs an internet connection.',
	network_fail_failed:
		'The unit could not join the network. Try again; if it happens again, press "Report a problem". Sending the report needs an internet connection.',
	network_restored_true: 'The unit went back to the Wi-Fi network it was on before.',
	network_restored_false: 'The unit could not go back to the Wi-Fi network it was on before.',
	network_lost_title: 'Captua cannot reach the unit',
	network_lost_body:
		"The unit has stopped answering. It may now be on another network. On the unit's own screen, open Settings, then Network, to see which network it is on.",
	network_refusal_ssid_invalid:
		"This network's name cannot be used: it must be 1 to 32 characters long, without line breaks.",
	network_refusal_password_required: 'Enter the password.',
	network_refusal_password_invalid: 'The password cannot contain a line break.',
	network_refusal_password_length: 'A Wi-Fi password has 8 to 63 characters.',
	network_refusal_identity_required: 'Enter your username.',
	network_refusal_identity_invalid: 'The username cannot contain a line break.',
	network_refusal_anonymous_identity_invalid: 'The outer identity cannot contain a line break.',
	network_refusal_method_required: 'Choose a method.',
	network_refusal_server_name_required: 'Enter the sign-in server name.',
	network_refusal_server_name_invalid:
		'Enter a server name such as radius.example.edu, not an IP address.',
	network_refusal_inner_method_invalid: 'PEAP works only with MSCHAPv2. Choose another method.',
	network_refusal_not_permitted: "This unit's system does not allow Captua to change the network.",
	network_refusal_join_in_progress:
		'The unit is already joining a network. Wait until it finishes and try again.',
	network_refusal_other: 'The unit did not accept the request. Check the fields and try again.',
	network_err_request: 'Captua could not reach the unit. Check the connection and try again.',
	network_ind_connected: 'Connected',
	network_ind_problem: 'Network problem',
	network_ind_offline: 'Offline',
	network_ind_label: (state: string, name: string | null, signal: number | null) =>
		name === null
			? state
			: signal === null
				? `${state} · ${name}`
				: `${state} · ${name} · signal ${signal}%`,
	network_ind_unknown: 'Network state unknown',
	network_ind_connecting: 'Connecting',
	network_stale: (time: string) =>
		`The network state could not be refreshed. What is shown is from the last successful read, at ${time}.`,
	network_unknown_title: 'Captua cannot tell how the join ended',
	network_unknown_body: 'Check the network state on this page to see which network the unit is on.',
	network_not_received_title: 'The unit did not receive the request',
	network_not_received_body: 'Press "Retry" to send it again.',

	// ── Colour card shots (NEH-340) ──────────────────────────────────────────
	cc_title: 'Color card',
	cc_heading: 'Take the color card shots',
	cc_reason_start:
		'This volume has no pages yet. Before capturing the first, take a shot of the color card with each camera.',
	cc_reason_begun_without:
		'This volume already has pages, but no color card shots. Take them now with each camera.',
	cc_reason_settings_changed:
		'The camera settings were changed after the last color card shots. Take them again with each camera.',
	cc_how:
		'Place the card under each camera, under the same light as the pages, and take a shot of it.',
	cc_take: 'Take shot',
	cc_take_again: 'Take again',
	cc_taking: 'Taking the shot…',
	cc_no_shot: 'No shot yet',
	// A camera on automatic exposure (NEH-412): named, with what is automatic;
	// the shots are not refused.
	cc_exposure_automatic: (camera: string, settings: string, n: number) =>
		`${camera}: ${settings} ${n === 1 ? 'is' : 'are'} on automatic, so the camera may use a different exposure for this shot and for the pages.`,
	cc_shot_raw: 'The shot was saved. It is a RAW file and cannot be shown here.',
	cc_shot_unshown: 'The shot was saved, but Captua could not show it here.',
	cc_shot_alt: (camera: string) => `Color card shot from ${camera}`,
	cc_continue: 'Continue',
	cc_skip: 'Skip',
	cc_skip_title: 'Skip the color card shots?',
	cc_skip_body: 'Captua will put a mark on this volume saying that it has no color card shots.',
	cc_skip_confirm: 'Skip the shots',
	cc_discard_title: 'Discard the photos from this attempt?',
	cc_discard_body:
		'Captua deletes the photos you took in this attempt. The color card photos stay on record as skipped.',
	cc_discard_confirm: 'Discard the photos',
	cc_discard_keep: 'Keep the photos',
	cc_opening: 'Captua is preparing the color card shots…',
	cc_needed: 'Take or skip the color card shots before capturing.',
	cc_err_camera_busy: 'This camera is taking another shot. Wait a moment and try again.',
	cc_err_not_connected: (camera: string) =>
		`Captua cannot reach ${camera}. Check its cable and try again.`,
	cc_err_capture_failed: (camera: string) =>
		`No shot was taken with ${camera}. Try that camera again.`,
	cc_err_set_gone:
		'These color card shots were already taken or skipped on another screen. This screen now shows what the unit holds.',
	cc_err_first_set:
		'Captua cannot cancel, because this volume has no earlier color card photos to go back to. Take the photos or skip them.',
	cc_err_shots_missing: 'Before you continue, take a shot with each camera.',
	cc_err_volume_gone: 'This volume is no longer on the unit.',
	cc_err_timeout:
		'Captua did not get the result of the shot in time. This screen now shows what the unit holds.',
	cc_err_unread: 'Captua could not read the color card shots of this volume.',
	cc_err_failed: 'The request did not go through. Try again.',
	cc_err_busy: 'Wait for the capture in progress to finish, then try again.',
	cc_flag_none: 'No color card shots',
	cc_flag_skipped: 'Color card shots skipped',
	cc_flag_title:
		'Captua sends this volume to Fisqua with a mark saying that it has no color card shots.',
	cc_sets_open: 'Color card shots',
	cc_sets_title: 'Color card shots',
	cc_sets_empty: 'This volume has no color card shots.',
	cc_set_heading: (n: number, date: string) => `Set ${n} · ${date}`,
	cc_set_by: (name: string) => `By ${name}`,
	cc_outcome_taken: 'Taken',
	cc_outcome_skipped: 'Skipped',
	cc_outcome_open: 'Not finished',
	cc_shot_camera: (n: number) => `Camera ${n}`,
	cc_delivery_sent: 'Sent offsite',
	cc_delivery_waiting: 'Waiting to be sent offsite',
	cc_delivery_waiting_because: (reason: string) => `Waiting to be sent offsite: ${reason}`,
	cc_delivery_undeliverable: (reason: string) => `Cannot be sent offsite: ${reason}`,
	cc_reason_staging_failed: 'a file could not be prepared for the upload',
	cc_reason_file_unstable: 'a file was still being written',
	cc_reason_listed_without_sha1: 'the offsite copy lists a file without a checksum to compare',
	cc_reason_unverified: 'the copy of a file could not be checked yet',
	cc_reason_file_missing: 'a shot file is missing on the unit',
	cc_reason_upload_refused: 'the offsite copy refused a shot',
	cc_setting_label: 'Ask for color card shots',
	cc_setting_desc:
		'When this is on, the capture screen asks for a shot of the color card with each camera at the start of each volume and whenever the camera settings are changed. Captua sends volumes captured while it is off to Fisqua with a mark saying that they have no color card shots.',
	cc_setting_error: 'Captua could not save the change. Try again.',

	// ── Settings > Cameras, "Exposure" (NEH-346): the white balance, ISO,
	// shutter speed and aperture Captua sets on both cameras. Camera names
	// are the cameras', not the pages'. exposure_names writes a list of
	// settings inside a sentence.
	exposure_setting_title: 'Exposure',
	exposure_setting_desc:
		'The white balance, ISO, shutter speed and aperture that Captua sets on both cameras when it opens them. If you choose "Left to the camera", Captua does not change that value.',
	exposure_setting_not_set: 'No exposure has been chosen yet: each camera keeps its own settings.',
	exposure_white_balance: 'White balance',
	exposure_iso: 'ISO',
	exposure_shutter_speed: 'Shutter speed',
	exposure_aperture: 'Aperture',
	exposure_left_to_camera: 'Left to the camera',
	exposure_save: 'Save',
	exposure_saved: 'Exposure saved. Captua has set these values on the cameras that are open.',
	exposure_save_failed: 'The exposure could not be saved. Try again.',
	exposure_read_failed: 'Captua could not read the exposure settings.',
	exposure_refused: 'A value is not one the cameras offer. Choose the values again from the lists.',
	exposure_no_choices:
		"Captua has not read the cameras' choices yet. Open the capture screen, then come back here.",
	exposure_unsupported:
		'Captua cannot set the exposure of these cameras yet: each camera keeps its own settings.',
	exposure_camera_left: 'Left camera',
	exposure_camera_right: 'Right camera',
	exposure_camera_n: (n: number) => `Camera ${n}`,
	exposure_camera_not_read: "Captua has not read this camera's settings yet.",
	exposure_camera_differs: (settings: string) => `Not the unit's choice: ${settings}.`,
	exposure_camera_unconfirmed: (settings: string) =>
		`Captua could not set these values: ${settings}.`,
	// A setting the camera chooses itself, in the line of values read from it
	// (NEH-519). exposure_auto_value stands in a row that names its setting.
	exposure_auto_white_balance: 'Auto white balance',
	exposure_auto_iso: 'Auto ISO',
	exposure_auto_shutter: 'Auto shutter speed',
	exposure_auto_aperture: 'Auto aperture',
	exposure_auto_shutter_aperture: 'Auto shutter and aperture',
	exposure_auto_value: 'Automatic',
	// The same in the Compact capture screen's rail, one line of about 13
	// characters each.
	exposure_short_white_balance: 'Auto WB',
	exposure_short_iso: 'Auto ISO',
	exposure_short_shutter: 'Auto shutter',
	exposure_short_aperture: 'Auto aperture',
	exposure_short_shutter_aperture: 'Auto exp.',
	// White balance or ISO left to cameras that read it as automatic (NEH-513);
	// `n` counts the settings named.
	exposure_stays_automatic: (settings: string, n: number) =>
		`${n === 1 ? 'This stays' : 'These stay'} on automatic on the cameras: ${settings}. The cameras choose their own value for every picture, so the pages can differ in brightness and color.`,
	exposure_names: (keys: string[]) => {
		const names = keys.map(
			(k) =>
				({
					white_balance: 'white balance',
					iso: 'ISO',
					shutter_speed: 'shutter speed',
					aperture: 'aperture'
				})[k] ?? k
		);
		return names.length <= 1
			? (names[0] ?? '')
			: `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
	}
};
