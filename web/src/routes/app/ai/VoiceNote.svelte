<script module lang="ts">
	// One voice note plays at a time, across the page and the History panel.
	let stopCurrent: (() => void) | null = null;

	/** Stop whichever voice note is playing (reading a reply aloud calls this). */
	export function stopNotes(): void {
		stopCurrent?.();
	}

	/** A signed link fetched once is kept as a local copy, so playing it again needs no new link. */
	const copies = new Map<string, string>();

	export function clock(seconds: number | null | undefined): string {
		if (!seconds || !Number.isFinite(seconds)) return '';
		const s = Math.max(1, Math.round(seconds));
		return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
	}
</script>

<script lang="ts">
	import { onDestroy } from 'svelte';
	import { stopVoice } from '#lib/ai/voice.svelte.ts';
	import { t } from '#lib/i18n/index.svelte.ts';

	// A voice note kept with a message: a small play button, a progress line and its length. Not the browser's own
	// player: it fetches the private file through its short-lived link and plays a local copy.
	let { url, seconds = null, who = '' }: { url: string; seconds?: number | null; who?: string } = $props();

	let audio: HTMLAudioElement | null = null;
	let playing = $state(false);
	let loading = $state(false);
	let failed = $state(false);
	let at = $state(0);
	let length = $state<number | null>(null);
	const total = $derived(seconds ?? length);
	const progress = $derived(total ? Math.min(1, at / total) : 0);

	function stop() {
		audio?.pause();
		if (audio) audio.currentTime = 0;
		playing = false;
		at = 0;
		if (stopCurrent === stop) stopCurrent = null;
	}

	async function source(): Promise<string> {
		if (url.startsWith('blob:')) return url;
		const known = copies.get(url);
		if (known) return known;
		const response = await fetch(url, { credentials: 'include' });
		if (!response.ok) throw new Error(String(response.status));
		const local = URL.createObjectURL(await response.blob());
		copies.set(url, local);
		return local;
	}

	async function toggle() {
		if (playing) return stop();
		if (loading) return;
		failed = false;
		stopCurrent?.();
		stopVoice(); // a reply being read aloud stops too
		loading = true;
		try {
			const src = await source();
			if (!audio || audio.dataset.src !== src) {
				audio?.pause();
				audio = new Audio(src);
				audio.dataset.src = src;
				audio.ontimeupdate = () => (at = audio?.currentTime ?? 0);
				audio.onloadedmetadata = () => {
					if (audio && Number.isFinite(audio.duration)) length = audio.duration;
				};
				audio.onended = () => stop();
				audio.onerror = () => {
					stop();
					failed = true;
				};
			}
			stopCurrent = stop;
			await audio.play();
			playing = true;
		} catch {
			failed = true;
			playing = false;
		}
		loading = false;
	}

	onDestroy(() => {
		if (stopCurrent === stop) stopCurrent = null;
		audio?.pause();
		audio = null;
	});
</script>

<span class="inline-flex max-w-full items-center gap-2 rounded-full bg-paper py-1 pr-3 pl-1 ring-1 ring-rule">
	<button
		type="button"
		class="grid size-8 shrink-0 place-items-center rounded-full bg-accent text-paper transition hover:bg-accent-600 disabled:opacity-60"
		aria-label={playing ? t('ai.note.pause') : t('ai.note.play', { who: who || t('ai.note.voice'), length: clock(total) })}
		aria-pressed={playing}
		disabled={loading}
		onclick={toggle}
	>
		{#if loading}
			<span class="size-3.5 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
		{:else if playing}
			<svg viewBox="0 0 20 20" class="size-3.5" fill="currentColor" aria-hidden="true"><rect x="5" y="4" width="3.5" height="12" rx="1" /><rect x="11.5" y="4" width="3.5" height="12" rx="1" /></svg>
		{:else}
			<svg viewBox="0 0 20 20" class="ml-0.5 size-3.5" fill="currentColor" aria-hidden="true"><path d="M6 4.2v11.6a1 1 0 0 0 1.5.86l9.3-5.8a1 1 0 0 0 0-1.72L7.5 3.34A1 1 0 0 0 6 4.2Z" /></svg>
		{/if}
	</button>
	<span class="relative h-1 w-16 shrink-0 overflow-hidden rounded-full bg-rule sm:w-20" aria-hidden="true">
		<span class="absolute inset-y-0 left-0 rounded-full bg-accent" style="width: {Math.round(progress * 100)}%"></span>
	</span>
	{#if failed}
		<span class="text-xs font-semibold text-danger">{t('ai.note.error')}</span>
	{:else}
		<span class="text-xs font-semibold text-ink-2 tabular">{playing && at ? clock(at) : clock(total) || t('ai.note.voice')}</span>
	{/if}
</span>
