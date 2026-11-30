<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import { formatNumber, rupees } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import LoadError from './LoadError.svelte';
	import { call, points, problem, type Program } from './loyalty.ts';

	// The loyalty rules, explained in plain words as they are typed. The till reads them; the owner sets them.
	let loaded = $state<Program | null>(null);
	let loading = $state(true);
	let loadError = $state('');

	let active = $state(false);
	let per100 = $state('5');
	let pointRupees = $state('0.5');
	let minPoints = $state('100');
	let maxPct = $state('50');
	let welcome = $state('0');
	let birthday = $state('0');

	let busy = $state(false);
	let error = $state('');
	let fields = $state<FieldErrors>({});
	let saved = $state(false);

	function fill(p: Program) {
		loaded = p;
		active = !!p.is_active;
		per100 = String(Number(p.points_per_100 ?? 5));
		pointRupees = String((p.point_value_paise ?? 50) / 100);
		minPoints = String(p.min_redeem_points ?? 100);
		maxPct = String(p.max_redeem_pct ?? 50);
		welcome = String(p.welcome_points ?? 0);
		birthday = String(p.birthday_points ?? 0);
	}

	async function load() {
		loading = true;
		const res = await call(api.GET('/api/loyalty/program/'));
		loading = false;
		if (res.data) {
			fill(res.data);
			loadError = '';
		} else loadError = problem(res);
	}

	onMount(load);

	const num = (value: string) => {
		const n = Number(String(value).replace(/[,\s₹%]/g, ''));
		return Number.isFinite(n) ? n : NaN;
	};

	const p100 = $derived(num(per100));
	const valuePaise = $derived(Math.round(num(pointRupees) * 100));
	const minP = $derived(Math.round(num(minPoints)));
	const maxP = $derived(Math.round(num(maxPct)));
	const welcomeP = $derived(Math.round(num(welcome)));
	const birthdayP = $derived(Math.round(num(birthday)));
	/** Points per ₹100 × paise per point = paise back per ₹100 spent = % back. */
	const backPct = $derived(p100 > 0 && valuePaise > 0 ? (p100 * valuePaise) / 100 : null);

	const explain = $derived.by(() => {
		if (!(p100 > 0) || !(valuePaise > 0)) return [] as string[];
		const out = [t('loy.rules.say_earn', { points: formatNumber(p100, 2) })];
		if (minP > 0) out.push(t('loy.rules.say_value', { points: formatNumber(minP), value: rupees(minP * valuePaise) }));
		if (backPct !== null) out.push(t('loy.rules.say_back', { pct: formatNumber(backPct, 2) }));
		if (maxP > 0 && maxP <= 100) out.push(t('loy.rules.say_cap', { pct: formatNumber(maxP) }));
		if (welcomeP > 0) out.push(t('loy.rules.say_welcome', { points: points(welcomeP) }));
		if (birthdayP > 0) out.push(t('loy.rules.say_birthday', { points: points(birthdayP) }));
		return out;
	});

	async function save(event: SubmitEvent) {
		event.preventDefault();
		error = '';
		saved = false;
		const f: FieldErrors = {};
		if (!(p100 > 0) || p100 > 9999) f.points_per_100 = t('loy.rules.err_earn');
		if (!(valuePaise > 0)) f.point_value_paise = t('loy.rules.err_value');
		if (!(minP >= 0)) f.min_redeem_points = t('loy.rules.err_whole');
		if (!(maxP >= 1 && maxP <= 100)) f.max_redeem_pct = t('loy.rules.err_pct');
		if (!(welcomeP >= 0)) f.welcome_points = t('loy.rules.err_whole');
		if (!(birthdayP >= 0)) f.birthday_points = t('loy.rules.err_whole');
		fields = f;
		if (Object.keys(f).length) return;
		busy = true;
		const body = {
			is_active: active,
			points_per_100: p100.toFixed(2),
			point_value_paise: valuePaise,
			min_redeem_points: minP,
			max_redeem_pct: maxP,
			welcome_points: welcomeP,
			birthday_points: birthdayP
		};
		const res = await call(api.PUT('/api/loyalty/program/', { body }));
		busy = false;
		if (res.data) {
			fill(res.data);
			saved = true;
		} else {
			const read = readError(res.error);
			fields = read.fields;
			error = read.message || (Object.keys(read.fields).length ? '' : problem(res));
		}
	}

	const dirty = $derived(
		!!loaded &&
			(active !== !!loaded.is_active ||
				p100 !== Number(loaded.points_per_100 ?? 5) ||
				valuePaise !== (loaded.point_value_paise ?? 50) ||
				minP !== (loaded.min_redeem_points ?? 100) ||
				maxP !== (loaded.max_redeem_pct ?? 50) ||
				welcomeP !== (loaded.welcome_points ?? 0) ||
				birthdayP !== (loaded.birthday_points ?? 0))
	);
	$effect(() => {
		if (dirty) saved = false;
	});
</script>

