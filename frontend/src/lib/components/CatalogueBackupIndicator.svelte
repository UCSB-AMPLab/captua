<script lang="ts">
	// Sidebar indicator of the offsite catalogue copy (NEH-266).
	//
	// Reads the shared catalogue-backup store and shows one of the levels from
	// classifySnapshot (`local` in a mode that takes no dump, NEH-319), re-classified as the clock moves, or "could not
	// check" when the request failed, timed out or could not be refreshed. It
	// shows nothing until the first answer arrives, so it never claims a state
	// the backend has not reported (NEH-138).
	//
	// `href` is the Configuración section; the layout passes it only to roles
	// that can open Configuración, and the others get the same pill without a
	// link.
	//
	// Version: 0.5.0
	import { m, locale } from '$lib/i18n';
	import { catalogueBackupNow } from '$lib/stores/catalogueBackup';
	import {
		classifySnapshot,
		dayRelation,
		formatBackupDate,
		type BackupLevel
	} from '$lib/catalogue-backup';

	let { expanded = true, href = null }: { expanded?: boolean; href?: string | null } = $props();

	let view = $derived.by((): { level: BackupLevel; text: string } | null => {
		const { snapshot, now: nowMs } = $catalogueBackupNow;
		const result = classifySnapshot(snapshot, nowMs);
		if (!result) return null;
		const { level, verifiedAt } = result;
		const now = new Date(nowMs);
		switch (level) {
			case 'off':
				return { level, text: $m.backup_ind_off };
			case 'local':
				return { level, text: $m.backup_ind_local };
			case 'unknown':
				return { level, text: $m.backup_ind_unknown };
			case 'overdue':
				if (!verifiedAt) return { level, text: $m.backup_ind_never };
				return {
					level,
					text: $m.backup_ind_stale(
						dayRelation(verifiedAt, now),
						formatBackupDate(verifiedAt, now, $locale)
					)
				};
			case 'late':
				return {
					level,
					text: $m.backup_ind_stale(
						dayRelation(verifiedAt!, now),
						formatBackupDate(verifiedAt!, now, $locale)
					)
				};
			case 'current':
				return {
					level,
					text: $m.backup_ind_current(
						dayRelation(verifiedAt!, now),
						formatBackupDate(verifiedAt!, now, $locale)
					)
				};
		}
	});
</script>

{#if view}
	<svelte:element
		this={href ? 'a' : 'div'}
		href={href ?? undefined}
		class="backup-pill level-{view.level} s-catalogue-backup-indicator"
		class:collapsed={!expanded}
		data-level={view.level}
		title={!expanded ? view.text : undefined}
	>
		<span class="dot s-catalogue-backup-indicator" aria-hidden="true"></span>
		{#if expanded}
			<span class="text s-catalogue-backup-indicator">{view.text}</span>
		{:else}
			<span class="sr-only s-catalogue-backup-indicator">{view.text}</span>
		{/if}
	</svelte:element>
{/if}
