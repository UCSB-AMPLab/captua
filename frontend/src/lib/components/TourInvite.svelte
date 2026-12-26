<script lang="ts">
	// The first-time dialog (NEH-95): asks an account that signs in for the
	// first time whether it wants the guided tours. "Take the tour" starts the
	// overview's; "Not now", Escape and a tap outside decline. The answer is
	// stored by $lib/tour, so the question is asked once.
	//
	// Version: 0.5.1

	import { m } from '$lib/i18n';
	import { tour } from '$lib/tour';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
</script>

<div class="ti-backdrop s-tour-invite" use:toBody use:dismissible={{ onDismiss: tour.decline }}>
	<div
		class="ti-card dialog-fit s-tour-invite"
		role="dialog"
		aria-modal="true"
		tabindex="-1"
		aria-labelledby="ti-title"
		aria-describedby="ti-body"
		use:trapFocus
	>
		<h2 class="ti-title s-tour-invite" id="ti-title">{$m.tour_invite_title}</h2>
		<p class="ti-body s-tour-invite" id="ti-body">{$m.tour_invite_body}</p>
		<div class="ti-actions s-tour-invite">
			<button class="btn btn-ghost s-tour-invite" onclick={tour.decline}
				>{$m.tour_invite_decline}</button
			>
			<button class="btn btn-primary s-tour-invite" data-autofocus onclick={tour.accept}
				>{$m.tour_invite_accept}</button
			>
		</div>
	</div>
</div>
