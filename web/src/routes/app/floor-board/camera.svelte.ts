// What a CCTV camera (backend: vision/) sees at each table, for a small read-only badge on the board.
// One poll for the whole board, shared by every table's badge; it never changes a table's own status.
import { api } from '#lib/api/client.ts';
import type { components } from '#lib/api/schema.ts';
import { app } from '#lib/state.svelte.ts';

export type Occupancy = components['schemas']['OccupancyOut'];

const POLL_MS = 15_000;

class CameraOccupancy {
	rows = $state<Record<string, Occupancy>>({});
	loadedAt = $state(Date.now());
	now = $state(Date.now());
	#users = 0;
	#timer: ReturnType<typeof setInterval> | undefined;

	start(): void {
		if (++this.#users > 1) return;
		void this.load();
		this.#timer = setInterval(() => {
			this.now = Date.now();
			if (!document.hidden) void this.load();
		}, POLL_MS);
	}

	stop(): void {
		if (--this.#users > 0) return;
		clearInterval(this.#timer);
	}

	async load(): Promise<void> {
		if (!(app.can('floor.cameras.view') || app.can('floor.cameras.team') || app.can('floor.cameras.manage'))) return;
		const res = await api.GET('/api/vision/occupancy/').catch(() => null);
		if (!res?.data) return;
		this.rows = Object.fromEntries(res.data.map((r) => [r.resource, r]));
		this.loadedAt = this.now = Date.now();
	}
}

export const cameraOccupancy = new CameraOccupancy();
