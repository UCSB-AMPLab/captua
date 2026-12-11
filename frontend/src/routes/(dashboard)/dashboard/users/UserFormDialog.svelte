<script lang="ts">
	// The Users page's create and edit dialog. Create asks for the username,
	// the email, the password twice and the role; Edit shows the username and
	// the email read-only and changes the account status and the role, both
	// disabled for the administrator's own account, with a line saying that
	// another administrator makes these changes (NEH-451). A line under the
	// roles says when the change takes the person off Fisqua's operators.
	// A refused creation or edit is shown in the dialog, which stays open.
	//
	// The page holds the form's values and sends them (onSave); this dialog
	// shows them and writes what is typed or chosen back through its bindable
	// props. The keyboard stays in the dialog (trapFocus); Create starts in the
	// Username field, Edit on the account status, or on Cancel for one's own
	// account. The backdrop closes it; Escape does not, as it would throw away
	// what was typed.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { dismissible, trapFocus } from '$lib/dialog';

	type UserRole = 'operator' | 'reviewer' | 'admin' | 'quick_scan';

	let {
		isEditMode,
		editingOwnAccount,
		leavesFisquaOperators,
		formError,
		isSaving,
		formUsername = $bindable(),
		formEmail = $bindable(),
		formPassword = $bindable(),
		formConfirm = $bindable(),
		formRole = $bindable(),
		formIsActive = $bindable(),
		showPassword = $bindable(),
		showConfirm = $bindable(),
		returnTo,
		onClose,
		onSave
	}: {
		isEditMode: boolean;
		editingOwnAccount: boolean;
		leavesFisquaOperators: boolean;
		formError: string;
		isSaving: boolean;
		formUsername: string;
		formEmail: string;
		formPassword: string;
		formConfirm: string;
		formRole: UserRole;
		formIsActive: boolean;
		showPassword: boolean;
		showConfirm: boolean;
		returnTo: () => HTMLElement | null;
		onClose: () => void;
		onSave: () => void;
	} = $props();

	let ROLES: { value: UserRole; label: string; desc: string }[] = $derived([
		{ value: 'reviewer', label: $m.role_reviewer, desc: $m.role_reviewer_desc },
		{ value: 'operator', label: $m.role_operator, desc: $m.role_operator_desc },
		{ value: 'admin', label: $m.role_admin, desc: $m.role_admin_desc },
		{ value: 'quick_scan', label: $m.role_quick_scan, desc: $m.role_quick_scan_desc }
	]);
</script>

<div
	class="modal-backdrop s-routes-dashboard-users-page"
	use:dismissible={{ onDismiss: onClose, escape: false }}
>
	<!-- No Escape: it would throw away what was typed. -->
	<div
		class="modal-card dialog-fit s-routes-dashboard-users-page"
		role="dialog"
		aria-modal="true"
		use:trapFocus={{ returnTo }}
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
				onclick={onClose}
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
					<label class="field-label s-routes-dashboard-users-page">{$m.common_password_label}</label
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
								<span class="role-option-label s-routes-dashboard-users-page">{roleOpt.label}</span>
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
			<button class="btn-ghost s-routes-dashboard-users-page" onclick={onClose} data-autofocus
				>{$m.common_cancel}</button
			>
			<button class="btn-crear s-routes-dashboard-users-page" onclick={onSave} disabled={isSaving}>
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
