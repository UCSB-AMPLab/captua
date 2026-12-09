// The project requests (projectsApi) and the project shapes.
//
// Version: 0.5.0

import { SLOW_REQUEST_TIMEOUT_MS, apiRequest } from './client';
import type { Record } from './records';

// ============================================================================
// PROJECTS API
// ============================================================================

export interface Project {
	id: number;
	name: string;
	description?: string;
	fondo?: string;
	serie?: string;
	signatura?: string;
	created_at: string;
	created_by?: string;
	// Read-only. True for a project of the testing role's, kept apart from real work.
	testing?: boolean;
	// A testing project's capture format; null for a real project. Absent from an older backend.
	capture_format?: CaptureFormat | null;
}

// What a testing project captures (NEH-391): JPEG only by default, or RAW and JPEG.
export type CaptureFormat = 'JPEG' | 'RAW+JPEG';

export interface CreateProjectData {
	name: string;
	description?: string;
	fondo?: string;
	serie?: string;
	signatura?: string;
	created_by?: string;
	// The testing account's only; omitted means JPEG.
	capture_format?: CaptureFormat;
}

export interface UpdateProjectData {
	name?: string;
	description?: string;
	fondo?: string;
	serie?: string;
	signatura?: string;
	// The testing account's only.
	capture_format?: CaptureFormat;
}

export const projectsApi = {
	/**
	 * Get all projects
	 */
	async list(): Promise<Project[]> {
		return apiRequest<Project[]>('/projects/');
	},

	/**
	 * Get a single project by ID
	 */
	async get(id: number): Promise<Project> {
		return apiRequest<Project>(`/projects/${id}`);
	},

	/**
	 * Create a new project
	 */
	async create(data: CreateProjectData): Promise<Project> {
		return apiRequest<Project>('/projects/', {
			method: 'POST',
			body: JSON.stringify(data)
		});
	},

	/**
	 * Update a project
	 */
	async update(id: number, data: UpdateProjectData): Promise<Project> {
		return apiRequest<Project>(`/projects/${id}`, {
			method: 'PUT',
			body: JSON.stringify(data)
		});
	},

	/**
	 * Delete a project
	 */
	async delete(id: number): Promise<void> {
		await apiRequest(`/projects/${id}`, {
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS,
			method: 'DELETE'
		});
	},

	/**
	 * Move all top-level volumes from this project to another project.
	 */
	async moveVolumes(
		fromId: number,
		toId: number
	): Promise<{ moved: number; target_project_id: number }> {
		return apiRequest(`/projects/${fromId}/move-volumes`, {
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS,
			method: 'POST',
			body: JSON.stringify({ target_project_id: toId })
		});
	},

	/**
	 * Get all records for a project (deprecated - use recordsApi.list with project_id filter)
	 */
	async getRecords(id: number): Promise<Record[]> {
		return apiRequest<Record[]>(`/projects/${id}/records`);
	}
};
