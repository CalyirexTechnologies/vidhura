<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import type { FieldErrors } from '#lib/api/errors.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import AiWriter from './AiWriter.svelte';
	import CampaignCard from './CampaignCard.svelte';
	import type { MarketingData } from './data.svelte.ts';
	import EmailPreview from './EmailPreview.svelte';
	import LoadFailed from './LoadFailed.svelte';
	import {
		audienceHint,
		audienceLabel,
		blankOffer,
		dateLabel,
		EMAIL_AUDIENCES,
		offerBody,
		offerLive,
		offerRules,
		peopleLabel,
		reachLabel,
		run,
		sayProblem,
		type AudienceKey,
		type Campaign,
		type OfferDraft,
		type SendBy
	} from './marketing.ts';
	import OfferFields from './OfferFields.svelte';
	import WhatsAppPreview from './WhatsAppPreview.svelte';

	// A campaign, one step at a time: WhatsApp or email and who gets it, the offer that measures it, the message
	// (written with the AI or by hand; an email also has a subject), then a preview with the cost. Creating makes a
	// draft; sending is a separate, confirmed step. Emails only go to people who gave their email and said yes.
	let {
		data,
		start = null,
		onclose,
		onchanged,
		onemaillist
	}: {
		data: MarketingData;
		start?: AudienceKey | null;
		onclose: () => void;
		onchanged: (c: Campaign) => void;
		/** Open the Email list tab (to add emails or print the menu codes). */
		onemaillist?: () => void;
	} = $props();

	type Step = 'audience' | 'offer' | 'message' | 'review';
	const STEPS: Step[] = ['audience', 'offer', 'message', 'review'];
	/** A code to suggest for a new offer, by who it is for. */
	const CODES: Partial<Record<AudienceKey, string>> = {
		slipping: 'COMEBACK10',
		lapsed: 'MISSYOU15',
		birthday: 'BDAY10',
		new: 'WELCOME10',
		regular: 'THANKYOU10',
		big_spenders: 'THANKYOU10',
		loyalty: 'POINTS10',
		subscribers: 'HELLO10',
		table_scan: 'WELCOME10'
	};

	// svelte-ignore state_referenced_locally
	let audience = $state<AudienceKey | ''>(start ?? '');
	// The two list-wide email groups only exist by email; every other group starts on WhatsApp, as before.
	// svelte-ignore state_referenced_locally
	let by = $state<SendBy>(start && EMAIL_AUDIENCES.includes(start) ? 'email' : 'whatsapp');
	let subject = $state('');
	let step = $state<Step>('audience');
	let offerChoice = $state<'none' | 'new' | string>('none');
	let offerId = $state<string | null>(null);
	let newOffer = $state<OfferDraft>(blankOffer());
	let offerFields = $state<FieldErrors>({});
	let goal = $state('');
	let message = $state('');
	let draftIndex = $state(-1);
	let ownWords = $state(false);
	let name = $state('');
	let fields = $state<FieldErrors>({});
	let problem = $state('');
	let saving = $state(false);
	let created = $state<Campaign | null>(null);

	onMount(() => {
		data.loadAudiences(true);
		data.loadOffers();
		data.loadContacts(true);
	});

	const email = $derived(by === 'email');
	const chosen = $derived(email ? data.emailAudience(audience) : data.audience(audience));
	const count = $derived(chosen?.count ?? 0);
	/** Emails are free; WhatsApp costs a little per message. */
	const estimate = $derived(email ? 0 : count * data.price);
	const business = $derived(app.session?.tenant.name ?? '');
	const liveOffers = $derived(data.offers.filter(offerLive));
	const offer = $derived(data.offer(offerId));
	const index = $derived(STEPS.indexOf(step));
	const noName = $derived(!!message.trim() && !message.includes('{name}'));

	async function go(next: Step) {
		problem = '';
		step = next;
		await tick();
		document.getElementById('mkt-builder')?.scrollIntoView({ block: 'start', behavior: 'smooth' });
	}

	function pickAudience(key: AudienceKey) {
		audience = key;
		goal = '';
	}

	/** WhatsApp or email. The group stays picked when it can be reached the new way too. */
	function pickChannel(next: SendBy) {
		if (by === next) return;
		by = next;
		problem = '';
		const still = next === 'email' ? data.emailAudience(audience) : data.audience(audience);
		if (!still?.count) audience = '';
		goal = '';
	}

	function toOffer() {
		if (!audience || !count) {
			problem = t('mkt.b.pick_audience');
			return;
		}
		if (offerChoice === 'new' && !newOffer.code) newOffer = blankOffer(CODES[audience] ?? 'SAVE10');
		go('offer');
	}

	async function toMessage() {
		if (offerChoice === 'new') {
			const { body, errors } = offerBody(newOffer);
			offerFields = errors;
			if (!body) return;
			saving = true;
			problem = '';
			const res = await run(api.POST('/api/marketing/offers/', { body }));
			saving = false;
			if (!res.data) {
				offerFields = res.problem.fields;
				problem = res.problem.message || (Object.keys(offerFields).length ? t('mkt.f.check') : t('common.error'));
				return;
			}
			data.putOffer(res.data);
			offerId = res.data.id;
			offerChoice = res.data.id;
		} else {
			offerId = offerChoice === 'none' ? null : offerChoice;
		}
		if (!goal) goal = t(`mkt.goal.${audience}`);
		if (email && !subject.trim()) subject = t('mkt.b.subject_starter', { business });
		go('message');
	}

	function chooseNew() {
		offerChoice = 'new';
		newOffer = blankOffer(CODES[audience as AudienceKey] ?? 'SAVE10');
		offerFields = {};
	}

	async function writeOwn() {
		ownWords = true;
		draftIndex = -1;
		if (!message.trim()) message = t('mkt.b.starter');
		await tick();
		document.getElementById('mkt-message')?.focus();
	}

	function toReview() {
		fields = {};
		if (email && !subject.trim()) {
			fields = { subject: t('mkt.b.subject_needed') };
			document.getElementById('mkt-subject')?.focus();
			return;
		}
		if (!message.trim()) {
			fields = { message: t('mkt.b.message_needed') };
			return;
		}
		if (!name) name = `${audienceLabel(audience)} · ${dateLabel(new Date().toISOString())}`;
		go('review');
	}

	async function create() {
		fields = {};
		if (!name.trim()) {
			fields = { name: t('mkt.b.name_needed') };
			return;
		}
		saving = true;
		problem = '';
		const res = await run(
			api.POST('/api/marketing/campaigns/', {
				body: {
					name: name.trim(),
					message: message.trim(),
					audience: audience as AudienceKey,
					offer: offerId,
					channel: by,
					subject: email ? subject.trim() : ''
				}
			})
		);
		saving = false;
		if (!res.data) {
			fields = res.problem.fields;
			problem = sayProblem(res.problem);
			return;
		}
		created = res.data;
		onchanged(res.data);
		await tick();
		document.getElementById('mkt-builder')?.scrollIntoView({ block: 'start', behavior: 'smooth' });
	}

	function changed(c: Campaign) {
		created = c;
		onchanged(c);
	}

	const CHANNELS: SendBy[] = ['whatsapp', 'email'];
	const ICONS: Record<SendBy, string> = {
		whatsapp:
			'M10 2.5c-4.4 0-8 3.1-8 7 0 1.9.9 3.7 2.4 5l-.7 2.6a.6.6 0 0 0 .86.68L7.6 16.3c.77.2 1.57.3 2.4.3 4.4 0 8-3.1 8-7s-3.6-7-8-7Z',
		email:
			'M3.5 4h13A1.5 1.5 0 0 1 18 5.5v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 2 14.5v-9A1.5 1.5 0 0 1 3.5 4Zm.3 1.6L10 10.1l6.2-4.5H3.8Zm12.6 1.5-5.95 4.32a.75.75 0 0 1-.9 0L3.6 7.1v7.3h12.8V7.1Z'
	};

	/** Who each way reaches: "12 customers said yes · ₹1 a message", "8 people signed up · free". */
	function channelHint(c: SendBy): string {
		if (c === 'email') return data.contacts ? t('mkt.ch.email_hint', { people: reachLabel(data.subscribed, 'email') }) : '';
		return data.audiences.length ? t('mkt.ch.whatsapp_hint', { people: peopleLabel(data.optedIn), price: rupees(data.price) }) : '';
	}

	const card = 'flex w-full min-w-0 flex-col gap-1 rounded-2xl bg-paper p-4 text-left ring-1 transition disabled:cursor-not-allowed disabled:opacity-50';
