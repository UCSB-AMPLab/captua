<script lang="ts">
	// User management (/dashboard/users), admin only: the role guard in
	// `(dashboard)/+layout.svelte` redirects every other role. Search and
	// filters run client-side over the full list. Editing a user changes only
	// the role and the active flag; username and email are fixed at creation.
	// Set password (SetPasswordDialog) gives another user a new password; it is
	// offered on every row but the testing account's and the administrator's
	// own, whose password changes from the account menu with the current one.
	// On success a line on the page says so.
	// The backend refuses an administrator's change of their own role or
	// status and their own deletion, so the own row offers no Delete, and its
	// edit dialog shows the role and the status as they are, disabled, with a
	// line saying that another administrator makes these changes (NEH-451).
	// A refused edit, creation or deletion is shown in its dialog, which stays
	// open, in the interface's words (userRefusalText), never as the backend's
	// English text.
	// The Last sign-in column shows each account's last successful sign-in
	// (NEH-226), as a date and time in the interface language; Status keeps
	// meaning enabled or disabled.
	// Both dialogs keep the keyboard inside them (trapFocus, NEH-433). Create
	// starts in the Username field; Edit starts on the account status, or on
	// Cancel for one's own account. Edit and Delete are chosen in a row's
	// menu, which closes as they open, so they give the focus back to that
	// row's actions button.
	// The Quick scan column (NEH-354) holds a switch on each administrator's
	// and operator's row, the administrator's own included, and nothing on a
	// reviewer's or the testing account's: quick scan is theirs only. A
	// change is sent at once; one the backend refuses is undone and said.
	// A quick-scan-only account (role `quick_scan`, NEH-354) is created or
	// made from the edit dialog's fourth role, "Quick scan only"; it has no
	// switch, its role being the capability. When the edit dialog changes an
	// administrator or an operator into one on a unit paired with Fisqua, a
	// line under the roles says that the person will no longer be an
	// operator in Fisqua; an unpaired unit sends Fisqua no list of operators.
	// Whether the unit is paired is read from the unit's state (ensureUnit,
	// once per session), when the dialog first makes such a change.
	// The delete dialog says how many quick-scan pictures nobody collected the
	// person has on the unit, and in how many quick scans, read from the
	// administrator's list (GET /quick-scan/sessions) when the dialog opens:
	// they stay, under the person's username, until Captua removes them or an
	// administrator deletes them in Settings › Storage. When the list cannot
	// be read, the dialog shows no line about them.
	//
	// Version: 0.5.0

	import { onMount } from 'svelte';
	import { quickScanAdminApi, usersApi, type UserRead } from '$lib/api';
	import { m, locale, roleLabel } from '$lib/i18n';
	import { newUserBody, newUserFormError } from '$lib/user-form';
	import { dismissible, trapFocus } from '$lib/dialog';
	import { authStore } from '$lib/stores/auth';
	import { ensureUnit, pairedWithFisqua, setsUserPasswords, unitState } from '$lib/unit-mode';
	import { userRefusalText } from '$lib/user-refusal';
	import { formatApiDate } from '$lib/format-date';
	import SetPasswordDialog from './SetPasswordDialog.svelte';

	type UserRole = 'operator' | 'reviewer' | 'admin' | 'quick_scan';
	type UserStatus = 'active' | 'inactive';

	let users = $state<UserRead[]>([]);
	let isLoading = $state(true);
	let loadError = $state('');

	let searchQuery = $state('');
	let filterRole = $state<UserRole | ''>('');
	let filterStatus = $state<UserStatus | ''>('');

	let filteredUsers = $derived(
		users.filter((u) => {
			const matchSearch =
				!searchQuery ||
				u.username.toLowerCase().includes(searchQuery.toLowerCase()) ||
				(!!u.email && u.email.toLowerCase().includes(searchQuery.toLowerCase()));
			const matchRole = !filterRole || u.role === filterRole;
			const matchStatus = !filterStatus || (filterStatus === 'active' ? u.is_active : !u.is_active);
			return matchSearch && matchRole && matchStatus;
		})
	);

	let openMenuId = $state<number | null>(null);
	// The row's actions button that opened the menu, which takes the focus
	// back when an Edit or Delete dialog closes.
	let menuOpener: HTMLElement | null = null;
	let dropdownPos = $state({ top: 0, right: 0 });

	function handleOutsideClick(e: MouseEvent) {
		const target = e.target as HTMLElement;
		if (!target.closest('.actions-menu-wrapper')) {
			openMenuId = null;
		}
	}

	let showUserModal = $state(false);
	let isEditMode = $state(false);
	let editingUserId = $state<number | null>(null);

	let formUsername = $state('');
	let formEmail = $state('');
	let formPassword = $state('');
	let formConfirm = $state('');
	let formRole = $state<UserRole>('reviewer');
	let formIsActive = $state(true);

	let showPassword = $state(false);
	let showConfirm = $state(false);

	let formError = $state('');
	let isSaving = $state(false);

	let showDeleteModal = $state(false);
	let deletingUser = $state<UserRead | null>(null);
	let isDeleting = $state(false);
	let deleteError = $state('');
	// The person's uncollected quick-scan pictures, for the delete dialog; null while unknown or none.
	let deleteQuickScan = $state<{ pictures: number; sessions: number } | null>(null);

	function isOwnAccount(user: Pick<UserRead, 'id'> | null | undefined): boolean {
		return !!user && user.id === $authStore.user?.id;
	}

	// The edit dialog is for the administrator's own account: role and status are shown, disabled.
	let editingOwnAccount = $derived(isEditMode && editingUserId === $authStore.user?.id);

	// The edit dialog takes an administrator or an operator, who is on Fisqua's
	// operators list, out of it by making them a quick-scan-only account.
	let madeQuickScanOnly = $derived.by(() => {
		if (!isEditMode || formRole !== 'quick_scan') return false;
		const role = users.find((u) => u.id === editingUserId)?.role;
		return role === 'admin' || role === 'operator';
	});
	let leavesFisquaOperators = $derived(madeQuickScanOnly && pairedWithFisqua($unitState));
	// The unit's state is asked for only when the line could show.
	$effect(() => {
		if (madeQuickScanOnly) void ensureUnit();
	});

	// The user whose password the dialog sets, and the one whose was set last.
	let passwordUser = $state<UserRead | null>(null);
	let passwordSetFor = $state<string | null>(null);

	// Quick scan's switch: the user whose change is being sent, and a refused change.
	let quickScanSending = $state<number | null>(null);
	let quickScanError = $state('');

	function takesQuickScan(user: UserRead): boolean {
		return user.role === 'admin' || user.role === 'operator';
	}

	async function setQuickScan(user: UserRead, input: HTMLInputElement) {
		const enabled = input.checked;
		if (quickScanSending !== null) return;
		quickScanSending = user.id;
		quickScanError = '';
		try {
			const updated = await usersApi.setQuickScan(user.id, enabled);
			users = users.map((u) => (u.id === updated.id ? updated : u));
			// One's own switch shows or hides the Quick scan item at once.
			const own = authStore.getUser();
			if (own && own.id === updated.id) {
				authStore.setSession({ ...own, quick_scan: updated.quick_scan === true });
			}
		} catch (e) {
			console.error('[Users] Error changing quick scan:', e);
			quickScanError = $m.users_err_quick_scan;
			input.checked = !enabled;
		} finally {
			quickScanSending = null;
		}
	}

	function canSetPasswordOf(user: UserRead): boolean {
		const me = $authStore.user;
		return setsUserPasswords(me?.role) && user.role !== 'testing' && !isOwnAccount(user);
	}

	function openPasswordDialog(user: UserRead) {
		openMenuId = null;
		passwordSetFor = null;
		passwordUser = user;
	}

	onMount(() => {
		document.addEventListener('click', handleOutsideClick);
		loadUsers();
		return () => document.removeEventListener('click', handleOutsideClick);
	});

	async function loadUsers() {
		try {
			isLoading = true;
			loadError = '';
			users = await usersApi.list();
		} catch (err) {
			loadError = err instanceof Error ? err.message : $m.users_err_load;
			console.error('[Users] Error loading:', err);
		} finally {
			isLoading = false;
		}
	}

	function openCreateModal() {
		isEditMode = false;
		editingUserId = null;
		formUsername = '';
		formEmail = '';
		formPassword = '';
		formConfirm = '';
		formRole = 'reviewer';
		formIsActive = true;
		formError = '';
		showUserModal = true;
	}

	function openEditModal(user: UserRead) {
		openMenuId = null;
		isEditMode = true;
		editingUserId = user.id;
		formUsername = user.username;
		formEmail = user.email ?? '';
		formPassword = '';
		formConfirm = '';
		formRole = user.role as UserRole;
		formIsActive = user.is_active;
		formError = '';
		showUserModal = true;
	}

	async function handleSaveUser() {
		formError = '';
		if (isEditMode) await saveEditedUser();
		else await createUser();
	}

	// Edit: only the role and the active status can change, each sent only
	// when it changed, the role first.
	async function saveEditedUser() {
		if (!editingUserId) return;
		isSaving = true;
		try {
			const original = users.find((u) => u.id === editingUserId)!;
			if (formRole !== original.role) {
				await usersApi.updateRole(editingUserId, formRole);
			}
			if (formIsActive !== original.is_active) {
				await usersApi.setActive(editingUserId, formIsActive);
			}
			await loadUsers();
			showUserModal = false;
		} catch (err) {
			console.error('[Users] Error saving:', err);
			formError = userRefusalText(err, $m, $m.users_err_save);
		} finally {
			isSaving = false;
		}
	}

	// Create: the form is checked (newUserFormError), then sent.
	async function createUser() {
		const values = {
			username: formUsername,
			email: formEmail,
			password: formPassword,
			confirm: formConfirm,
			role: formRole
		};
		const invalid = newUserFormError(values, $m);
		if (invalid) {
			formError = invalid;
			return;
		}

		isSaving = true;
		try {
			await usersApi.create(newUserBody(values));
			await loadUsers();
			showUserModal = false;
		} catch (err) {
			console.error('[Users] Error creating:', err);
			formError = userRefusalText(err, $m, $m.users_err_create);
		} finally {
			isSaving = false;
		}
	}

	function openDeleteModal(user: UserRead) {
		openMenuId = null;
		deletingUser = user;
		deleteError = '';
		showDeleteModal = true;
		deleteQuickScan = null;
		void countQuickScan(user.id);
	}

	async function countQuickScan(userId: number) {
		try {
			const listed = await quickScanAdminApi.list();
			const own = listed.sessions.filter((s) => s.owner_id === userId);
			if (deletingUser?.id !== userId) return;
			deleteQuickScan = own.length
				? { pictures: own.reduce((n, s) => n + s.count, 0), sessions: own.length }
				: null;
		} catch (e) {
			console.error('[Users] Error reading the quick scans:', e);
		}
	}

	async function handleConfirmDelete() {
		if (!deletingUser) return;
		isDeleting = true;
		deleteError = '';
		try {
			await usersApi.delete(deletingUser.id);
			await loadUsers();
			showDeleteModal = false;
			deletingUser = null;
		} catch (err) {
			console.error('[Users] Error deleting:', err);
			deleteError = userRefusalText(err, $m, $m.users_err_delete);
		} finally {
			isDeleting = false;
		}
	}

	function roleBadgeStyle(role: string): string {
		const styles: Record<string, string> = {
			operator:
				'color: var(--color-primary); background: rgba(90,140,98,0.15); border-color: rgba(90,140,98,0.3)',
			reviewer:
				'color: var(--color-warning); background: rgba(208,154,68,0.15); border-color: rgba(208,154,68,0.3)',
			admin:
				'color: var(--color-secondary); background: rgba(150,177,240,0.15); border-color: rgba(150,177,240,0.3)',
			testing:
				'color: var(--color-light-grey); background: rgba(171,183,183,0.12); border-color: rgba(171,183,183,0.3)'
		};
		return styles[role] ?? '';
	}

	function getInitials(u: UserRead): string {
		return u.username.slice(0, 2).toUpperCase();
	}

	function avatarBg(role: string): string {
		const colors: Record<string, string> = {
			operator: 'rgba(90,140,98,0.4)',
			reviewer: 'rgba(188,130,60,0.4)',
			admin: 'rgba(150,177,240,0.3)'
		};
		return colors[role] ?? 'rgba(171,183,183,0.2)';
	}

	function formatDate(iso?: string): string {
		if (!iso) return '—';
		return new Date(iso).toLocaleDateString($locale, {
			day: '2-digit',
			month: 'short',
			year: 'numeric'
		});
	}

	function formatSignIn(iso: string): string {
		return formatApiDate(iso, $locale, {
			day: '2-digit',
			month: 'short',
			year: 'numeric',
			hour: '2-digit',
			minute: '2-digit'
		});
	}

	let ROLES: { value: UserRole; label: string; desc: string }[] = $derived([
		{ value: 'reviewer', label: $m.role_reviewer, desc: $m.role_reviewer_desc },
		{ value: 'operator', label: $m.role_operator, desc: $m.role_operator_desc },
		{ value: 'admin', label: $m.role_admin, desc: $m.role_admin_desc },
		{ value: 'quick_scan', label: $m.role_quick_scan, desc: $m.role_quick_scan_desc }
	]);
