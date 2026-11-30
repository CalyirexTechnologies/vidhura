<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import type { FieldErrors } from '#lib/api/errors.ts';
	import { formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import type { MarketingData } from './data.svelte.ts';
	import { blankOffer, offerBody, offerDraft, run, type Offer, type OfferDraft } from './marketing.ts';
	import OfferFields from './OfferFields.svelte';

	// Add or change an offer code.
	let { open = $bindable(false), offerId, data, onsaved }: { open?: boolean; offerId: string | null; data: MarketingData; onsaved?: (offer: Offer) => void } = $props();

	const offer = $derived(data.offer(offerId));
	let draft = $state<OfferDraft>(blankOffer());
	let fields = $state<FieldErrors>({});
	let problem = $state('');
	let saving = $state(false);

	$effect(() => {
		if (!open) return;
		const current = offer;
		untrack(() => {
			draft = current ? offerDraft(current) : blankOffer();
			fields = {};
			problem = '';
		});
	});

	async function save(event: SubmitEvent) {
		event.preventDefault();
		const { body, errors } = offerBody(draft);
		fields = errors;
		if (!body) return;
		saving = true;
		problem = '';
		const res = offerId
			? await run(api.PATCH('/api/marketing/offers/{id}/', { params: { path: { id: offerId } }, body }))
			: await run(api.POST('/api/marketing/offers/', { body }));
		saving = false;
		if (!res.data) {
			fields = res.problem.fields;
			problem = res.problem.message || (Object.keys(fields).length ? t('mkt.f.check') : t('common.error'));
			return;
		}
		data.putOffer(res.data);
		onsaved?.(res.data);
		open = false;
	}
</script>

<Sheet bind:open title={offer ? offer.code : t('mkt.offer.new')}>
	<form class="flex flex-col gap-4" onsubmit={save} novalidate>
		{#if problem}<Notice kind="danger">{problem}</Notice>{/if}
		{#if offer?.uses}
			<p class="rounded-xl bg-wash p-3 text-sm text-ink-2">{offer.uses === 1 ? t('mkt.offer.used_one') : t('mkt.offer.used', { n: formatNumber(offer.uses) })}</p>
		{/if}
		<OfferFields bind:draft {fields} rules />
		{#if offer}
			<label class="flex min-h-11 items-start gap-3 rounded-xl bg-wash p-3">
				<input type="checkbox" class="mt-0.5 size-5 shrink-0 accent-ink" bind:checked={draft.is_active} />
				<span>
					<span class="block font-semibold">{t('mkt.offer.on')}</span>
					<span class="block text-sm text-slate">{t('mkt.offer.on_hint')}</span>
				</span>
			</label>
		{/if}
		<div class="flex flex-wrap justify-end gap-2">
			<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={saving}>{offer ? t('common.save') : t('mkt.offer.add')}</Button>
		</div>
	</form>
</Sheet>
