<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { BASES, call, problem, rupeeInput, toPaise, type Basis, type PayProfile } from './pay.ts';

	// How one person is paid: a monthly salary (for the days present and on paid leave), a day rate or an hourly rate.
	let {
		open = $bindable(false),
		person,
		profile,
		onsaved
	}: { open?: boolean; person: { id: string; name: string } | null; profile: PayProfile | null; onsaved: () => void } = $props();

	let basis = $state<Basis>('monthly');
	let amount = $state('');
	let workingDays = $state('26');
	let commission = $state('');
	let busy = $state(false);
	let error = $state('');
	let amountError = $state('');
	let daysError = $state('');

	$effect(() => {
		if (!open) return;
		untrack(() => {
			basis = profile?.basis ?? 'monthly';
			amount = rupeeInput(profile?.amount_paise);
			workingDays = String(profile?.working_days ?? 26);
			commission = profile?.commission_pct ? String(Number(profile.commission_pct)) : '';
			error = '';
			amountError = '';
			daysError = '';
		});
	});

	const paise = $derived(toPaise(amount));
	const wd = $derived(Math.round(Number(workingDays)));
	const pct = $derived(commission.trim() === '' ? 0 : Number(commission));
	let pctError = $state('');
	const example = $derived.by(() => {
		if (!(paise > 0)) return '';
		if (basis === 'monthly' && wd >= 1) return t('att.pay.form.example_monthly', { day: rupees(Math.round(paise / wd)), days: wd });
		if (basis === 'daily') return t('att.pay.form.example_daily', { month: rupees(paise * 26) });
		if (basis === 'hourly') return t('att.pay.form.example_hourly', { day: rupees(paise * 8) });
		return '';
	});

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (!person) return;
		error = '';
		amountError = Number.isNaN(paise) || amount.trim() === '' ? t('att.pay.form.need_amount') : '';
		daysError = basis === 'monthly' && !(wd >= 1 && wd <= 31) ? t('att.pay.form.need_days') : '';
		pctError = Number.isNaN(pct) || pct < 0 || pct > 100 ? t('att.pay.form.need_commission') : '';
		if (amountError || daysError || pctError) return;
		busy = true;
		const res = await call(
			api.PUT('/api/people/pay/', { body: { membership: person.id, basis, amount_paise: paise, working_days: basis === 'monthly' ? wd : (profile?.working_days ?? 26), commission_pct: String(pct) } })
		);
		busy = false;
		if (res.data) {
			open = false;
			onsaved();
		} else {
			const { message, fields } = readError(res.error);
			amountError = fields.amount_paise ?? '';
			daysError = fields.working_days ?? '';
			error = message || (amountError || daysError ? '' : problem(res));
		}
	}
</script>

<Sheet bind:open title={person ? t('att.pay.form.title', { name: person.name }) : ''}>
	<form class="flex flex-col gap-4" onsubmit={save} novalidate>
		{#if error}<Notice kind="danger">{error}</Notice>{/if}

		<fieldset class="flex flex-col gap-2">
			<legend class="mb-1.5 text-sm font-semibold text-ink-2">{t('att.pay.form.basis')}</legend>
			{#each BASES as b (b)}
				<label class="flex min-h-12 cursor-pointer items-start gap-3 rounded-xl px-3 py-2.5 ring-1 transition {basis === b ? 'bg-accent-100 ring-accent-400' : 'bg-paper ring-rule hover:ring-rule-2'}">
					<input type="radio" name="pay-basis" class="mt-1 size-4 shrink-0 accent-accent" value={b} bind:group={basis} />
					<span class="min-w-0">
						<span class="block font-bold">{t(`att.pay.basis.${b}`)}</span>
						<span class="block text-sm text-slate">{t(`att.pay.basis_hint.${b}`)}</span>
					</span>
				</label>
			{/each}
		</fieldset>

		<Field id="pay-amount" label={t(`att.pay.form.amount_${basis}`)} hint={example} error={amountError}>
			<div class="relative">
				<span class="pointer-events-none absolute inset-y-0 left-3 flex items-center text-sm text-slate" aria-hidden="true">₹</span>
				<input id="pay-amount" class="input pl-7 tabular" inputmode="decimal" autocomplete="off" bind:value={amount} />
			</div>
		</Field>

		<Field id="pay-commission" label={t('att.pay.form.commission')} hint={t('att.pay.form.commission_hint')} error={pctError}>
			<div class="relative w-28">
				<input id="pay-commission" class="input pr-8 tabular" inputmode="decimal" autocomplete="off" placeholder="0" bind:value={commission} />
				<span class="pointer-events-none absolute inset-y-0 right-3 flex items-center text-sm text-slate" aria-hidden="true">%</span>
			</div>
		</Field>

		{#if basis === 'monthly'}
			<Field id="pay-days" label={t('att.pay.form.working_days')} hint={t('att.pay.form.working_days_hint')} error={daysError}>
				<input id="pay-days" class="input w-24 tabular" type="number" inputmode="numeric" min="1" max="31" bind:value={workingDays} />
			</Field>
		{/if}

		<div class="flex justify-end gap-2">
			<Button variant="ghost" onclick={() => (open = false)}>{t('common.cancel')}</Button>
			<Button type="submit" loading={busy}>{t('common.save')}</Button>
		</div>
	</form>
</Sheet>
