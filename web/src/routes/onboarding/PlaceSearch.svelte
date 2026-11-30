<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import type { PlaceHit, PlaceSearch } from './places.ts';

	// Type the shop's name, pick it from Google. Searches wait for a 300 ms pause in typing and use the sign-up's
	// session token, so the search and the details call count as one Google session.
	let {
		session,
		picking,
		query = $bindable(''),
		hits = $bindable([]),
		onpick,
		onmanual,
		onunavailable
	}: {
		session: string;
		picking: string | null;
		query?: string;
		/** The results on screen (sign-up by voice picks from these by number). */
		hits?: PlaceHit[];
		onpick: (hit: PlaceHit) => void;
		onmanual: () => void;
		onunavailable: () => void;
	} = $props();

	type Status = 'idle' | 'searching' | 'done' | 'failed';
	let status = $state<Status>('idle');
	let seq = 0;
	/** The text a search was started for by searchNow, so typing it into the box doesn't search twice. */
	let asked = '';

	async function search(text: string, mine: number, tries = 2): Promise<Status | 'unavailable'> {
		try {
			const { data, response } = await api.GET('/api/integrations/google/places/', { params: { query: { q: text, session } } });
			// A blip (the server restarting, a dropped connection) gets one quiet retry before saying it didn't work.
			if (response.status >= 500 && response.status !== 503 && tries > 1 && mine === seq) {
				await new Promise((r) => setTimeout(r, 1200));
				return search(text, mine, tries - 1);
			}
			if (mine !== seq) return status;
			if (response.status === 503) {
				onunavailable();
				return 'unavailable';
			}
			const body = data as unknown as PlaceSearch | undefined;
			if (!response.ok || !body) {
				status = 'failed';
				return status;
			}
			if (!body.available) {
				onunavailable();
				return 'unavailable';
			}
			hits = body.results ?? [];
			status = 'done';
			return status;
		} catch {
			if (tries > 1 && mine === seq) {
				await new Promise((r) => setTimeout(r, 1200));
				return search(text, mine, tries - 1);
			}
			if (mine === seq) status = 'failed';
			return 'failed';
		}
	}

	/** Sign-up by voice: put the words in the box and search now (no wait for typing to pause). */
	export async function searchNow(text: string): Promise<{ status: Status | 'unavailable'; hits: PlaceHit[] }> {
		const words = text.trim().slice(0, 120);
		asked = words;
		query = words;
		if (words.length < 3) {
			hits = [];
			status = 'idle';
			return { status: 'idle', hits: [] };
		}
		const mine = ++seq;
		status = 'searching';
		const result = await search(words, mine);
		return { status: result, hits: result === 'done' ? hits : [] };
	}

	$effect(() => {
		const text = query.trim();
		if (asked && text === asked) return; // searchNow is already on it
		asked = '';
		const mine = ++seq;
		if (text.length < 3) {
			hits = [];
			status = 'idle';
			return;
		}
		status = 'searching';
		const timer = setTimeout(() => search(text, mine), 300);
		return () => clearTimeout(timer);
	});

	/** Down arrow from the box moves into the results; up and down move between them. */
	function onkeydown(event: KeyboardEvent) {
		if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
		const buttons = [...document.querySelectorAll<HTMLButtonElement>('[data-place-hit]')];
		if (!buttons.length) return;
		event.preventDefault();
		const at = buttons.indexOf(document.activeElement as HTMLButtonElement);
		const next = event.key === 'ArrowDown' ? Math.min(at + 1, buttons.length - 1) : at - 1;
		if (next < 0) document.getElementById('place-q')?.focus();
		else buttons[next].focus();
	}
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="flex flex-col gap-4" {onkeydown}>
	<div>
		<label for="place-q" class="mb-2 block text-sm font-semibold text-ink-2">{t('onb.find.label')}</label>
		<div class="relative">
			<svg viewBox="0 0 20 20" class="pointer-events-none absolute top-1/2 left-4 size-5 -translate-y-1/2 text-slate" fill="currentColor" aria-hidden="true"
				><path d="M8.5 3a5.5 5.5 0 1 0 3.3 9.9l3.65 3.65a.75.75 0 1 0 1.06-1.06l-3.65-3.65A5.5 5.5 0 0 0 8.5 3Zm-4 5.5a4 4 0 1 1 8 0 4 4 0 0 1-8 0Z" /></svg
			>
			<!-- svelte-ignore a11y_autofocus -->
			<input
				id="place-q"
				type="search"
				class="input h-14 rounded-2xl pr-11 pl-12 text-lg shadow-md"
				placeholder={t('onb.find.placeholder')}
				autocomplete="off"
				autofocus
				enterkeyhint="search"
				aria-describedby="place-status"
				bind:value={query}
			/>
			{#if status === 'searching'}
				<span class="absolute top-1/2 right-4 size-5 -translate-y-1/2 animate-spin rounded-full border-2 border-slate border-r-transparent" aria-hidden="true"></span>
			{/if}
		</div>
		<p id="place-status" class="mt-2 min-h-5 text-sm text-slate" aria-live="polite">
			{#if status === 'searching'}{t('onb.find.searching')}{:else if status === 'done' && !hits.length}{t('onb.find.none')}{:else if status === 'failed'}{t('onb.find.failed')}{:else if status === 'idle'}{t('onb.find.hint')}{/if}
		</p>
	</div>

	{#if hits.length}
		<ul class="overflow-hidden rounded-2xl bg-paper shadow-lg ring-1 ring-rule transition-opacity {status === 'searching' ? 'opacity-60' : ''}" aria-label={t('onb.find.results')}>
			{#each hits as hit (hit.place_id)}
				<li class="border-b border-rule last:border-b-0">
					<button
						type="button"
						data-place-hit
						disabled={!!picking}
						onclick={() => onpick(hit)}
						class="flex min-h-16 w-full items-center gap-3 px-4 py-3 text-left transition hover:bg-wash focus-visible:bg-wash disabled:cursor-wait {picking && picking !== hit.place_id ? 'opacity-50' : ''}"
					>
						<span class="grid size-10 shrink-0 place-items-center rounded-full bg-accent-100 text-accent-txt" aria-hidden="true">
							<svg viewBox="0 0 20 20" class="size-5" fill="currentColor"
								><path fill-rule="evenodd" d="M10 1.75a6.25 6.25 0 0 0-6.25 6.25c0 4.5 5.2 9.36 5.73 9.85a.75.75 0 0 0 1.04 0c.53-.49 5.73-5.35 5.73-9.85A6.25 6.25 0 0 0 10 1.75Zm0 8.5a2.25 2.25 0 1 0 0-4.5 2.25 2.25 0 0 0 0 4.5Z" clip-rule="evenodd" /></svg
							>
						</span>
						<span class="min-w-0 flex-1">
							<span class="block font-semibold break-words">{hit.name}</span>
							{#if hit.address}<span class="block text-sm text-slate break-words">{hit.address}</span>{/if}
						</span>
						{#if picking === hit.place_id}
							<span class="size-5 shrink-0 animate-spin rounded-full border-2 border-ink border-r-transparent" aria-hidden="true"></span>
							<span class="sr-only">{t('onb.find.opening')}</span>
						{:else}
							<svg viewBox="0 0 20 20" class="size-4 shrink-0 text-slate" fill="currentColor" aria-hidden="true"
								><path d="M7.2 4.2a.75.75 0 0 1 1.06 0l5.25 5.25a.75.75 0 0 1 0 1.06L8.26 15.8a.75.75 0 1 1-1.06-1.06L11.94 10 7.2 5.26a.75.75 0 0 1 0-1.06Z" /></svg
							>
						{/if}
					</button>
				</li>
			{/each}
		</ul>
	{/if}

	<div class="flex flex-wrap items-center gap-x-2 text-sm">
		<span class="text-slate">{t('onb.find.cant_find')}</span>
		<button type="button" class="inline-flex min-h-11 items-center font-semibold text-ink underline decoration-rule-2 underline-offset-4 hover:decoration-ink" onclick={onmanual}
			>{t('onb.find.manual')}</button
		>
	</div>
</div>
