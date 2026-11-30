<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import type { FieldErrors } from '#lib/api/errors.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import type { MarketingData } from './data.svelte.ts';
	import {
		aiProblem,
		blankOffer,
		codeFromHandle,
		fileForm,
		isYouTube,
		METRICS,
		metricsSource,
		offerBody,
		offerValue,
		paiseInput,
		PLATFORMS,
		readNumber,
		readPaise,
		run,
		sayProblem,
		STATUSES,
		today,
		type AiProblem,
		type Influencer,
		type InfluencerStatus,
		type Metric,
		type OfferDraft
	} from './marketing.ts';
	import OfferFields from './OfferFields.svelte';

	// Add or change a collaboration. A new creator gets their own offer code by default: it is saved first, then the
	// collaboration with that code. A fee on a posted or done collaboration goes into Expenses (marketing) by itself.
	// "How did the post do?" takes the post's numbers three ways: the AI reads an insights screenshot, the server
	// fetches a YouTube video's public counts, or the owner types them.
	let { open = $bindable(false), collab, data, onsaved }: { open?: boolean; collab: Influencer | null; data: MarketingData; onsaved: (c: Influencer) => void } =
		$props();

	type Draft = {
		name: string;
		handle: string;
		platform: string;
		followers: string;
		fee: string;
		status: InfluencerStatus;
		posted_on: string;
		post_url: string;
		note: string;
	} & Record<Metric, string>;
	type CodeMode = 'new' | 'existing' | 'none';

	const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
	const canCredits = $derived(app.can('business.credits.view'));
	// Only a different collaboration starts the form over; a fresh copy of the same one (after reading a screenshot)
	// must not wipe what is being typed.
	const collabId = $derived(collab?.id ?? null);

	let draft = $state<Draft>(blank());
	let mode = $state<CodeMode>('new');
	let offerId = $state('');
	let newOffer = $state<OfferDraft>(blankOffer());
	let suggested = '';
	let fields = $state<FieldErrors>({});
	let offerFields = $state<FieldErrors>({});
	let problem = $state('');
	let saving = $state(false);

	let fileInput = $state<HTMLInputElement | null>(null);
	let reading = $state(false);
	let fetching = $state(false);
	let numbersProblem = $state<(AiProblem & { offerScreenshot?: boolean }) | null>(null);
	let numbersDone = $state('');

	const numbersSource = $derived(collab ? metricsSource(collab.metrics_source, collab.metrics_at) : '');
	const hasNumbers = $derived(METRICS.some((k) => draft[k].trim()));
	const showNumbers = $derived(draft.status !== 'planned' || hasNumbers);

	function blank(): Draft {
		return {
			name: '',
			handle: '',
			platform: 'instagram',
			followers: '',
			fee: '',
			status: 'planned',
			posted_on: '',
			post_url: '',
			note: '',
			views: '',
			reach: '',
			likes: '',
			comments: '',
			shares: '',
			saves: ''
		};
	}

	const numberInput = (n: number | null | undefined) => (n === null || n === undefined ? '' : String(n));

	/** Put the post numbers (and followers, which a screenshot may show) from the server into the form. */
	function takeNumbers(c: Influencer) {
		for (const k of METRICS) draft[k] = numberInput(c[k]);
		if (c.followers) draft.followers = String(c.followers);
	}

	$effect(() => {
		if (!open) return;
		const id = collabId;
		untrack(() => {
			const c = id ? collab : null;
			data.loadOffers();
			fields = {};
			offerFields = {};
			problem = '';
			numbersProblem = null;
			numbersDone = '';
			newOffer = blankOffer();
			suggested = '';
			if (c) {
				draft = {
					...blank(),
					name: c.name,
					handle: c.handle,
					platform: c.platform ?? 'instagram',
					followers: c.followers ? String(c.followers) : '',
					fee: c.fee_paise ? paiseInput(c.fee_paise) : '',
					status: c.status ?? 'planned',
					posted_on: c.posted_on ?? '',
					post_url: c.post_url ?? '',
					note: c.note ?? ''
				};
				takeNumbers(c);
				mode = c.offer ? 'existing' : 'none';
				offerId = c.offer ?? '';
			} else {
				draft = blank();
				mode = 'new';
				offerId = '';
			}
		});
	});

	// Suggest a code from the handle (BLRFOODIE10) until the owner types their own.
	$effect(() => {
		const next = codeFromHandle(draft.handle, Number(newOffer.value) || 0);
		untrack(() => {
			if (newOffer.code === suggested) newOffer.code = next;
			suggested = next;
		});
	});

	function setStatus(s: InfluencerStatus) {
		draft.status = s;
		if (s !== 'planned' && !draft.posted_on) draft.posted_on = today();
	}

	/** The server answered with the numbers saved: show them, and tell the list. */
	function numbersSaved(c: Influencer, message: string) {
		takeNumbers(c);
		numbersDone = message;
		onsaved(c);
	}

	async function readScreenshot(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file || !collab) return;
		numbersProblem = null;
		numbersDone = '';
		if (!IMAGE_TYPES.includes(file.type) || file.size > 6_000_000) {
			numbersProblem = { kind: 'other', message: t('mkt.m.file_bad') };
			return;
		}
		reading = true;
		const res = await run(
			api.POST('/api/marketing/influencers/{id}/read-insights/', {
				params: { path: { id: collab.id } },
				body: { image: '' },
				bodySerializer: () => fileForm('image', file)
			})
		);
		reading = false;
		if (res.data) numbersSaved(res.data, t('mkt.m.read_done'));
		else numbersProblem = aiProblem(res, t('mkt.m.screenshot_down'));
	}

	async function fetchYouTube() {
		if (!collab) return;
		numbersProblem = null;
		numbersDone = '';
		fetching = true;
		const res = await run(api.POST('/api/marketing/influencers/{id}/fetch-stats/', { params: { path: { id: collab.id } } }));
		fetching = false;
		if (res.data) numbersSaved(res.data, t('mkt.m.youtube_done'));
		else {
			// The server's words may already point to the screenshot; say it once.
			const message = sayProblem(res.problem);
			numbersProblem = { kind: 'other', message, offerScreenshot: !/screenshot/i.test(message) };
		}
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		const errors: FieldErrors = {};
		if (!draft.name.trim()) errors.name = t('mkt.inf.name_needed');
		if (!draft.handle.trim()) errors.handle = t('mkt.inf.handle_needed');
		const followers = readNumber(draft.followers);
		if (followers !== null && (Number.isNaN(followers) || !Number.isInteger(followers))) errors.followers = t('mkt.f.whole');
		const fee = readPaise(draft.fee);
		if (fee !== null && Number.isNaN(fee)) errors.fee_paise = t('mkt.f.number');
		if (mode === 'existing' && !offerId) errors.offer = t('mkt.inf.pick_code');
		// Post numbers go only when they changed, so numbers read from a screenshot keep saying so.
		const numbers: Partial<Record<Metric, number | null>> = {};
		for (const k of METRICS) {
			const n = readNumber(draft[k]);
			if (n !== null && (Number.isNaN(n) || !Number.isInteger(n))) errors[k] = t('mkt.f.whole');
			else if (n !== (collab?.[k] ?? null)) numbers[k] = n;
		}
		fields = errors;
		let offerErrors: FieldErrors = {};
		let offerBodyReady = null;
		if (mode === 'new') {
			const made = offerBody({ ...newOffer, name: newOffer.name || t('mkt.inf.offer_name', { name: draft.name.trim() || draft.handle.trim() }) });
			offerErrors = made.errors;
			// Marked as a creator's code, so the Offers list can say so.
			offerBodyReady = made.body ? { ...made.body, source: 'influencer' as const } : null;
		}
		offerFields = offerErrors;
		if (Object.keys(errors).length || Object.keys(offerErrors).length) return;

		saving = true;
		problem = '';
		let offer: string | null = mode === 'existing' ? offerId : null;
		if (mode === 'new' && offerBodyReady) {
			const res = await run(api.POST('/api/marketing/offers/', { body: offerBodyReady }));
			if (!res.data) {
				saving = false;
				offerFields = res.problem.fields;
				problem = res.problem.message || (Object.keys(offerFields).length ? t('mkt.f.check') : t('common.error'));
				return;
			}
			data.putOffer(res.data);
			offer = res.data.id;
			// If the collaboration fails below, a retry uses this code rather than making another.
			mode = 'existing';
			offerId = res.data.id;
		}
		const handle = draft.handle.trim();
		const body = {
			name: draft.name.trim(),
			handle: handle.startsWith('@') || draft.platform !== 'instagram' ? handle : `@${handle}`,
			platform: draft.platform,
			followers,
			fee_paise: fee ?? 0,
			offer,
			status: draft.status,
			posted_on: draft.status === 'planned' ? draft.posted_on || null : draft.posted_on || today(),
			post_url: draft.post_url.trim(),
			note: draft.note.trim(),
			...numbers
		};
		const res = collab
			? await run(api.PATCH('/api/marketing/influencers/{id}/', { params: { path: { id: collab.id } }, body }))
			: await run(api.POST('/api/marketing/influencers/', { body }));
		saving = false;
		if (!res.data) {
			fields = res.problem.fields;
			problem = res.problem.message || (Object.keys(fields).length ? t('mkt.f.check') : t('common.error'));
			return;
		}
		onsaved(res.data);
		open = false;
	}

	const seg = (on: boolean) =>
		`min-h-10 rounded-lg px-2 text-sm font-bold whitespace-nowrap transition ${on ? 'bg-paper text-ink shadow-sm ring-1 ring-rule' : 'text-slate hover:text-ink'}`;
