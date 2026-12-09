<script lang="ts">
	// The left sidebar's strip of icons (LeftSidebar.svelte): Info, Edit and,
	// for a role that takes part in review, Comments. Each button opens its
	// panel, or closes it when it is the one open; LeftSidebar keeps which
	// panel is open. The elements keep LeftSidebar's scope class.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';

	type Tab = 'info' | 'edit' | 'comments';

	let {
		activeTab,
		isExpanded,
		showsComments,
		toggleTab
	}: {
		activeTab: Tab;
		isExpanded: boolean;
		/** The Comments button: not for the testing account. */
		showsComments: boolean;
		toggleTab: (tab: Tab) => void;
	} = $props();
</script>

<div class="icon-strip s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar">
	<!-- Info -->
	<button
		class="strip-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
		class:active={activeTab === 'info' && isExpanded}
		onclick={() => toggleTab('info')}
		aria-label={$m.vol_tab_info}
		title={$m.vol_tab_info}
	>
		<svg
			class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			width="20"
			height="20"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
		>
			<circle
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				cx="12"
				cy="12"
				r="10"
			/><line
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				x1="12"
				y1="8"
				x2="12"
				y2="12"
			/><line
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				x1="12"
				y1="16"
				x2="12.01"
				y2="16"
			/>
		</svg>
	</button>

	<button
		class="strip-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
		class:active={activeTab === 'edit' && isExpanded}
		onclick={() => toggleTab('edit')}
		aria-label={$m.vol_tab_edit}
		title={$m.vol_tab_edit}
	>
		<svg
			class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			width="20"
			height="20"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
		>
			<path
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"
			/>
			<path
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"
			/>
		</svg>
	</button>

	{#if showsComments}
		<button
			class="strip-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			class:active={activeTab === 'comments' && isExpanded}
			onclick={() => toggleTab('comments')}
			aria-label={$m.vol_tab_comments}
			title={$m.vol_tab_comments}
		>
			<svg
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				width="20"
				height="20"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<path
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"
				/>
			</svg>
		</button>
	{/if}
</div>
