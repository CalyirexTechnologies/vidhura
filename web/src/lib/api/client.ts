// Typed API client generated from the backend's OpenAPI schema (npm run api:types).
import createClient from 'openapi-fetch';
import type { paths } from './schema';

let tenantId: string | null = null;

/** The business every request works inside (sent as X-Tenant-Id; the server checks membership). */
export function setApiTenant(id: string | null): void {
	tenantId = id;
}

let refreshing: Promise<boolean> | null = null;

function refreshSession(): Promise<boolean> {
	refreshing ??= fetch('/api/auth/refresh/', {
		method: 'POST',
		credentials: 'include',
		headers: { 'X-App-CSRF': '1' }
	})
		.then((r) => r.ok)
		.catch(() => false)
		.finally(() => setTimeout(() => (refreshing = null), 0));
	return refreshing;
}

async function appFetch(input: Request): Promise<Response> {
	const request = new Request(input, { credentials: 'include' });
	request.headers.set('X-App-CSRF', '1');
	if (tenantId && !request.headers.has('X-Tenant-Id')) request.headers.set('X-Tenant-Id', tenantId);
	const retry = request.clone();
	const response = await fetch(request);
	// The access cookie lives 15 minutes; refresh it once and retry, except for the auth endpoints.
	if (response.status === 401 && !new URL(request.url).pathname.startsWith('/api/auth/')) {
		if (await refreshSession()) return fetch(retry);
	}
	if (response.status === 404 && request.headers.has('X-Tenant-Id')) void businessGone(response.clone());
	return response;
}

let leaving = false;

/**
 * The chosen business is no longer open to this person (closed, or their access removed): every request would fail,
 * so forget it and go to the business chooser instead of leaving the screen (or Focus mode's voice) quietly broken.
 */
async function businessGone(response: Response): Promise<void> {
	if (leaving || typeof window === 'undefined') return;
	const body = (await response.json().catch(() => null)) as { detail?: string } | null;
	if (body?.detail !== 'Business not found.') return;
	leaving = true;
	tenantId = null;
	try {
		localStorage.removeItem('eq.tenant');
	} catch {
		/* storage blocked: the chooser still asks */
	}
	window.location.assign('/app/choose');
}

export const api = createClient<paths>({ baseUrl: '', fetch: appFetch });