</script>

{#snippet spinner()}
	<span class="size-4 animate-spin rounded-full border-2 border-current border-r-transparent" aria-hidden="true"></span>
{/snippet}

<Sheet bind:open title={collab ? collab.name : t('mkt.inf.new')}>
	<form class="flex flex-col gap-4" onsubmit={save} novalidate>
		{#if problem}<Notice kind="danger">{problem}</Notice>{/if}
		<Field id="inf-name" label={t('mkt.inf.name')} error={fields.name}>
			<input id="inf-name" class="input" maxlength="120" bind:value={draft.name} aria-invalid={fields.name ? 'true' : undefined} />
		</Field>
		<div class="grid grid-cols-2 gap-3">
			<Field id="inf-handle" label={t('mkt.inf.handle')} hint={t('mkt.inf.handle_hint')} error={fields.handle}>
				<input id="inf-handle" class="input" maxlength="60" autocomplete="off" spellcheck="false" bind:value={draft.handle} aria-invalid={fields.handle ? 'true' : undefined} />
			</Field>
			<Field id="inf-platform" label={t('mkt.inf.platform')} error={fields.platform}>
				<select id="inf-platform" class="input" bind:value={draft.platform}>
					{#each PLATFORMS as p (p)}<option value={p}>{t(`mkt.inf.platform.${p}`)}</option>{/each}
				</select>
			</Field>
		</div>
		<div class="grid grid-cols-2 gap-3">
			<Field id="inf-followers" label={t('mkt.inf.followers')} optional={t('common.optional')} error={fields.followers}>
				<input id="inf-followers" class="input tabular" inputmode="numeric" autocomplete="off" bind:value={draft.followers} aria-invalid={fields.followers ? 'true' : undefined} />
			</Field>
			<Field id="inf-fee" label={t('mkt.inf.fee_rupees')} error={fields.fee_paise}>
				<input id="inf-fee" class="input tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={draft.fee} aria-invalid={fields.fee_paise ? 'true' : undefined} />
			</Field>
		</div>
		<p class="-mt-2 text-sm text-slate">{t('mkt.inf.fee_hint')}</p>

		<fieldset class="flex flex-col gap-3 rounded-2xl bg-wash p-4">
			<legend class="sr-only">{t('mkt.inf.code')}</legend>
			<p class="font-extrabold" aria-hidden="true">{t('mkt.inf.code')}</p>
			<p class="-mt-2 text-sm text-slate">{t('mkt.inf.hint')}</p>
			<div class="grid grid-cols-3 gap-1 rounded-xl bg-surface p-1">
				{#each ['new', 'existing', 'none'] as const as m (m)}
					<button type="button" aria-pressed={mode === m} onclick={() => (mode = m)} class={seg(mode === m)}>{t(`mkt.inf.code_mode.${m}`)}</button>
				{/each}
			</div>
			{#if mode === 'new'}
				<OfferFields bind:draft={newOffer} fields={offerFields} showName={false} />
			{:else if mode === 'existing'}
				<Field id="inf-offer" label={t('mkt.inf.which_code')} error={fields.offer}>
					<select id="inf-offer" class="input" bind:value={offerId} aria-invalid={fields.offer ? 'true' : undefined}>
						<option value="" disabled>{t('mkt.inf.pick_code')}</option>
						{#each data.offers as o (o.id)}<option value={o.id}>{o.code} · {offerValue(o)}{o.is_active === false ? ` (${t('mkt.offer.off')})` : ''}</option>{/each}
					</select>
				</Field>
			{:else}
				<p class="text-sm text-ink-2">{t('mkt.inf.no_code')}</p>
			{/if}
		</fieldset>

		<fieldset>
			<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('mkt.inf.status')}</legend>
			<div class="grid grid-cols-3 gap-1 rounded-xl bg-wash p-1">
				{#each STATUSES as s (s)}
					<button type="button" aria-pressed={draft.status === s} onclick={() => setStatus(s)} class={seg(draft.status === s)}>{t(`mkt.inf.status.${s}`)}</button>
				{/each}
			</div>
		</fieldset>
		{#if draft.status !== 'planned'}
			<div class="grid grid-cols-2 gap-3">
				<Field id="inf-posted" label={t('mkt.inf.posted_on')} error={fields.posted_on}>
					<input id="inf-posted" type="date" class="input" bind:value={draft.posted_on} aria-invalid={fields.posted_on ? 'true' : undefined} />
				</Field>
				<Field id="inf-url" label={t('mkt.inf.post_url')} optional={t('common.optional')} error={fields.post_url}>
					<input id="inf-url" type="url" inputmode="url" class="input" maxlength="500" autocomplete="off" placeholder="https://" bind:value={draft.post_url} aria-invalid={fields.post_url ? 'true' : undefined} />
				</Field>
			</div>
		{/if}

		{#if showNumbers}
			<section class="flex flex-col gap-3 rounded-2xl bg-paper p-4 ring-1 ring-rule" aria-labelledby="inf-numbers" aria-busy={reading || fetching}>
				<div>
					<h3 id="inf-numbers" class="font-extrabold">{t('mkt.m.title')}</h3>
					<p class="text-sm text-slate">{t('mkt.m.intro')}</p>
					{#if numbersSource}<p class="mt-1 text-xs font-semibold text-ink-2">{numbersSource}</p>{/if}
				</div>

				{#if collab}
					<input bind:this={fileInput} type="file" accept="image/jpeg,image/png,image/webp" class="sr-only" tabindex="-1" aria-hidden="true" onchange={readScreenshot} />
					<div class="flex flex-wrap gap-2">
						<button
							type="button"
							class="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-accent px-4 text-sm font-bold text-paper transition hover:bg-accent-500 disabled:opacity-60"
							disabled={reading || fetching}
							onclick={() => fileInput?.click()}
						>
							{#if reading}{@render spinner()}{:else}
								<svg viewBox="0 0 20 20" class="size-5" fill="currentColor" aria-hidden="true"
									><path d="M10 3a.75.75 0 0 1 .53.22l3.5 3.5a.75.75 0 1 1-1.06 1.06l-2.22-2.22v6.69a.75.75 0 0 1-1.5 0V5.56L7.03 7.78a.75.75 0 0 1-1.06-1.06l3.5-3.5A.75.75 0 0 1 10 3ZM4 13.25a.75.75 0 0 1 .75.75v1.25c0 .14.11.25.25.25h10a.25.25 0 0 0 .25-.25V14a.75.75 0 0 1 1.5 0v1.25A1.75 1.75 0 0 1 15 17H5a1.75 1.75 0 0 1-1.75-1.75V14a.75.75 0 0 1 .75-.75Z" /></svg
								>
							{/if}
							{reading ? t('mkt.m.reading') : t('mkt.m.upload')}
						</button>
						{#if isYouTube(collab.post_url)}
							<Button variant="secondary" loading={fetching} disabled={reading} onclick={fetchYouTube}>{fetching ? t('mkt.m.fetching') : t('mkt.m.youtube')}</Button>
						{/if}
					</div>
					<p class="-mt-1 text-sm text-slate">{t('mkt.m.upload_hint')}</p>
					{#if isYouTube(draft.post_url) && draft.post_url.trim() !== (collab.post_url ?? '')}
						<p class="text-sm text-slate">{t('mkt.m.save_link_first')}</p>
					{/if}
				{:else}
					<p class="rounded-xl bg-wash p-3 text-sm text-ink-2">{t('mkt.m.save_first')}</p>
				{/if}

				{#if numbersDone}<Notice kind="success">{numbersDone}</Notice>{/if}
				{#if numbersProblem}
					<div class="flex flex-col gap-2">
						<Notice kind={numbersProblem.kind === 'other' ? 'danger' : 'warning'}>
							{numbersProblem.message}
							{#if numbersProblem.offerScreenshot}<span class="mt-1 block">{t('mkt.m.youtube_failed_hint')}</span>{/if}
						</Notice>
						{#if numbersProblem.kind === 'credits' && canCredits}<div><Button variant="secondary" href="/app/settings/credits">{t('mkt.top_up')}</Button></div>{/if}
					</div>
				{/if}

				<p class="text-sm font-bold text-ink-2">{collab ? t('mkt.m.type') : t('mkt.m.type_first')}</p>
				<div class="grid grid-cols-2 gap-3 sm:grid-cols-3">
					{#each METRICS as k (k)}
						<Field id="inf-{k}" label={t(`mkt.m.${k}`)} error={fields[k]}>
							<input
								id="inf-{k}"
								class="input tabular"
								inputmode="numeric"
								autocomplete="off"
								placeholder="—"
								bind:value={draft[k]}
								aria-invalid={fields[k] ? 'true' : undefined}
								disabled={reading || fetching}
							/>
						</Field>
					{/each}
				</div>
			</section>
		{/if}

		<Field id="inf-note" label={t('mkt.inf.note')} optional={t('common.optional')} error={fields.note}>
			<input id="inf-note" class="input" maxlength="300" bind:value={draft.note} />
		</Field>
		<div class="flex flex-wrap justify-end gap-2">
			<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={saving}>{collab ? t('common.save') : t('mkt.inf.add')}</Button>
		</div>
	</form>
</Sheet>
