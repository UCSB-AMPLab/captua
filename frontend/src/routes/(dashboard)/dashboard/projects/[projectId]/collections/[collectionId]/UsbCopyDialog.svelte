<script lang="ts">
	// Copies a testing volume's pictures to a USB drive: the shared dialog
	// ($lib/components/UsbCopyDialog.svelte) with this volume's requests. The
	// drives come from GET /system/testing/usb, whose `active` copy is
	// followed when it is this volume's and makes the unit busy otherwise;
	// Copy starts POST /collections/{id}/usb-copy, and the dialog polls the
	// job's status.
	//
	// A job that ends `done` names the folder it wrote on the drive, and the
	// number of pictures it left out when there are any. It adds that the
	// drive can be removed only when the status carries no error and says the
	// drive was unmounted; otherwise the folder line stands alone. A job that
	// ends `failed`, or a refusal of the start, shows the message for its code
	// (testing-space.ts).
	//
	// Version: 0.5.0

	import { collectionsApi, systemApi, type UsbCopyStatus } from '$lib/api';
	import type { Messages } from '$lib/i18n';
	import { usbFailureText } from '$lib/testing-space';
	import SharedUsbCopyDialog from '$lib/components/UsbCopyDialog.svelte';

	let { collectionId, onClose }: { collectionId: number; onClose: () => void } = $props();

	async function listDrives() {
		const body = await systemApi.getTestingUsb();
		const active = body.active ?? null;
		const mine = active && active.collection_id === collectionId ? active.job_id : null;
		return { drives: body.drives, mine, busy: active !== null && mine === null };
	}

	function doneLines(status: UsbCopyStatus, msgs: Messages): string[] {
		const skipped =
			(status.skipped?.not_regular ?? 0) +
			(status.skipped?.outside ?? 0) +
			(status.skipped?.missing ?? 0);
		const lines = [msgs.testing_usb_done(status.folder)];
		if (skipped > 0) lines.push(msgs.testing_usb_skipped(skipped));
		if (status.error === null && status.unmounted) lines.push(msgs.testing_usb_safe);
		return lines;
	}
</script>

<SharedUsbCopyDialog
	key={collectionId}
	{listDrives}
	start={(device) => collectionsApi.startUsbCopy(collectionId, device)}
	status={(jobId) => collectionsApi.getUsbCopyStatus(collectionId, jobId)}
	{doneLines}
	failureText={usbFailureText}
	{onClose}
/>
