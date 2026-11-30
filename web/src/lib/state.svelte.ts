// App-wide state: who is signed in, which business is active, that business's session (my role, permissions,
// modules, menus, locations) and the outlet this device is working in. Svelte 5 runes.
import { api, setApiTenant } from '#lib/api/client.ts';
import type { components } from '#lib/api/schema.ts';
import { i18n, isLang } from '#lib/i18n/index.svelte.ts';

export type Me = components['schemas']['MeResponse'];
export type Session = components['schemas']['SessionResponse'];
export type Business = components['schemas']['BusinessBrief'];
export type Outlet = components['schemas']['SessionLocation'];

const TENANT_KEY = 'eq.tenant';
/** The outlet picked on this device, per business: eq.location.<business id> = <location id> or 'all'. */
const LOCATION_KEY = (tenant: string) => `eq.location.${tenant}`;
const ALL = 'all';
/** Home's own memory from before the outlet choice was shared; read once as a starting point. */
const LEGACY_HOME_LOCATION = 'eq.home.location';

function readLocal(key: string): string | null {
	try {
		return localStorage.getItem(key);
	} catch {
		return null;
	}
}

function writeLocal(key: string, value: string | null): void {
	try {
		if (value) localStorage.setItem(key, value);
		else localStorage.removeItem(key);
	} catch {
		// per-device convenience only
	}
}

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

class AppState {
	me = $state<Me | null>(null);
	session = $state<Session | null>(null);
	tenantId = $state<string | null>(null);
	/**
	 * The outlet this device is working in, for the active business. '' means all the outlets this person can see
	 * (also the value when there is only one). Pages read it; only setLocation() changes it.
	 */
	location = $state('');

	/** Returns null when not signed in. A server hiccup (5xx, no connection) is retried, never taken as signed out. */
	async loadMe(): Promise<Me | null> {
		for (let attempt = 0; ; attempt++) {
			try {
				const { data, response } = await api.GET('/api/me/');
				if (response.ok && data) {
					this.me = data;
					if (data.user.language) i18n.set(data.user.language);
					return data;
				}
				if (response.status < 500 || attempt >= 4) {
					this.me = null;
					return null;
				}
			} catch {
				if (attempt >= 4) {
					this.me = null;
					return null;
				}
			}
			await wait(700 * (attempt + 1));
		}
	}

	/** The business this device last used, if the person still belongs to it. */
	rememberedTenant(): string | null {
		const saved = readLocal(TENANT_KEY);
		return this.me?.businesses.find((b) => b.id === saved)?.id ?? null;
	}

	initialTenant(): string | null {
		return this.rememberedTenant() ?? this.me?.businesses[0]?.id ?? null;
	}

	async selectTenant(id: string): Promise<boolean> {
		this.tenantId = id;
		setApiTenant(id);
		writeLocal(TENANT_KEY, id);
		return this.loadSession();
	}

	async loadSession(): Promise<boolean> {
		for (let attempt = 0; ; attempt++) {
			try {
				const { data, response } = await api.GET('/api/session/');
				if (data || response.status < 500 || attempt >= 4) {
					this.session = data ?? null;
					this.restoreLocation();
					return !!data;
				}
			} catch {
				if (attempt >= 4) {
					this.session = null;
					return false;
				}
			}
			await wait(700 * (attempt + 1));
		}
	}

	// --- Outlets -------------------------------------------------------------------------------------------------

	/** The outlets this person works at in the active business. */
	get outlets(): Outlet[] {
		return this.session?.locations ?? [];
	}

	/** A picker is worth showing only with 2 or more outlets to choose from. */
	get multiOutlet(): boolean {
		return this.outlets.length > 1;
	}

	/** Owners and people who work at every outlet may look at all outlets together. */
	get allOutletsAllowed(): boolean {
		return !!this.session?.membership.all_locations;
	}

	/** The outlet in use: the one picked, or the only one. Null while looking at all outlets. */
	get outlet(): Outlet | null {
		const list = this.outlets;
		return list.find((l) => l.id === this.location) ?? (list.length === 1 ? list[0] : null);
	}

	/** Pick the outlet for this business on this device ('' = all outlets, where allowed). */
	setLocation(id: string): void {
		this.location = this.validLocation(id);
		if (this.tenantId && this.session) writeLocal(LOCATION_KEY(this.tenantId), this.location || ALL);
	}

	/** Someone who works at 2 or more outlets, but not all of them, and hasn't said which one this device is at. */
	needsOutletChoice(): boolean {
		return (
			!!this.tenantId &&
			this.session?.scope !== 'pin' &&
			this.multiOutlet &&
			!this.allOutletsAllowed &&
			!readLocal(LOCATION_KEY(this.tenantId))
		);
	}

	/** Remember an outlet for a business before switching to it (from the business switcher). */
	rememberLocation(tenant: string, location: string): void {
		writeLocal(LOCATION_KEY(tenant), location || ALL);
	}

	private validLocation(id: string | null): string {
		const list = this.outlets;
		if (list.length < 2) return '';
		if (id && list.some((l) => l.id === id)) return id;
		if (this.allOutletsAllowed && (id === '' || id === ALL)) return '';
		return this.allOutletsAllowed ? '' : list[0].id;
	}

	private restoreLocation(): void {
		if (!this.session || !this.tenantId) {
			this.location = '';
			return;
		}
		const saved = readLocal(LOCATION_KEY(this.tenantId));
		const legacy = readLocal(LEGACY_HOME_LOCATION);
		this.location = this.validLocation(saved ?? (legacy && this.outlets.some((l) => l.id === legacy) ? legacy : null));
	}

	// --- Permissions, language, signing out ----------------------------------------------------------------------

	can(permission: string): boolean {
		return this.session?.permissions.includes(permission) ?? false;
	}

	get template(): string {
		return this.session?.tenant.template ?? '';
	}

	async setLanguage(lang: string): Promise<void> {
		if (!isLang(lang)) return;
		i18n.set(lang);
		if (this.me) {
			const { data } = await api.PATCH('/api/me/', { body: { language: lang } });
			if (data) this.me = data;
		}
	}

	async signOut(): Promise<void> {
		await api.POST('/api/auth/logout/');
		this.me = null;
		this.session = null;
		this.tenantId = null;
		this.location = '';
		setApiTenant(null);
		writeLocal(TENANT_KEY, null);
	}
}

export const app = new AppState();
