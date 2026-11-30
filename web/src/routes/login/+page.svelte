<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onMount, tick } from 'svelte';
	import { cubicOut } from 'svelte/easing';
	import { fly } from 'svelte/transition';
	import { api } from '#lib/api/client.ts';
	import { readError } from '#lib/api/errors.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import LanguageSwitcher from '#lib/ui/LanguageSwitcher.svelte';
	import Mark from '#lib/ui/Mark.svelte';

	// Sign in: a mobile number, then the 6-digit code sent to it. In development the code is shown on screen.
	const RESEND_AFTER = 30;

	let step = $state<'phone' | 'code'>('phone');
	let phone = $state('');
	let code = $state('');
	let devCode = $state('');
	let via = $state('');
	let busy = $state(false);
	let error = $state('');
	let note = $state('');
	// Who may sign in, as the server enforces it: how many numbers, never which ones.
	let access = $state<{ restricted: boolean; numbers: number; masked?: string[] } | null>(null);
	onMount(async () => {
		try {
			const { data } = await api.GET('/api/auth/access/');
			if (data) access = data;
		} catch {
			/* the notice is extra: sign-in works without it */
		}
	});
	let codeFocused = $state(false);
	let resendIn = $state(0);

	/** The 10 digits of an Indian mobile number, from whatever was typed (+91, 0, spaces, dashes). */
	const digits = $derived.by(() => {
		let d = phone.replace(/\D/g, '');
		if (d.length === 12 && d.startsWith('91')) d = d.slice(2);
		else if (d.length === 11 && d.startsWith('0')) d = d.slice(1);
		return d;
	});
	const shownPhone = $derived(`+91 ${digits.slice(0, 5)} ${digits.slice(5)}`);

	/** The field holds only the 10 digits of the number. A pasted or autofilled "+91 98450 12345" or "098450 12345"
	 * becomes 9845012345; letters, spaces and dashes are dropped; an 11th digit isn't taken. */
	function onPhoneInput(event: Event) {
		const el = event.currentTarget as HTMLInputElement;
		let d = el.value.replace(/\D/g, '');
		if (d.length === 12 && d.startsWith('91')) d = d.slice(2);
		else if (d.length === 11 && d.startsWith('0')) d = d.slice(1);
		d = d.slice(0, 10);
		if (el.value !== d) el.value = d;
		phone = d;
		if (error) error = '';
	}
	const still = () => typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

	// The "new code" countdown.
	$effect(() => {
		if (resendIn <= 0) return;
		const timer = setTimeout(() => (resendIn -= 1), 1000);
		return () => clearTimeout(timer);
	});
	const countdown = $derived(`0:${String(Math.max(0, resendIn)).padStart(2, '0')}`);

	async function requestCode(): Promise<boolean> {
		const { data, error: err } = await api.POST('/api/auth/otp/request/', { body: { phone: digits } });
		if (err || !data) {
			const { message, fields } = readError(err);
			error = fields.phone || message || t('common.error');
			return false;
		}
		devCode = data.dev_code ?? '';
		via = data.via ?? '';
		// Development: the code is filled in for everyone except the numbers that get it on WhatsApp.
		if (devCode) code = devCode;
		resendIn = RESEND_AFTER;
		return true;
	}

	async function sendCode(event: SubmitEvent) {
		event.preventDefault();
		if (busy) return;
		error = '';
		if (!/^[6-9]\d{9}$/.test(digits)) {
			error = t('login.phone_bad');
			document.getElementById('phone')?.focus();
			return;
		}
		busy = true;
		const ok = await requestCode();
		busy = false;
		if (!ok) return;
		code = devCode; // filled in for everyone but the numbers that get it on WhatsApp
		note = '';
		step = 'code';
		await tick();
		document.getElementById('code')?.focus();
	}

	async function resend() {
		if (busy || resendIn > 0) return;
		busy = true;
		error = '';
		note = '';
		code = '';
		if (await requestCode()) note = t('login.resent');
		busy = false;
		await tick();
		document.getElementById('code')?.focus();
	}

	async function verify() {
		if (busy) return;
		error = '';
		if (code.length !== 6) {
			error = t('login.code_short');
			document.getElementById('code')?.focus();
			return;
		}
		busy = true;
		const { error: err } = await api.POST('/api/auth/otp/verify/', { body: { phone: digits, code } });
		if (err) {
			busy = false;
			error = readError(err).message || t('common.error');
			code = '';
			await tick();
			document.getElementById('code')?.focus();
			return;
		}
		const me = await app.loadMe();
		// Back to where they were headed (Focus, a deep link) — only paths on this site, never another one.
		const next = page.url.searchParams.get('next') ?? '';
		const safe = /^\/(?!\/)[\w\-/?=&%.#]*$/.test(next) && !next.startsWith('/login') ? next : '';
		await goto(me && me.businesses.length ? safe || '/app' : '/onboarding', { replace: true });
		busy = false;
	}

	/** Digits only; the sixth digit sends it (typed, pasted or filled in from the SMS). */
	function onCodeInput(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		code = input.value.replace(/\D/g, '').slice(0, 6);
		input.value = code;
		if (error) error = '';
		if (code.length === 6) verify();
	}

	function changeNumber() {
		step = 'phone';
		code = '';
		error = '';
		note = '';
		tick().then(() => document.getElementById('phone')?.focus());
	}

	const enter = () => ({ y: 8, opacity: 0, duration: still() ? 0 : 240, easing: cubicOut });
</script>

<svelte:head><title>{t('login.title')} · {t('app.name')}</title></svelte:head>

<div class="min-h-dvh bg-wash lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1.08fr)]">
	<section class="flex min-h-dvh flex-col px-4 pt-[calc(1rem+env(safe-area-inset-top))] pb-[calc(1.25rem+env(safe-area-inset-bottom))] sm:px-10 sm:pt-6">
		<div class="flex items-center justify-between gap-3">
			<div class="flex min-w-0 items-center gap-2.5">
				<Mark size={34} />
				<p class="min-w-0 leading-tight">
					<span class="block font-bold tracking-[-0.01em]">{t('app.name')}</span>
					<span class="block truncate text-xs text-slate">{t('login.promise')}</span>
				</p>
			</div>
			<LanguageSwitcher />
		</div>

		<div class="mx-auto flex w-full max-w-[26rem] flex-1 flex-col pt-10 pb-6 sm:justify-center sm:pt-6 lg:max-w-[27rem]">
			<!-- Wide screens: the promise above the form; phones keep just the form under the brand. -->
			<div class="mb-9 hidden sm:block">
				<h1 class="text-5xl leading-[1.04] xl:text-[3.5rem]">{t('login.promise')}</h1>
				<p class="mt-4 max-w-md text-[1.0625rem] leading-relaxed text-slate">{t('login.promise_sub')}</p>
			</div>

			<!-- No box: on wide screens the form reads as part of the page, under the promise. -->
			<div class="rounded-3xl bg-paper p-5 ring-1 ring-rule sm:bg-transparent sm:p-0 sm:ring-0">
				{#if step === 'phone'}
					<form class="flex flex-col gap-5" onsubmit={sendCode} novalidate in:fly={enter()}>
						<div>
							<p class="eyebrow mb-2 sm:hidden">{t('login.eyebrow')}</p>
							<h2 class="text-[1.375rem] font-semibold sm:text-lg sm:text-ink-2">{t('login.title')}</h2>
						</div>
						{#if access?.restricted}
							<div class="flex items-center gap-3.5 rounded-2xl bg-accent-100 px-4 py-3.5 ring-1 ring-accent/20" role="note">
								<span class="grid size-10 shrink-0 place-items-center rounded-full bg-accent text-paper" aria-hidden="true">
									<svg viewBox="0 0 24 24" class="size-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"
										><rect x="5" y="10.5" width="14" height="9.5" rx="2" /><path d="M8.25 10.5V8a3.75 3.75 0 0 1 7.5 0v2.5" /></svg
									>
								</span>
								<div class="min-w-0">
									<p class="font-bold text-ink">{t('login.restricted_title')}</p>
									<p class="text-sm text-ink-2">{t('login.restricted_body', { n: access.numbers })}</p>
									{#if access.masked?.length}
										<ul class="mt-2 flex flex-wrap gap-1.5" aria-label={t('login.restricted_title')}>
											{#each access.masked as number (number)}
												<li class="rounded-full bg-paper px-2.5 py-1 text-xs font-semibold tracking-wide text-ink tabular ring-1 ring-accent/20">{number}</li>
											{/each}
										</ul>
									{/if}
								</div>
							</div>
						{/if}
						<div class="flex flex-col gap-1.5">
							<label for="phone" class="text-sm font-semibold text-ink-2">{t('login.phone')}</label>
							<div
								class="flex h-14 items-center overflow-hidden rounded-xl bg-white transition-shadow {error
									? 'shadow-[inset_0_0_0_1.5px_var(--color-danger),0_0_0_4px_rgb(155_28_58/0.08)]'
									: 'shadow-[inset_0_0_0_1px_var(--color-rule-2)] focus-within:shadow-[inset_0_0_0_1.5px_var(--color-ink-2),0_0_0_4px_rgb(28_25_23/0.07)]'}"
							>
								<span class="flex h-full items-center border-r border-rule px-4 text-base font-semibold text-ink-2" aria-hidden="true">+91</span>
								<input
									id="phone"
									class="h-full min-w-0 flex-1 bg-transparent px-3.5 text-lg font-medium tracking-[0.02em] text-ink outline-none placeholder:text-slate/80"
									type="tel"
									inputmode="numeric"
									autocomplete="tel-national"
									placeholder="9876543210"
									maxlength="16"
									pattern="[6-9][0-9]{'{'}9{'}'}"
									value={phone}
									oninput={onPhoneInput}
									aria-invalid={!!error}
									aria-describedby={error ? 'phone-error' : 'phone-note'}
								/>
							</div>
							{#if error}
								<p id="phone-error" class="flex items-start gap-1.5 text-sm text-danger" role="alert">
									<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"
										><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm-.75 4.5a.75.75 0 0 1 1.5 0v4a.75.75 0 0 1-1.5 0v-4ZM10 14.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" /></svg
									>
									{error}
								</p>
							{/if}
						</div>
						<Button type="submit" loading={busy} class="min-h-12 w-full rounded-xl text-base">
							{t('login.continue')}
							{#if !busy}<svg viewBox="0 0 20 20" class="size-4" fill="currentColor" aria-hidden="true"
									><path d="M3.75 10a.75.75 0 0 1 .75-.75h9.19l-3.22-3.22a.75.75 0 1 1 1.06-1.06l4.5 4.5a.75.75 0 0 1 0 1.06l-4.5 4.5a.75.75 0 1 1-1.06-1.06l3.22-3.22H4.5a.75.75 0 0 1-.75-.75Z" /></svg
								>{/if}
						</Button>
						<p id="phone-note" class="flex items-start gap-2 text-sm text-slate">
							<svg
								viewBox="0 0 24 24"
								class="mt-px size-4 shrink-0"
								fill="none"
								stroke="currentColor"
								stroke-width="1.5"
								stroke-linecap="round"
								stroke-linejoin="round"
								aria-hidden="true"><rect x="5" y="10.5" width="14" height="9.5" rx="2" /><path d="M8.25 10.5V8a3.75 3.75 0 0 1 7.5 0v2.5" /></svg
							>
							{t('login.privacy')}
						</p>
					</form>
				{:else}
					<form
						class="flex flex-col gap-5"
						onsubmit={(e) => {
							e.preventDefault();
							verify();
						}}
						novalidate
						in:fly={enter()}
					>
						<div>
							<h2 class="text-[1.375rem] font-semibold sm:text-2xl">{t('login.code_title')}</h2>
							<p class="mt-1.5 text-ink-2">
								{via === 'whatsapp'
									? t('login.sent_wa', { phone: shownPhone })
									: devCode
										? t('login.filled', { phone: shownPhone })
										: t('login.sent_to', { phone: shownPhone })}
								<button type="button" class="inline-flex min-h-11 items-center font-semibold whitespace-nowrap text-ink underline underline-offset-4 sm:min-h-0" onclick={changeNumber}
									>{t('login.change')}</button
								>
							</p>
						</div>


						<!-- One real input (paste and SMS autofill work) drawn as six boxes. -->
						<div class="flex flex-col gap-2">
							<label for="code" class="sr-only">{t('login.code')}</label>
							<div class="relative">
								<div class="grid grid-cols-6 gap-2 sm:gap-2.5" aria-hidden="true">
									{#each [0, 1, 2, 3, 4, 5] as i (i)}
										{@const filled = i < code.length}
										{@const at = codeFocused && (i === code.length || (code.length === 6 && i === 5))}
										<span
											class="grid h-14 place-items-center rounded-xl bg-paper text-2xl font-semibold text-ink tabular transition-shadow sm:h-16
												{error
												? 'shadow-[inset_0_0_0_1.5px_var(--color-danger)]'
												: at
													? 'shadow-[inset_0_0_0_2px_var(--color-ink),0_0_0_4px_rgb(28_25_23/0.07)]'
													: filled
														? 'shadow-[inset_0_0_0_1.5px_var(--color-ink-2)]'
														: 'shadow-[inset_0_0_0_1px_var(--color-rule-2)]'}"
										>
											{#if filled}{code[i]}{:else if at}<span class="h-6 w-px animate-pulse bg-ink"></span>{/if}
										</span>
									{/each}
								</div>
								<input
									id="code"
									class="absolute inset-0 size-full cursor-text bg-transparent text-base text-transparent caret-transparent outline-none selection:bg-transparent"
									inputmode="numeric"
									autocomplete="one-time-code"
									pattern="[0-9]*"
									maxlength="6"
									value={code}
									oninput={onCodeInput}
									onfocus={() => (codeFocused = true)}
									onblur={() => (codeFocused = false)}
									aria-invalid={!!error}
									aria-describedby={error ? 'code-error' : undefined}
									disabled={busy}
								/>
							</div>
							{#if error}
								<p id="code-error" class="flex items-start gap-1.5 text-sm text-danger" role="alert">
									<svg viewBox="0 0 20 20" class="mt-0.5 size-4 shrink-0" fill="currentColor" aria-hidden="true"
										><path d="M10 2a8 8 0 1 0 0 16 8 8 0 0 0 0-16Zm-.75 4.5a.75.75 0 0 1 1.5 0v4a.75.75 0 0 1-1.5 0v-4ZM10 14.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" /></svg
									>
									{error}
								</p>
							{:else if note}
								<p class="text-sm text-success" role="status">{note}</p>
							{/if}
						</div>

						<Button type="submit" loading={busy} class="min-h-12 w-full rounded-xl text-base">{busy ? t('login.checking') : t('login.verify')}</Button>

						<p class="flex min-h-11 items-center justify-center text-sm">
							{#if resendIn > 0}
								<span class="text-slate tabular" aria-live="off">{t('login.resend_in', { time: countdown })}</span>
							{:else}
								<button type="button" class="min-h-11 px-2 font-semibold text-ink underline-offset-4 hover:underline disabled:opacity-50" disabled={busy} onclick={resend}
									>{t('login.resend')}</button
								>
							{/if}
						</p>
					</form>
				{/if}
			</div>

			<p class="mt-6 text-center text-xs tracking-wide text-slate lg:hidden">{t('login.for')}</p>
		</div>
	</section>

	<!-- Brand panel (desktop): a warm backdrop and a look at Vidhura at work, drawn in HTML. -->
	<aside
		class="relative isolate m-3 hidden flex-col overflow-hidden rounded-[1.75rem] p-10 ring-1 ring-rule/70 lg:flex xl:p-12"
		aria-label={t('login.preview.label')}
	>
		<div class="pointer-events-none absolute inset-0 -z-10 bg-linear-to-b from-paper to-wash" aria-hidden="true">
			<div class="absolute -top-40 -right-32 size-[34rem] rounded-full bg-[color-mix(in_oklab,var(--color-nav-heading)_30%,transparent)] blur-[110px]"></div>
			<div class="absolute -bottom-48 -left-24 size-[34rem] rounded-full bg-[color-mix(in_oklab,var(--color-accent-200)_85%,transparent)] blur-[110px]"></div>
			<div class="absolute top-1/3 left-1/3 size-[22rem] rounded-full bg-warning-100 blur-[90px]"></div>
		</div>

		<div class="relative mx-auto my-auto h-[min(34rem,calc(100dvh-15rem))] min-h-[29rem] w-full max-w-[32rem]" aria-hidden="true">
			<!-- Home's morning brief. -->
			<div class="absolute top-2 left-0 w-[21.5rem] -rotate-[3deg] rounded-3xl bg-paper p-5 shadow-[0_30px_60px_-24px_rgb(28_25_23/0.4)] ring-1 ring-rule">
				<div class="flex items-center justify-between">
					<span class="flex items-center gap-2 text-xs font-semibold text-slate"><Mark size={20} />{t('nav.home')}</span>
					<span class="rounded-full bg-wash px-2 py-0.5 text-[0.6875rem] font-semibold text-slate ring-1 ring-rule">Morning Mist Café</span>
				</div>
				<p class="mt-4 text-sm font-semibold text-ink-2">{t('login.preview.greeting')}</p>
				<p class="mt-1 flex items-baseline gap-2">
					<span class="font-display text-[2.75rem] leading-none [font-size-adjust:0.57]">₹18,420</span>
					<span class="text-sm text-slate">{t('login.preview.today')}</span>
				</p>
				<span class="mt-2 inline-flex items-center gap-1 rounded-full bg-success-100 px-2 py-0.5 text-xs font-semibold text-success">
					<svg viewBox="0 0 20 20" class="size-3" fill="currentColor"><path d="M10 4 16 12H4l6-8Z" /></svg>
					{t('login.preview.up')}
				</span>
				<div class="mt-4 flex h-16 items-end gap-1.5">
					{#each [22, 30, 46, 64, 52, 38, 34, 48, 70, 88, 62, 26] as h, i (i)}
						<span class="flex-1 rounded-t-[3px] {i === 9 ? 'bg-accent' : i < 9 ? 'bg-ink/15' : 'bg-ink/[0.06]'}" style="height: {h}%"></span>
					{/each}
				</div>
				<div class="mt-4 rounded-2xl bg-wash p-3 ring-1 ring-rule">
					<p class="eyebrow !text-nav-heading">{t('login.preview.needs')}</p>
					<p class="mt-1.5 text-[0.8125rem] leading-snug text-ink-2">{t('login.preview.alert')}</p>
					<div class="mt-2.5 flex gap-1.5">
						<span class="rounded-full bg-ink px-3 py-1 text-xs font-semibold text-paper">{t('login.preview.order')}</span>
						<span class="rounded-full bg-paper px-3 py-1 text-xs font-semibold text-ink-2 ring-1 ring-rule-2">{t('login.preview.later')}</span>
					</div>
				</div>
			</div>

			<!-- A question to Ask Vidhura. -->
			<div class="absolute -top-6 right-2 flex rotate-[3deg] items-center gap-2 rounded-full bg-ink py-2 pr-4 pl-2 text-xs font-medium text-paper shadow-lg">
				<span class="grid size-6 place-items-center rounded-full bg-accent">
					<svg viewBox="0 0 24 24" class="size-3.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"
						><rect x="8.5" y="3.5" width="7" height="11" rx="3.5" /><path d="M5.75 11.5a6.25 6.25 0 0 0 12.5 0M12 18v3" /></svg
					>
				</span>
				{t('login.preview.ask')}
			</div>

			<!-- The WhatsApp daily report. -->
			<div class="absolute right-0 bottom-0 w-[18.5rem] rotate-[4deg] overflow-hidden rounded-2xl bg-paper shadow-[0_30px_60px_-24px_rgb(28_25_23/0.45)] ring-1 ring-rule">
				<div class="flex items-center gap-2.5 bg-nav-heading px-3.5 py-2.5 text-paper">
					<span class="grid size-7 place-items-center rounded-full bg-paper"><Mark size={18} /></span>
					<span class="text-[0.8125rem] leading-tight font-semibold">{t('login.preview.wa_from')}</span>
				</div>
				<div class="bg-[color-mix(in_oklab,var(--color-nav-heading)_8%,white)] p-3">
					<div class="rounded-xl rounded-tl-sm bg-paper px-3 py-2.5 text-[0.8125rem] leading-snug text-ink shadow-xs ring-1 ring-[color-mix(in_oklab,var(--color-nav-heading)_16%,white)]">
						{t('login.preview.wa_text')}
						<span class="mt-1 block text-right text-[0.6875rem] text-nav-heading">9:02 pm ✓✓</span>
					</div>
				</div>
			</div>
		</div>

		<!-- The first three steps. -->
		<ol class="mx-auto hidden w-full max-w-[32rem] items-center justify-center gap-2 text-sm text-ink-2 xl:flex">
			{#each ['login.flow.1', 'login.flow.2', 'login.flow.3'] as key, i (key)}
				{#if i}<li class="h-px min-w-4 flex-1 bg-rule-2" aria-hidden="true"></li>{/if}
				<li class="flex items-center gap-2">
					<span class="grid size-6 shrink-0 place-items-center rounded-full text-xs font-semibold tabular {i === 0 ? 'bg-ink text-paper' : 'bg-paper text-ink-2 ring-1 ring-rule-2'}">{i + 1}</span>
					<span class="font-medium whitespace-nowrap">{t(key)}</span>
				</li>
			{/each}
		</ol>
		<p class="mt-6 text-center text-sm tracking-wide text-slate">{t('login.for')}</p>
	</aside>
</div>