</script>

{#snippet group(a: { key: AudienceKey; label: string; count: number })}
	<button
		type="button"
		role="radio"
		aria-checked={audience === a.key}
		disabled={!a.count}
		class="{card} {audience === a.key ? 'ring-2 ring-ink' : 'ring-rule hover:ring-rule-2'}"
		onclick={() => pickAudience(a.key)}
	>
		<span class="flex w-full items-start justify-between gap-2">
			<span class="font-bold">{audienceLabel(a.key, a.label)}</span>
			<span class="shrink-0 text-lg font-extrabold tabular">{formatNumber(a.count)}</span>
		</span>
		<span class="text-sm text-slate">{audienceHint(a.key)}</span>
	</button>
{/snippet}

<section id="mkt-builder" class="scroll-mt-4" aria-labelledby="mkt-builder-title">
	<div class="mb-4 flex items-center justify-between gap-3">
		<h2 id="mkt-builder-title" class="text-2xl font-extrabold">{t('mkt.b.title')}</h2>
		<Button class="min-h-11" variant="ghost" onclick={onclose}>{created ? t('mkt.b.back_to_list') : t('common.cancel')}</Button>
	</div>

	{#if !created}
		<ol class="mb-5 grid grid-cols-4 gap-1.5" aria-label={t('mkt.b.steps')}>
			{#each STEPS as s, i (s)}
				<li>
					<button
						type="button"
						class="flex min-h-11 w-full flex-col items-start gap-1 text-left disabled:cursor-default"
						disabled={i >= index}
						aria-current={s === step ? 'step' : undefined}
						onclick={() => go(s)}
					>
						<span class="h-1.5 w-full rounded-full {i <= index ? 'bg-accent' : 'bg-surface'}"></span>
						<span class="text-xs font-bold {s === step ? 'text-ink' : 'text-slate'}">{i + 1}. {t(`mkt.b.step.${s}`)}</span>
					</button>
				</li>
			{/each}
		</ol>
	{/if}

	{#if problem}<div class="mb-4"><Notice kind="danger">{problem}</Notice></div>{/if}

	{#if created}
		<div class="flex flex-col gap-4">
			{#if created.status === 'draft'}<Notice kind="success">{t('mkt.b.created')}</Notice>{/if}
			<CampaignCard campaign={created} price={data.price} emailReady={data.emailReady} onchanged={changed} />
			<div><Button class="min-h-11" variant="secondary" onclick={onclose}>{t('mkt.b.back_to_list')}</Button></div>
		</div>
	{:else if step === 'audience'}
		<!-- WhatsApp or email first: each reaches its own list of people who said yes. -->
		<p id="mkt-by-q" class="mb-2 font-bold">{t('mkt.b.by_q')}</p>
		<div class="mb-6 grid grid-cols-2 gap-2" role="radiogroup" aria-labelledby="mkt-by-q">
			{#each CHANNELS as c (c)}
				<button type="button" role="radio" aria-checked={by === c} class="{card} {by === c ? 'ring-2 ring-ink' : 'ring-rule hover:ring-rule-2'}" onclick={() => pickChannel(c)}>
					<span class="flex items-center gap-2 font-bold">
						<svg viewBox="0 0 20 20" class="size-5 shrink-0 text-ink-2" fill="currentColor" aria-hidden="true"><path d={ICONS[c]} /></svg>
						{t(`mkt.ch.${c}`)}
					</span>
					<span class="text-sm text-slate">{channelHint(c)}</span>
				</button>
			{/each}
		</div>
		{#if email}
			{#if data.contactsState === 'error' && !data.contacts}
				<LoadFailed message={data.contactsError} onretry={() => data.loadContacts(true)} />
			{:else if !data.contacts}
				<div class="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3" aria-hidden="true">
					{#each [0, 1, 2, 3, 4, 5] as i (i)}<div class="h-24 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
				</div>
			{:else}
				<p class="mb-1 font-bold">{t('mkt.b.who')}</p>
				<p class="mb-4 text-sm text-slate">
					{t('mkt.email.optin_count', { n: formatNumber(data.subscribed), total: formatNumber(data.contacts.total) })}
					{t('mkt.b.only_yes_email')}
				</p>
				{#if !data.subscribed}
					<div class="mb-4">
						<Notice kind="warning">
							{t('mkt.email.none_hint')}
							{#if onemaillist}<button type="button" class="font-bold underline underline-offset-4" onclick={onemaillist}>{t('mkt.email.open_list')}</button>{/if}
						</Notice>
					</div>
				{/if}
				<div class="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3" role="radiogroup" aria-label={t('mkt.b.who')}>
					{#each data.emailAudiences as a (a.key)}{@render group(a)}{/each}
				</div>
				<div class="mt-5 flex flex-wrap items-center justify-end gap-3">
					{#if chosen && count}<span class="text-sm text-slate">{t('mkt.b.reach_email', { people: reachLabel(count, by) })}</span>{/if}
					<Button class="min-h-11" disabled={!count} onclick={toOffer}>{t('common.next')}</Button>
				</div>
			{/if}
		{:else if data.audiencesState === 'error' && !data.audiences.length}
			<LoadFailed message={data.audiencesError} onretry={() => data.loadAudiences(true)} />
		{:else if !data.audiences.length}
			<div class="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3" aria-hidden="true">
				{#each [0, 1, 2, 3, 4, 5] as i (i)}<div class="h-24 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>{/each}
			</div>
		{:else}
			<p class="mb-1 font-bold">{t('mkt.b.who')}</p>
			<p class="mb-4 text-sm text-slate">{t('mkt.optin_count', { n: formatNumber(data.optedIn), total: formatNumber(data.customers) })} {t('mkt.b.only_yes')}</p>
			{#if !data.optedIn}<div class="mb-4"><Notice kind="warning">{t('mkt.no_optins_hint')}</Notice></div>{/if}
			<div class="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3" role="radiogroup" aria-label={t('mkt.b.who')}>
				{#each data.audiences as a (a.key)}{@render group(a)}{/each}
			</div>
			<div class="mt-5 flex flex-wrap items-center justify-end gap-3">
				{#if chosen && count}<span class="text-sm text-slate">{t('mkt.b.reach', { people: peopleLabel(count), cost: rupees(estimate) })}</span>{/if}
				<Button class="min-h-11" disabled={!count} onclick={toOffer}>{t('common.next')}</Button>
			</div>
		{/if}
	{:else if step === 'offer'}
		<p class="mb-1 font-bold">{t('mkt.b.offer_q')}</p>
		<p class="mb-4 text-sm text-slate">{t('mkt.b.offer_hint')}</p>
		<div class="grid grid-cols-1 gap-2 sm:grid-cols-2" role="radiogroup" aria-label={t('mkt.b.offer_q')}>
			<button type="button" role="radio" aria-checked={offerChoice === 'none'} class="{card} {offerChoice === 'none' ? 'ring-2 ring-ink' : 'ring-rule hover:ring-rule-2'}" onclick={() => (offerChoice = 'none')}>
				<span class="font-bold">{t('mkt.b.no_offer')}</span>
				<span class="text-sm text-slate">{t('mkt.b.no_offer_hint')}</span>
			</button>
			{#each liveOffers as o (o.id)}
				<button type="button" role="radio" aria-checked={offerChoice === o.id} class="{card} {offerChoice === o.id ? 'ring-2 ring-ink' : 'ring-rule hover:ring-rule-2'}" onclick={() => (offerChoice = o.id)}>
					<span class="font-extrabold tracking-wider [overflow-wrap:anywhere]">{o.code}</span>
					<span class="text-sm text-slate">{offerRules(o)}</span>
				</button>
			{/each}
			<button type="button" role="radio" aria-checked={offerChoice === 'new'} class="{card} {offerChoice === 'new' ? 'ring-2 ring-ink' : 'ring-rule hover:ring-rule-2'}" onclick={chooseNew}>
				<span class="font-bold">{t('mkt.b.new_offer')}</span>
				<span class="text-sm text-slate">{t('mkt.b.new_offer_hint')}</span>
			</button>
		</div>
		{#if offerChoice === 'new'}
			<div class="mt-4 rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5">
				<OfferFields bind:draft={newOffer} fields={offerFields} />
			</div>
		{/if}
		<div class="mt-5 flex flex-wrap justify-between gap-2">
			<Button class="min-h-11" variant="ghost" onclick={() => go('audience')}>{t('common.back')}</Button>
			<Button class="min-h-11" loading={saving} onclick={toMessage}>{offerChoice === 'new' ? t('mkt.b.make_and_next') : t('common.next')}</Button>
		</div>
	{:else if step === 'message'}
		<p class="mb-1 font-bold">{t('mkt.b.message_q')}</p>
		<p class="mb-4 text-sm text-slate">
			{t('mkt.b.message_for', { who: audienceLabel(audience), people: reachLabel(count, by) })}{offer ? ` ${t('mkt.b.with_code', { code: offer.code })}` : ''}
		</p>
		{#if email}
			<!-- An email needs a subject: the line people see in their inbox. -->
			<div class="mb-4">
				<Field id="mkt-subject" label={t('mkt.b.subject')} hint={t('mkt.b.subject_hint')} error={fields.subject}>
					<input id="mkt-subject" class="input" maxlength="150" bind:value={subject} aria-invalid={fields.subject ? 'true' : undefined} />
				</Field>
			</div>
		{/if}
		<div class="rounded-2xl bg-paper p-4 ring-1 ring-rule sm:p-5">
			<AiWriter
				channel="whatsapp"
				audience={audience}
				offer={offerId}
				bind:goal
				chosen={draftIndex}
				onpick={async (d, i) => {
					message = d.text;
					draftIndex = i;
					ownWords = false;
					await tick();
					document.getElementById('mkt-message')?.scrollIntoView({ block: 'center', behavior: 'smooth' });
				}}
			/>
		</div>
		{#if message || ownWords}
			<div class="mt-4 flex flex-col gap-2">
				<Field id="mkt-message" label={t('mkt.b.edit')} hint={t('mkt.b.name_hint')} error={fields.message}>
					<textarea id="mkt-message" class="input min-h-36 resize-y" maxlength="1000" rows="6" bind:value={message} aria-invalid={fields.message ? 'true' : undefined}></textarea>
				</Field>
				<p class="text-right text-xs text-slate tabular">{formatNumber(message.length)} / 1,000</p>
				{#if noName}<Notice kind="warning">{t('mkt.b.no_name')}</Notice>{/if}
			</div>
		{:else}
			<p class="mt-4 text-sm text-slate">
				{t('mkt.b.or')} <button type="button" class="font-bold text-ink underline underline-offset-4" onclick={writeOwn}>{t('mkt.b.write_own')}</button>
			</p>
		{/if}
		<div class="mt-5 flex flex-wrap justify-between gap-2">
			<Button class="min-h-11" variant="ghost" onclick={() => go('offer')}>{t('common.back')}</Button>
			<Button class="min-h-11" disabled={!message.trim()} onclick={toReview}>{t('mkt.b.to_preview')}</Button>
		</div>
	{:else}
		<div class="grid grid-cols-1 gap-5 lg:grid-cols-2">
			{#if email}
				<EmailPreview {subject} {message} code={offer?.code ?? ''} />
			{:else}
				<WhatsAppPreview {message} />
			{/if}
			<div class="flex flex-col gap-4">
				<dl class="grid grid-cols-2 gap-3 rounded-2xl bg-paper p-4 text-sm ring-1 ring-rule">
					<div class="col-span-2">
						<dt class="text-xs text-slate">{t('mkt.b.goes_to')}</dt>
						<dd class="font-bold">{audienceLabel(audience)} · {reachLabel(count, by)}</dd>
					</div>
					<div>
						<dt class="text-xs text-slate">{t('mkt.b.offer')}</dt>
						<dd class="font-bold [overflow-wrap:anywhere]">{offer ? `${offer.code} · ${offerRules(offer)}` : t('mkt.b.no_offer')}</dd>
					</div>
					<div>
						<dt class="text-xs text-slate">{t('mkt.b.cost')}</dt>
						{#if email}
							<dd class="font-bold">{t('mkt.b.free_email')}</dd>
						{:else}
							<dd class="font-bold tabular">{rupees(estimate)}</dd>
							<dd class="text-xs text-slate tabular">{t('mkt.b.cost_math', { n: formatNumber(count), price: rupees(data.price) })}</dd>
						{/if}
					</div>
				</dl>
				<Field id="mkt-camp-name" label={t('mkt.b.name')} hint={t('mkt.b.name_label_hint')} error={fields.name}>
					<input id="mkt-camp-name" class="input" maxlength="120" bind:value={name} aria-invalid={fields.name ? 'true' : undefined} />
				</Field>
				<p class="text-sm text-slate">{t('mkt.b.draft_first')}</p>
				{#if email && !data.emailReady}<Notice kind="info">{t('mkt.email.not_ready')}</Notice>{/if}
				<div class="flex flex-wrap justify-between gap-2">
					<Button class="min-h-11" variant="ghost" onclick={() => go('message')}>{t('common.back')}</Button>
					<Button class="min-h-11" loading={saving} onclick={create}>{t('mkt.b.create')}</Button>
				</div>
			</div>
		</div>
	{/if}
</section>
