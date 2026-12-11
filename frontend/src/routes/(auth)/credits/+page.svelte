<script lang="ts">
	// Public credits page, linked from the first-run wizard's first step and
	// from the login page's footer (`?from=login`); "Back" returns there. Like
	// the wizard (/setup), it it sits in the (auth) group, which has no session guard, so
	// it opens before anyone has signed in.
	//
	// Version: 0.5.0

	import { page } from '$app/stores';
	import nehSeal from '$lib/assets/neh-preferred-seal-white.png';
	import amplUcsb from '$lib/assets/ampl-ucsb-white.png';
	import utHistory from '$lib/assets/ut-history.svg';
	import burdick from '$lib/assets/burdick.png';
	import neogranadina from '$lib/assets/neogranadina-white.png';
	// Encodes https://ampl.clair.ucsb.edu/project/digitization-toolkit, dark
	// modules #131110 on white, error correction M, quiet zone of 4 modules.
	// Regenerate with: npx qrcode@1.5.4 -t svg -e M -q 4 -d '#131110' -l '#ffffff' -o <file> <url>
	import qr from '$lib/assets/qr-digitization-toolkit.svg';

	// The credit text is English whatever the interface language, like the
	// start labels of the first-run wizard. Logos that are not white already are inverted
	// by `dark` so all five read the same on the dark ground.
	let back = $derived($page.url.searchParams.get('from') === 'login' ? '/login' : '/setup');

	const LOGOS: { src: string; alt: string; width: number; dark: boolean }[] = [
		{ src: nehSeal, alt: 'National Endowment for the Humanities', width: 150, dark: false },
		{
			src: amplUcsb,
			alt: 'AMPL, University of California, Santa Barbara',
			width: 110,
			dark: false
		},
		{
			src: utHistory,
			alt: 'Department of History, University of Texas at Austin',
			width: 160,
			dark: true
		},
		{ src: burdick, alt: 'Burdick Global Scholars Program', width: 110, dark: true },
		{ src: neogranadina, alt: 'Neogranadina', width: 140, dark: false }
	];

	// The unit is offline and its kiosk has no address bar or back button, so
	// the project page is offered as a QR code for a visitor's phone instead of
	// a link.
</script>

<div class="page s-routes-credits-page">
	<div class="top s-routes-credits-page">
		<h1 class="s-routes-credits-page">
			Credits<span lang="es" class="es s-routes-credits-page"> / Créditos</span>
		</h1>
		<a href={back} class="btn s-routes-credits-page"
			>Back / <span class="s-routes-credits-page" lang="es">Volver</span></a
		>
	</div>

	<div class="main s-routes-credits-page">
		<div class="body s-routes-credits-page" lang="en">
			<p class="s-routes-credits-page">
				Captua is developed by Adelaida Ávila, Juan Cobo Betancourt (grant PI), Jairo Melo Flórez,
				Santiago Muñoz Arbeláez (grant co-PI), Lucrezia Pograri, and Catalina Salguero at the
				Archives, Memory, and Preservation Lab of the University of California, Santa Barbara and at
				the University of Texas at Austin.
			</p>
			<p class="s-routes-credits-page">
				Captua has been made possible in part by a major grant from the National Endowment for the
				Humanities: Democracy demands wisdom. (NEH Award HAA-304052-25: "Digitization Toolkit: a
				Blueprint for Egalitarian Access to Technology in Low-Resource Environments".)
			</p>
			<p class="muted s-routes-credits-page">
				Any views, findings, conclusions, or recommendations expressed in this software do not
				necessarily represent those of the National Endowment for the Humanities.
			</p>
		</div>

		<figure class="scan s-routes-credits-page" lang="en">
			<img
				class="qr s-routes-credits-page"
				src={qr}
				alt="QR code for the Digitization Toolkit project page on the AMPL website"
			/>
			<figcaption class="s-routes-credits-page">
				Scan to learn more about the project on the AMPL website
			</figcaption>
		</figure>
	</div>

	<div class="logos s-routes-credits-page">
		{#each LOGOS as logo (logo.alt)}
			<div class="logo-box s-routes-credits-page" style:width="calc({logo.width} * var(--u))">
				<img class="s-routes-credits-page" src={logo.src} alt={logo.alt} class:invert={logo.dark} />
			</div>
		{/each}
	</div>
</div>
