<script lang="ts">
	// "Camera: occupied 12 min · 2 people" or "Camera: free 3 min" under a table a CCTV camera watches. Read-only:
	// the table's status on the board stays whatever the team set.
	import { onMount } from 'svelte';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { dur, peopleText } from '../cameras/frigate.ts';
	import { cameraOccupancy } from './camera.svelte.ts';

	let { resourceId }: { resourceId: string } = $props();

	onMount(() => {
		cameraOccupancy.start();
		return () => cameraOccupancy.stop();
	});

	const row = $derived(cameraOccupancy.rows[resourceId]);
	const seconds = $derived(row?.seconds == null ? null : row.seconds + Math.max(0, Math.floor((cameraOccupancy.now - cameraOccupancy.loadedAt) / 1000)));
	const minutes = (s: number) => dur(Math.max(60, Math.floor(s / 60) * 60));
	const text = $derived.by(() => {
		if (!row) return '';
		if (row.occupancy === 'occupied') return t('vis.floor.occupied', { d: minutes(seconds ?? 0), people: peopleText(row.people) });
		if (row.occupancy === 'free') return seconds === null ? t('vis.floor.free_now') : t('vis.floor.free', { d: minutes(seconds) });
		return t('vis.floor.unknown');
	});
	const hint = $derived(row ? t('vis.floor.hint', { camera: row.is_trial ? t('vis.trial_of', { name: row.camera_name }) : row.camera_name }) : '');
</script>

{#if row}
	<span
		class="inline-flex max-w-full items-center gap-1 self-start rounded-md px-1.5 py-0.5 text-[11px] font-bold {row.occupancy === 'occupied' ? 'bg-accent text-on-dark' : 'bg-accent-100 text-accent-txt'}"
		title={hint}
	>
		<svg viewBox="0 0 24 24" class="size-3.5 shrink-0" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"
			><path d="M3.5 8.5a2 2 0 0 1 2-2h1.8l1.5-2h6.4l1.5 2h1.8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-9Z" /><circle cx="12" cy="13" r="3.5" /></svg
		>
		<span class="truncate">{text}</span>
		<span class="sr-only">{hint}</span>
	</span>
{/if}