</script>

<div class="page s-routes-dashboard-users-page">
	<!-- Header -->
	<div class="page-header s-routes-dashboard-users-page">
		<div class="s-routes-dashboard-users-page">
			<h1 class="page-title s-routes-dashboard-users-page">{$m.users_title}</h1>
			<p class="page-subtitle s-routes-dashboard-users-page">{$m.users_subtitle}</p>
		</div>
		<button class="btn-primary s-routes-dashboard-users-page" onclick={openCreateModal}>
			<svg
				class="s-routes-dashboard-users-page"
				width="15"
				height="15"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2.5"
			>
				<line class="s-routes-dashboard-users-page" x1="12" y1="5" x2="12" y2="19" /><line
					class="s-routes-dashboard-users-page"
					x1="5"
					y1="12"
					x2="19"
					y2="12"
				/>
			</svg>
			{$m.users_new}
		</button>
	</div>

	{#if passwordSetFor}
		<p class="page-notice s-routes-dashboard-users-page" role="status">
			{$m.users_password_done(passwordSetFor)}
		</p>
	{/if}
	{#if quickScanError}
		<p class="users-qs-error s-routes-dashboard-users-page" role="alert">{quickScanError}</p>
	{/if}

	<div class="toolbar s-routes-dashboard-users-page">
		<div class="search-wrapper s-routes-dashboard-users-page">
			<svg
				width="15"
				height="15"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
				class="search-icon s-routes-dashboard-users-page"
			>
				<circle class="s-routes-dashboard-users-page" cx="11" cy="11" r="8" /><line
					class="s-routes-dashboard-users-page"
					x1="21"
					y1="21"
					x2="16.65"
					y2="16.65"
				/>
			</svg>
			<input
				type="text"
				placeholder={$m.users_search_placeholder}
				bind:value={searchQuery}
				class="search-input s-routes-dashboard-users-page"
			/>
		</div>

		<div class="filter-group s-routes-dashboard-users-page">
			<svg
				class="s-routes-dashboard-users-page"
				width="14"
				height="14"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<polygon
					class="s-routes-dashboard-users-page"
					points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"
				/>
			</svg>
			<select class="filter-select s-routes-dashboard-users-page" bind:value={filterRole}>
				<option class="s-routes-dashboard-users-page" value="">{$m.users_filter_role}</option>
				<option class="s-routes-dashboard-users-page" value="operator">{$m.role_operator}</option>
				<option class="s-routes-dashboard-users-page" value="reviewer">{$m.role_reviewer}</option>
				<option class="s-routes-dashboard-users-page" value="admin">{$m.role_admin}</option>
				<option class="s-routes-dashboard-users-page" value="quick_scan"
					>{$m.role_quick_scan}</option
				>
			</select>
		</div>

		<div class="filter-group s-routes-dashboard-users-page">
			<svg
				class="s-routes-dashboard-users-page"
				width="14"
				height="14"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<polyline class="s-routes-dashboard-users-page" points="22 12 18 12 15 21 9 3 6 12 2 12" />
			</svg>
			<select class="filter-select s-routes-dashboard-users-page" bind:value={filterStatus}>
				<option class="s-routes-dashboard-users-page" value="">{$m.common_status}</option>
				<option class="s-routes-dashboard-users-page" value="active"
					>{$m.users_status_active}</option
				>
				<option class="s-routes-dashboard-users-page" value="inactive"
					>{$m.users_status_inactive}</option
				>
			</select>
		</div>
	</div>

	{#if isLoading}
		<div class="loading-state s-routes-dashboard-users-page">
			<div class="spinner s-routes-dashboard-users-page"></div>
			<span class="s-routes-dashboard-users-page">{$m.users_loading}</span>
		</div>
	{:else if loadError}
		<div class="load-error s-routes-dashboard-users-page">
			<svg
				class="s-routes-dashboard-users-page"
				width="18"
				height="18"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<circle class="s-routes-dashboard-users-page" cx="12" cy="12" r="10" />
				<line class="s-routes-dashboard-users-page" x1="12" y1="8" x2="12" y2="12" />
				<line class="s-routes-dashboard-users-page" x1="12" y1="16" x2="12.01" y2="16" />
			</svg>
			{loadError}
			<button class="btn-ghost s-routes-dashboard-users-page" onclick={loadUsers}
				>{$m.common_retry}</button
			>
		</div>
	{:else if filteredUsers.length === 0}
		<div class="empty-state s-routes-dashboard-users-page">
			<svg
				class="s-routes-dashboard-users-page"
				width="40"
				height="40"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="1.5"
			>
				<path class="s-routes-dashboard-users-page" d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
				<circle class="s-routes-dashboard-users-page" cx="9" cy="7" r="4" />
				<path class="s-routes-dashboard-users-page" d="M23 21v-2a4 4 0 0 0-3-3.87" />
				<path class="s-routes-dashboard-users-page" d="M16 3.13a4 4 0 0 1 0 7.75" />
			</svg>
			<span class="s-routes-dashboard-users-page"
				>{searchQuery || filterRole || filterStatus
					? $m.users_empty_filtered
					: $m.users_empty}</span
			>
		</div>
	{:else}
		<div class="table-wrapper s-routes-dashboard-users-page">
			<table class="users-table s-routes-dashboard-users-page">
				<thead class="s-routes-dashboard-users-page">
					<tr class="s-routes-dashboard-users-page">
						<th class="s-routes-dashboard-users-page">{$m.common_user}</th>
						<th class="s-routes-dashboard-users-page">{$m.users_filter_role}</th>
						<th class="s-routes-dashboard-users-page">{$m.common_status}</th>
						<th class="s-routes-dashboard-users-page">{$m.users_col_registered}</th>
						<th class="s-routes-dashboard-users-page">{$m.users_col_last_sign_in}</th>
						<th class="s-routes-dashboard-users-page">{$m.users_col_quick_scan}</th>
						<th class="col-actions s-routes-dashboard-users-page">{$m.common_actions}</th>
					</tr>
				</thead>
				<tbody class="s-routes-dashboard-users-page">
					{#each filteredUsers as user (user.id)}
						<tr class="table-row s-routes-dashboard-users-page">
							<td class="s-routes-dashboard-users-page">
								<div class="user-cell s-routes-dashboard-users-page">
									<div
										class="avatar s-routes-dashboard-users-page"
										style="background: {avatarBg(user.role)}"
									>
										{getInitials(user)}
									</div>
									<div class="user-info s-routes-dashboard-users-page">
										<span class="user-fullname s-routes-dashboard-users-page">{user.username}</span>
										{#if user.email}
											<span class="user-username s-routes-dashboard-users-page">{user.email}</span>
										{/if}
									</div>
								</div>
							</td>

							<td class="s-routes-dashboard-users-page">
								<span
									class="role-badge s-routes-dashboard-users-page"
									style={roleBadgeStyle(user.role)}
								>
									{$roleLabel(user.role)}
								</span>
							</td>

							<td class="s-routes-dashboard-users-page">
								<div class="status-cell s-routes-dashboard-users-page">
									<div
										class="status-dot s-routes-dashboard-users-page"
										class:active={user.is_active}
									></div>
									<span class="s-routes-dashboard-users-page" class:inactive={!user.is_active}>
										{user.is_active ? $m.users_status_active : $m.users_status_inactive}
									</span>
								</div>
							</td>

							<td class="meta-cell s-routes-dashboard-users-page">{formatDate(user.created_at)}</td>

							<td class="meta-cell last-sign-in s-routes-dashboard-users-page">
								{user.last_login_at ? formatSignIn(user.last_login_at) : $m.users_never_signed_in}
							</td>

							<td class="users-qs-cell s-routes-dashboard-users-page">
								{#if takesQuickScan(user)}
									<label class="toggle s-routes-dashboard-users-page">
										<input
											class="s-routes-dashboard-users-page"
											type="checkbox"
											role="switch"
											aria-label={$m.users_quick_scan_for(user.username)}
											checked={user.quick_scan === true}
											disabled={quickScanSending !== null}
											onchange={(e) => setQuickScan(user, e.currentTarget)}
										/>
										<span class="toggle-slider s-routes-dashboard-users-page"></span>
									</label>
								{/if}
							</td>

							<td class="col-actions s-routes-dashboard-users-page">
								<!-- The testing account is not edited, deactivated, deleted or
                     given a new password from here: the backend refuses each. -->
								{#if user.role !== 'testing'}
									<div class="actions-menu-wrapper s-routes-dashboard-users-page">
										<button
											class="btn-actions s-routes-dashboard-users-page"
											onclick={(e) => {
												e.stopPropagation();
												menuOpener = e.currentTarget as HTMLElement;
												if (openMenuId === user.id) {
													openMenuId = null;
												} else {
													// The dropdown is position:fixed and anchored to the button's
													// rect, so the container cannot clip it; near the bottom edge
													// it opens upwards.
													const btn = (e.currentTarget as HTMLElement).getBoundingClientRect();
													const viewportHeight = window.innerHeight;
													const dropdownHeight = canSetPasswordOf(user) ? 130 : 90; // estimated dropdown height (px)
													const spaceBelow = viewportHeight - btn.bottom;

													if (spaceBelow < dropdownHeight) {
														dropdownPos = {
															top: btn.top - dropdownHeight - 4,
															right: window.innerWidth - btn.right
														};
													} else {
														dropdownPos = {
															top: btn.bottom + 4,
															right: window.innerWidth - btn.right
														};
													}
													openMenuId = user.id;
												}
											}}
											aria-label={$m.common_actions}
										>
											<svg
												class="s-routes-dashboard-users-page"
												width="16"
												height="16"
												viewBox="0 0 24 24"
												fill="none"
												stroke="currentColor"
												stroke-width="2"
											>
												<circle
													class="s-routes-dashboard-users-page"
													cx="12"
													cy="5"
													r="1.5"
													fill="currentColor"
												/>
												<circle
													class="s-routes-dashboard-users-page"
													cx="12"
													cy="12"
													r="1.5"
													fill="currentColor"
												/>
												<circle
													class="s-routes-dashboard-users-page"
													cx="12"
													cy="19"
													r="1.5"
													fill="currentColor"
												/>
											</svg>
										</button>

										{#if openMenuId === user.id}
											<div
												class="actions-dropdown s-routes-dashboard-users-page"
												style="top: {dropdownPos.top}px; right: {dropdownPos.right}px;"
											>
												<button
													class="dropdown-item s-routes-dashboard-users-page"
													onclick={() => openEditModal(user)}
												>
													<svg
														class="s-routes-dashboard-users-page"
														width="14"
														height="14"
														viewBox="0 0 24 24"
														fill="none"
														stroke="currentColor"
														stroke-width="2"
													>
														<path
															class="s-routes-dashboard-users-page"
															d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"
														/>
														<path
															class="s-routes-dashboard-users-page"
															d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"
														/>
													</svg>
													{$m.common_edit}
												</button>
												{#if canSetPasswordOf(user)}
													<button
														class="dropdown-item s-routes-dashboard-users-page"
														onclick={() => openPasswordDialog(user)}
													>
														<svg
															class="s-routes-dashboard-users-page"
															width="14"
															height="14"
															viewBox="0 0 24 24"
															fill="none"
															stroke="currentColor"
															stroke-width="2"
															aria-hidden="true"
														>
															<rect
																class="s-routes-dashboard-users-page"
																x="3"
																y="11"
																width="18"
																height="11"
																rx="2"
																ry="2"
															/>
															<path
																class="s-routes-dashboard-users-page"
																d="M7 11V7a5 5 0 0 1 10 0v4"
															/>
														</svg>
														{$m.users_password_action}
													</button>
												{/if}
												{#if !isOwnAccount(user)}
													<div class="dropdown-sep s-routes-dashboard-users-page"></div>
													<button
														class="dropdown-item danger s-routes-dashboard-users-page"
														onclick={() => openDeleteModal(user)}
													>
														<svg
															class="s-routes-dashboard-users-page"
															width="14"
															height="14"
															viewBox="0 0 24 24"
															fill="none"
															stroke="currentColor"
															stroke-width="2"
														>
															<polyline
																class="s-routes-dashboard-users-page"
																points="3 6 5 6 21 6"
															/>
															<path
																class="s-routes-dashboard-users-page"
																d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"
															/>
															<path class="s-routes-dashboard-users-page" d="M10 11v6M14 11v6" />
															<path
																class="s-routes-dashboard-users-page"
																d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"
															/>
														</svg>
														{$m.common_delete}
													</button>
												{/if}
											</div>
										{/if}
									</div>
								{/if}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
</div>

{#if showUserModal}
	<div
		class="modal-backdrop s-routes-dashboard-users-page"
		use:dismissible={{ onDismiss: () => (showUserModal = false), escape: false }}
	>
		<!-- No Escape: it would throw away what was typed. -->
		<div
			class="modal-card dialog-fit s-routes-dashboard-users-page"
			role="dialog"
			aria-modal="true"
			use:trapFocus={{ returnTo: () => menuOpener }}
		>
			<div class="modal-header s-routes-dashboard-users-page">
				<div class="s-routes-dashboard-users-page">
					<h3 class="modal-title s-routes-dashboard-users-page">
						{isEditMode ? $m.users_modal_edit_title : $m.users_modal_create_title}
					</h3>
					<p class="modal-subtitle s-routes-dashboard-users-page">
						{isEditMode ? $m.users_modal_edit_subtitle : $m.users_modal_create_subtitle}
					</p>
				</div>
				<button
					class="modal-close s-routes-dashboard-users-page"
					onclick={() => (showUserModal = false)}
					aria-label={$m.common_close}
				>
					<svg
						class="s-routes-dashboard-users-page"
						width="18"
						height="18"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<line class="s-routes-dashboard-users-page" x1="18" y1="6" x2="6" y2="18" /><line
							class="s-routes-dashboard-users-page"
							x1="6"
							y1="6"
							x2="18"
							y2="18"
						/>
					</svg>
				</button>
			</div>

			<div class="modal-body s-routes-dashboard-users-page">
				<div class="form-field s-routes-dashboard-users-page">
					<label class="field-label s-routes-dashboard-users-page">{$m.users_field_username}</label>
					<input
						class="field-input s-routes-dashboard-users-page"
						type="text"
						placeholder={$m.users_ph_username}
						bind:value={formUsername}
						data-autofocus={isEditMode ? undefined : ''}
						readonly={isEditMode}
						class:field-readonly={isEditMode}
					/>
				</div>

				<div class="form-field s-routes-dashboard-users-page">
					<label class="field-label s-routes-dashboard-users-page">{$m.common_email}</label>
					<input
						class="field-input s-routes-dashboard-users-page"
						type="email"
						placeholder={$m.users_ph_email}
						bind:value={formEmail}
						readonly={isEditMode}
						class:field-readonly={isEditMode}
					/>
				</div>

				{#if !isEditMode}
					<div class="form-field s-routes-dashboard-users-page">
						<label class="field-label s-routes-dashboard-users-page"
							>{$m.common_password_label}</label
						>
						<div class="password-wrapper s-routes-dashboard-users-page">
							<input
								class="field-input s-routes-dashboard-users-page"
								type={showPassword ? 'text' : 'password'}
								placeholder={$m.users_ph_password}
								bind:value={formPassword}
							/>
							<button
								class="eye-btn s-routes-dashboard-users-page"
								onclick={() => (showPassword = !showPassword)}
								aria-label={showPassword ? $m.common_hide_password : $m.common_show_password}
							>
								{#if showPassword}
									<svg
										class="s-routes-dashboard-users-page"
										width="16"
										height="16"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
									>
										<path
											class="s-routes-dashboard-users-page"
											d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"
										/>
										<line class="s-routes-dashboard-users-page" x1="1" y1="1" x2="23" y2="23" />
									</svg>
								{:else}
									<svg
										class="s-routes-dashboard-users-page"
										width="16"
										height="16"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
									>
										<path
											class="s-routes-dashboard-users-page"
											d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"
										/>
										<circle class="s-routes-dashboard-users-page" cx="12" cy="12" r="3" />
									</svg>
								{/if}
							</button>
						</div>
					</div>

					<div class="form-field s-routes-dashboard-users-page">
						<label class="field-label s-routes-dashboard-users-page"
							>{$m.common_confirm_password}</label
						>
						<div class="password-wrapper s-routes-dashboard-users-page">
							<input
								class="field-input s-routes-dashboard-users-page"
								type={showConfirm ? 'text' : 'password'}
								placeholder={$m.users_ph_confirm}
								bind:value={formConfirm}
							/>
							<button
								class="eye-btn s-routes-dashboard-users-page"
								onclick={() => (showConfirm = !showConfirm)}
								aria-label={showConfirm ? $m.common_hide_password : $m.common_show_password}
							>
								{#if showConfirm}
									<svg
										class="s-routes-dashboard-users-page"
										width="16"
										height="16"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
									>
										<path
											class="s-routes-dashboard-users-page"
											d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"
										/>
										<line class="s-routes-dashboard-users-page" x1="1" y1="1" x2="23" y2="23" />
									</svg>
								{:else}
									<svg
										class="s-routes-dashboard-users-page"
										width="16"
										height="16"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
									>
										<path
											class="s-routes-dashboard-users-page"
											d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"
										/>
										<circle class="s-routes-dashboard-users-page" cx="12" cy="12" r="3" />
									</svg>
								{/if}
							</button>
						</div>
					</div>
				{/if}

				{#if isEditMode}
					<div class="form-field s-routes-dashboard-users-page">
						<label class="field-label s-routes-dashboard-users-page"
							>{$m.users_field_account_status}</label
						>
						<button
							class="active-toggle s-routes-dashboard-users-page"
							class:active={formIsActive}
							disabled={editingOwnAccount}
							data-autofocus
							onclick={() => (formIsActive = !formIsActive)}
						>
							<div class="toggle-track s-routes-dashboard-users-page">
								<div class="toggle-thumb s-routes-dashboard-users-page"></div>
							</div>
							<span class="s-routes-dashboard-users-page"
								>{formIsActive ? $m.users_status_active : $m.users_status_inactive}</span
							>
						</button>
					</div>
				{/if}

				<div class="form-field s-routes-dashboard-users-page">
					<label class="field-label s-routes-dashboard-users-page">
						<svg
							class="s-routes-dashboard-users-page"
							width="13"
							height="13"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2"
						>
							<path
								class="s-routes-dashboard-users-page"
								d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"
							/>
						</svg>
						{$m.users_field_assign_role}
					</label>
					<div class="roles-list s-routes-dashboard-users-page">
						{#each ROLES as roleOpt (roleOpt.value)}
							<button
								class="role-option s-routes-dashboard-users-page"
								class:selected={formRole === roleOpt.value}
								disabled={editingOwnAccount}
								onclick={() => (formRole = roleOpt.value)}
							>
								<div class="role-option-icon s-routes-dashboard-users-page">
									{#if roleOpt.value === 'quick_scan'}
										<svg
											class="s-routes-dashboard-users-page"
											width="18"
											height="18"
											viewBox="0 0 24 24"
											fill="none"
											stroke="currentColor"
											stroke-width="2"
										>
											<path
												class="s-routes-dashboard-users-page"
												d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"
											/>
											<circle class="s-routes-dashboard-users-page" cx="12" cy="13" r="4" />
										</svg>
									{:else if roleOpt.value === 'operator'}
										<svg
											class="s-routes-dashboard-users-page"
											width="18"
											height="18"
											viewBox="0 0 24 24"
											fill="none"
											stroke="currentColor"
											stroke-width="2"
										>
											<path
												class="s-routes-dashboard-users-page"
												d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"
											/>
											<circle class="s-routes-dashboard-users-page" cx="12" cy="7" r="4" />
										</svg>
									{:else}
										<svg
											class="s-routes-dashboard-users-page"
											width="18"
											height="18"
											viewBox="0 0 24 24"
											fill="none"
											stroke="currentColor"
											stroke-width="2"
										>
											<path
												class="s-routes-dashboard-users-page"
												d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"
											/>
										</svg>
									{/if}
								</div>
								<div class="role-option-text s-routes-dashboard-users-page">
									<span class="role-option-label s-routes-dashboard-users-page"
										>{roleOpt.label}</span
									>
									<span class="role-option-desc s-routes-dashboard-users-page">{roleOpt.desc}</span>
								</div>
								<div
									class="radio-circle s-routes-dashboard-users-page"
									class:selected={formRole === roleOpt.value}
								>
									{#if formRole === roleOpt.value}
										<div class="radio-dot s-routes-dashboard-users-page"></div>
									{/if}
								</div>
							</button>
						{/each}
					</div>
				</div>

				{#if editingOwnAccount}
					<p class="own-account-note s-routes-dashboard-users-page">{$m.users_own_account_note}</p>
				{/if}

				{#if leavesFisquaOperators}
					<p class="users-qs-fisqua-note s-routes-dashboard-users-page" role="status">
						{$m.users_quick_scan_only_not_operator}
					</p>
				{/if}

				{#if formError}
					<div class="form-error s-routes-dashboard-users-page">
						<svg
							class="s-routes-dashboard-users-page"
							width="14"
							height="14"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2"
							style="flex-shrink:0"
						>
							<circle class="s-routes-dashboard-users-page" cx="12" cy="12" r="10" />
							<line class="s-routes-dashboard-users-page" x1="12" y1="8" x2="12" y2="12" />
							<line class="s-routes-dashboard-users-page" x1="12" y1="16" x2="12.01" y2="16" />
						</svg>
						{formError}
					</div>
				{/if}
			</div>
			<!-- /modal-body -->

			<div class="modal-actions s-routes-dashboard-users-page">
				<!-- Where the focus starts when nothing above it can be changed. -->
				<button
					class="btn-ghost s-routes-dashboard-users-page"
					onclick={() => (showUserModal = false)}
					data-autofocus>{$m.common_cancel}</button
				>
				<button
					class="btn-crear s-routes-dashboard-users-page"
					onclick={handleSaveUser}
					disabled={isSaving}
				>
					<svg
						class="s-routes-dashboard-users-page"
						width="14"
						height="14"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<path
							class="s-routes-dashboard-users-page"
							d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"
						/>
					</svg>
					{isSaving ? $m.common_saving : isEditMode ? $m.common_save_changes : $m.users_create_btn}
				</button>
			</div>
		</div>
	</div>
{/if}

{#if passwordUser}
	<SetPasswordDialog
		user={passwordUser}
		onCancel={() => (passwordUser = null)}
		onDone={(updated) => {
			passwordSetFor = updated.username;
			passwordUser = null;
		}}
	/>
{/if}

{#if showDeleteModal && deletingUser}
	<div
		class="modal-backdrop s-routes-dashboard-users-page"
		use:dismissible={{
			onDismiss: () => (showDeleteModal = false),
			escape: !isDeleting,
			backdrop: !isDeleting
		}}
	>
		<div
			class="modal-card modal-confirm dialog-fit s-routes-dashboard-users-page"
			role="dialog"
			aria-modal="true"
			aria-labelledby="user-delete-title"
			use:trapFocus={{ returnTo: () => menuOpener }}
		>
			<h3 class="confirm-title s-routes-dashboard-users-page" id="user-delete-title">
				{$m.users_delete_title}
			</h3>

			<p class="confirm-desc s-routes-dashboard-users-page">
				{$m.users_delete_confirm_pre}
				<strong class="s-routes-dashboard-users-page">{deletingUser.username}</strong
				>{#if deletingUser.email}
					({deletingUser.email}){/if}?
				{$m.common_irreversible}
			</p>

			{#if deleteQuickScan}
				<p class="confirm-desc s-routes-dashboard-users-page" data-delete-quick-scan>
					{$m.users_delete_quick_scan(deleteQuickScan.pictures, deleteQuickScan.sessions)}
				</p>
			{/if}

			{#if deleteError}
				<p class="form-error s-routes-dashboard-users-page" role="alert">{deleteError}</p>
			{/if}

			<div class="modal-actions s-routes-dashboard-users-page">
				<button
					class="btn-ghost s-routes-dashboard-users-page"
					onclick={() => (showDeleteModal = false)}
					disabled={isDeleting}
				>
					{$m.common_cancel}
				</button>
				<button
					class="btn-delete s-routes-dashboard-users-page"
					onclick={handleConfirmDelete}
					disabled={isDeleting}
				>
					{isDeleting ? $m.common_deleting : $m.users_delete_btn}
				</button>
			</div>
		</div>
	</div>
{/if}
