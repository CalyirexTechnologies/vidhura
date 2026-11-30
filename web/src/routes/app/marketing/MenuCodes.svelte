<script lang="ts">
	import QRCode from 'qrcode';
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import LoadFailed from './LoadFailed.svelte';
	import { run, sayProblem, type MenuLink } from './marketing.ts';

	// The menu code for each outlet and each table (GET /marketing/menu-links/), drawn as a QR code like the one on a
	// bill. A guest scans it, gives their email to open the menu, and joins the email list. The outlet picked on this
	// device narrows the list; with none picked, every outlet shows.
	let links = $state<MenuLink[]>([]);
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let problem = $state('');
	let qr = $state<Record<string, string>>({});
	let copied = $state('');
	let timer: ReturnType<typeof setTimeout> | undefined;

	async function load(location: string) {
		status = 'loading';
		const res = await run(api.GET('/api/marketing/menu-links/', { params: { query: { location: location || undefined } } }));
		if (!res.data) {
			problem = sayProblem(res.problem);
			status = 'error';
			return;
		}
		links = res.data;
		status = 'ready';
		const drawn: Record<string, string> = {};
		await Promise.all(
			links.map(async (l) => {
				drawn[l.url] = await QRCode.toString(l.url, { type: 'svg', margin: 0, width: 88, errorCorrectionLevel: 'M' }).catch(() => '');
			})
		);
		qr = drawn;
	}

	$effect(() => {
		const location = app.location;
		untrack(() => load(location));
	});

	$effect(() => () => clearTimeout(timer));

	async function copy(url: string) {
		let ok = false;
		try {
			await navigator.clipboard.writeText(url);
			ok = true;
		} catch {
			// Older browsers, or no permission: copy through a hidden text box.
			const box = document.createElement('textarea');
			box.value = url;
			box.setAttribute('readonly', '');
			box.style.position = 'fixed';
			box.style.opacity = '0';
			document.body.append(box);
			box.select();
			ok = document.execCommand('copy');
			box.remove();
		}
		if (!ok) return;
		copied = url;
		clearTimeout(timer);
		timer = setTimeout(() => (copied = ''), 2000);
	}

	/** A code as shown: its title and line under it, and its name for screen readers ("Table 3, Indiranagar"). */
	type Code = MenuLink & { title: string; sub: string; label: string };
	/** The codes by outlet: the list comes outlet first, then its tables. The outlet's own code leads its group. */
	const groups = $derived.by(() => {
		const many = links.filter((l) => l.kind === 'outlet').length > 1;
		const out: { outlet: string; codes: Code[] }[] = [];
		for (const l of links) {
			if (l.kind === 'outlet' || !out.length) out.push({ outlet: l.kind === 'outlet' ? l.name : '', codes: [] });
			const outlet = out[out.length - 1].outlet;
			out[out.length - 1].codes.push(
				l.kind === 'outlet'
					? { ...l, title: t('mkt.codes.outlet_title'), sub: t('mkt.codes.outlet_hint'), label: l.name }
					: { ...l, title: l.name, sub: l.floor || t('mkt.codes.table'), label: many && outlet ? `${l.name}, ${outlet}` : l.name }
			);
		}
		return out;
	});
	const named = $derived(groups.length > 1);
	const action =
		'inline-flex min-h-11 items-center justify-center gap-1.5 rounded-lg px-3 text-sm font-semibold whitespace-nowrap transition';
</script>

<section class="rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5" aria-labelledby="mkt-codes-title" aria-busy={status === 'loading'}>
	<h2 id="mkt-codes-title" class="mb-1 text-lg font-extrabold">{t('mkt.codes.title')}</h2>
	<p class="mb-4 max-w-2xl text-sm text-slate">{t('mkt.codes.intro')}</p>

	{#if status === 'error' && !links.length}
		<LoadFailed message={problem} onretry={() => load(app.location)} />
	{:else if status === 'loading' && !links.length}
		<ul class="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3" aria-hidden="true">
			{#each [0, 1, 2] as i (i)}<li class="h-28 animate-pulse rounded-xl bg-wash"></li>{/each}
		</ul>
	{:else if !links.length}
		<p class="rounded-xl bg-wash p-3 text-sm text-ink-2">{t('mkt.codes.none')}</p>
	{:else}
		<div class="flex flex-col gap-5 {status === 'loading' ? 'opacity-60' : ''}">
			{#each groups as g, gi (gi)}
				<div>
					{#if named && g.outlet}<h3 class="mb-2 font-extrabold [overflow-wrap:break-word]">{g.outlet}</h3>{/if}
					<ul class="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4" aria-label={named ? g.outlet : undefined}>
						{#each g.codes as l (l.url)}
							<li class="flex h-full items-center gap-3 rounded-xl bg-wash p-3">
								<div class="grid size-24 shrink-0 place-items-center rounded-lg bg-paper p-1.5 ring-1 ring-rule [&_svg]:size-full" aria-hidden="true">
									{#if qr[l.url]}{@html qr[l.url]}{/if}
								</div>
								<div class="flex min-w-0 flex-1 flex-col gap-1">
									<p class="font-bold [overflow-wrap:break-word]">{l.title}</p>
									<p class="text-xs text-slate">{l.sub}</p>
									<div class="mt-1 flex flex-wrap gap-1.5">
										<button
											type="button"
											class="{action} bg-paper text-ink shadow-[inset_0_0_0_1px_var(--color-rule-2)] hover:bg-surface"
											aria-label={t('mkt.codes.copy_for', { name: l.label })}
											onclick={() => copy(l.url)}
										>
											{#if copied === l.url}
												<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
													><path d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.6l7.3-7.3a1 1 0 0 1 1.4 0Z" /></svg
												>
												{t('common.copied')}
											{:else}
												{t('mkt.codes.copy')}
											{/if}
										</button>
										<a
											class="{action} text-ink-2 hover:bg-surface hover:text-ink"
											href={l.url}
											target="_blank"
											rel="noopener"
											aria-label={t('mkt.codes.open_for', { name: l.label })}>{t('mkt.codes.open')}</a
										>
									</div>
								</div>
							</li>
						{/each}
					</ul>
				</div>
			{/each}
		</div>
		<p class="sr-only" role="status">{copied ? t('common.copied') : ''}</p>
	{/if}
</section>
