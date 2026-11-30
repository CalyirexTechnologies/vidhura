<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { call, problem, sessionToken, type PlaceHit } from './loyalty.ts';

	// "Find your shop on Google" for one location: search as you type (one session token per search, as Google
	// asks), pick the right listing, and the location is linked to it.
	let { location, onlinked }: { location: { id: string; name: string }; onlinked: () => void } = $props();

	let opened = $state(false);
	let query = $state('');
	let session = '';
	let hits = $state<PlaceHit[]>([]);
	let searching = $state(false);
	let searched = $state(false);
	let error = $state('');
	let linking = $state('');
	let timer: ReturnType<typeof setTimeout> | undefined;
	let seq = 0;

	function start() {
		opened = true;
		session = sessionToken();
		query = '';
		hits = [];
		searched = false;
		error = '';
	}

	function close() {
		opened = false;
		clearTimeout(timer);
		session = '';
	}

	function onInput() {
		clearTimeout(timer);
		error = '';
		const q = query.trim();
		if (q.length < 3) {
			hits = [];
			searched = false;
			return;
		}
		timer = setTimeout(() => search(q), 400);
	}

	async function search(q: string) {
		const mine = ++seq;
		searching = true;
		const res = await call(api.GET('/api/integrations/google/places/', { params: { query: { q, session } } }));
		if (mine !== seq) return;
		searching = false;
		searched = true;
		if (res.data) {
			const body = res.data as unknown as { available?: boolean; results?: PlaceHit[] };
			if (body.available === false) error = t('loy.find.unavailable');
			hits = body.results ?? [];
		} else {
			error = problem(res);
			hits = [];
		}
	}

	async function link(hit: PlaceHit) {
		linking = hit.place_id;
		error = '';
		const res = await call(api.POST('/api/integrations/google/link/', { body: { location: location.id, place_id: hit.place_id } }));
		linking = '';
		if (res.data) {
			close();
			onlinked();
		} else error = problem(res);
	}
</script>

<div class="rounded-2xl bg-paper p-5 ring-1 ring-rule">
	<div class="flex flex-wrap items-center justify-between gap-3">
		<div class="min-w-0">
			<p class="font-extrabold">{location.name}</p>
			<p class="text-sm text-slate">{t('loy.find.not_linked')}</p>
		</div>
		{#if !opened}
			<Button variant="secondary" onclick={start}>
				<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"><path d="M8.5 3a5.5 5.5 0 0 1 4.38 8.82l3.65 3.65a.75.75 0 1 1-1.06 1.06l-3.65-3.65A5.5 5.5 0 1 1 8.5 3Zm0 1.5a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z" /></svg>
				{t('loy.find.button')}
			</Button>
		{:else}
			<Button variant="ghost" onclick={close}>{t('common.cancel')}</Button>
		{/if}
	</div>

	{#if opened}
		<div class="mt-4 flex flex-col gap-3">
			<div class="flex flex-col gap-1.5">
				<label for="loy-find-{location.id}" class="text-sm font-semibold text-ink-2">{t('loy.find.label')}</label>
				<div class="relative">
					<input
						id="loy-find-{location.id}"
						class="input pr-10"
						type="search"
						autocomplete="off"
						placeholder={t('loy.find.placeholder')}
						bind:value={query}
						oninput={onInput}
					/>
					{#if searching}
						<span class="absolute inset-y-0 right-3 flex items-center text-slate" aria-hidden="true"
							><span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent"></span></span
						>
					{/if}
				</div>
				<p class="text-sm text-slate">{t('loy.find.hint')}</p>
			</div>

			{#if error}<Notice kind="warning">{error}</Notice>{/if}

			{#if hits.length}
				<ul class="flex flex-col divide-y divide-rule rounded-xl ring-1 ring-rule" aria-live="polite">
					{#each hits as hit (hit.place_id)}
						<li class="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
							<span class="min-w-0 flex-1">
								<span class="block font-semibold">{hit.name}</span>
								{#if hit.address}<span class="block text-sm text-slate">{hit.address}</span>{/if}
							</span>
							<Button variant="secondary" loading={linking === hit.place_id} disabled={!!linking} onclick={() => link(hit)}>{t('loy.find.this_one')}</Button>
						</li>
					{/each}
				</ul>
			{:else if searched && !searching && !error}
				<p class="text-sm text-slate" role="status">{t('loy.find.none')}</p>
			{/if}
		</div>
	{/if}
</div>