{#if loading && !loaded}
	<div class="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]" aria-busy="true" aria-label={t('common.loading')}>
		<div class="h-96 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
		<div class="h-40 animate-pulse rounded-2xl bg-paper ring-1 ring-rule"></div>
	</div>
{:else if loadError && !loaded}
	<LoadError message={loadError} onretry={load} />
{:else}
	<form class="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]" onsubmit={save} novalidate>
		<section class="flex flex-col gap-5 rounded-2xl bg-paper p-5 ring-1 ring-rule" aria-labelledby="loy-rules-title">
			<div class="flex items-center justify-between gap-4">
				<div class="min-w-0">
					<h2 id="loy-rules-title" class="text-lg font-extrabold">{active ? t('loy.rules.on') : t('loy.rules.off')}</h2>
					<p class="text-sm text-slate">{t('loy.rules.switch_hint')}</p>
				</div>
				<button
					type="button"
					role="switch"
					aria-checked={active}
					aria-label={t('loy.rules.switch')}
					class="relative h-8 w-14 shrink-0 rounded-full transition {active ? 'bg-accent' : 'bg-rule-2'}"
					onclick={() => (active = !active)}
				>
					<span class="absolute top-1 left-1 size-6 rounded-full bg-paper shadow transition {active ? 'translate-x-6' : ''}"></span>
				</button>
			</div>

			<div class="grid gap-4 sm:grid-cols-2">
				<Field id="loy-per100" label={t('loy.rules.earn')} hint={t('loy.rules.earn_hint')} error={fields.points_per_100}>
					<input id="loy-per100" class="input tabular" type="number" inputmode="decimal" min="0" step="0.5" bind:value={per100} />
				</Field>
				<Field id="loy-value" label={t('loy.rules.value')} hint={t('loy.rules.value_hint')} error={fields.point_value_paise}>
					<div class="relative">
						<span class="pointer-events-none absolute inset-y-0 left-3 flex items-center text-sm text-slate" aria-hidden="true">₹</span>
						<input id="loy-value" class="input pl-7 tabular" type="number" inputmode="decimal" min="0" step="0.05" bind:value={pointRupees} />
					</div>
				</Field>
				<Field id="loy-min" label={t('loy.rules.min')} hint={t('loy.rules.min_hint')} error={fields.min_redeem_points}>
					<input id="loy-min" class="input tabular" type="number" inputmode="numeric" min="0" step="10" bind:value={minPoints} />
				</Field>
				<Field id="loy-max" label={t('loy.rules.max')} hint={t('loy.rules.max_hint')} error={fields.max_redeem_pct}>
					<div class="relative">
						<input id="loy-max" class="input pr-8 tabular" type="number" inputmode="numeric" min="1" max="100" bind:value={maxPct} />
						<span class="pointer-events-none absolute inset-y-0 right-3 flex items-center text-sm text-slate" aria-hidden="true">%</span>
					</div>
				</Field>
				<Field id="loy-welcome" label={t('loy.rules.welcome')} hint={t('loy.rules.welcome_hint')} error={fields.welcome_points}>
					<input id="loy-welcome" class="input tabular" type="number" inputmode="numeric" min="0" bind:value={welcome} />
				</Field>
				<Field id="loy-birthday" label={t('loy.rules.birthday')} hint={t('loy.rules.birthday_hint')} error={fields.birthday_points}>
					<input id="loy-birthday" class="input tabular" type="number" inputmode="numeric" min="0" bind:value={birthday} />
				</Field>
			</div>

			{#if error}<Notice kind="danger">{error}</Notice>{/if}
			{#if saved && !dirty}<Notice kind="success">{active ? t('loy.rules.saved_on') : t('loy.rules.saved_off')}</Notice>{/if}
			<div class="flex justify-end">
				<Button type="submit" loading={busy} disabled={!dirty}>{t('loy.rules.save')}</Button>
			</div>
		</section>

		<section class="h-fit rounded-2xl bg-band p-5 text-on-dark" aria-labelledby="loy-rules-say" aria-live="polite">
			<h2 id="loy-rules-say" class="eyebrow mb-3 !text-on-dark-2">{t('loy.rules.in_words')}</h2>
			{#if explain.length}
				<p class="text-lg leading-snug font-extrabold">
					{#each explain as sentence, i (i)}<span class={i < 3 ? '' : 'font-bold text-on-dark-2'}>{sentence}</span>{' '}{/each}
				</p>
				{#if backPct !== null && (backPct > 10 || backPct < 1)}
					<p class="mt-3 rounded-lg bg-on-dark/10 px-3 py-2 text-sm text-on-dark">{backPct > 10 ? t('loy.rules.too_generous') : t('loy.rules.too_small')}</p>
				{/if}
				{#if !active}<p class="mt-3 text-sm text-on-dark-mute">{t('loy.rules.off_note')}</p>{/if}
			{:else}
				<p class="text-sm text-on-dark-2">{t('loy.rules.fill_in')}</p>
			{/if}
		</section>
	</form>
{/if}
