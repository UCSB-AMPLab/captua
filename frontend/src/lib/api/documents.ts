// The document requests (documentsApi) and the document shapes.
//
// Version: 0.5.0

import { apiRequest } from './client';

// ============================================================================
// DOCUMENTS API
// ============================================================================

export interface Document {
	id: number;
	project_id: number;
	title?: string;
	notes?: string;
	created_at: string;
	image_count?: number;
}

export interface CreateDocumentData {
	project_id: number;
	title?: string;
	notes?: string;
}

export const documentsApi = {
	/**
	 * Get all documents for a project
	 */
	async listByProject(projectId: number): Promise<Document[]> {
		return apiRequest<Document[]>(`/projects/${projectId}/documents`);
	},

	/**
	 * Get a single document
	 */
	async get(id: number): Promise<Document> {
		return apiRequest<Document>(`/documents/${id}`);
	},

	/**
	 * Create a new document
	 */
	async create(data: CreateDocumentData): Promise<Document> {
		return apiRequest<Document>('/documents', {
			method: 'POST',
			body: JSON.stringify(data)
		});
	},

	/**
	 * Delete a document
	 */
	async delete(id: number): Promise<void> {
		await apiRequest(`/documents/${id}`, {
			method: 'DELETE'
		});
	}
};
