<script lang="ts">
	import { goto, replaceState } from '$app/navigation';
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import type { components } from '#lib/api/schema.ts';
	import { deviceToken, setCounter, setDeviceToken } from '#lib/counter.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import LanguageSwitcher from '#lib/ui/LanguageSwitcher.svelte';
	import Mark from '#lib/ui/Mark.svelte';
	import Notice from '#lib/ui/Notice.svelte';

	type Roster = components['schemas']['PinRoster'];

	let token = $state<string | null>(null);
	let code = $state('');
	let roster = $state<Roster | null>(null);
	let chosen = $state<Roster['members'][number] | null>(null);
	let pin = $state('');
	let error = $state('');
	let busy = $state(false);

	async function loadRoster(candidate: string): Promise<boolean> {
		const { data } = await api.POST('/api/auth/pin/roster/', { body: { device_token: candidate } });
		if (!data) return false;
		roster = data;
		return true;
	}

	onMount(async () => {
		// A QR code from Settings → Devices opens /counter#link=<token>: link straight away.
		const fromQr = new URLSearchParams(location.hash.slice(1)).get('link');
		if (fromQr) {
			await replaceState('/counter', {}); // drop the token from the address bar
			setDeviceToken(fromQr);
		}
		token = deviceToken();
		if (token && !(await loadRoster(token))) {
			setDeviceToken(null);
			token = null;
			error = t('counter.bad_code');
		}
	});

	async function link(event: SubmitEvent) {
		event.preventDefault();
		busy = true;
		error = '';
		const candidate = code.trim();
		if (await loadRoster(candidate)) {
			setDeviceToken(candidate);
			token = candidate;
		} else {
			error = t('counter.bad_code');
		}
		busy = false;
	}

	function press(digit: string) {
		error = '';
		if (pin.length < 6) pin += digit;
	}

	async function signIn() {
		if (!token || !chosen || pin.length < 4) return;
		busy = true;
		const { data, response } = await api.POST('/api/auth/pin/login/', {
			body: { device_token: token, member_id: chosen.id, pin }
		});
		busy = false;
		if (!data) {
			pin = '';
			error = response.status === 429 ? t('counter.locked_out') : t('counter.wrong_pin');
			return;
		}
		setCounter(true);
		await app.loadMe();
		await app.selectTenant(data.tenant_id);
		await goto('/app/todo', { replace: true });
	}

	function unlink() {
		setDeviceToken(null);
		setCounter(false);
		token = null;
		roster = null;
		chosen = null;
	}
</script>

<div class="flex min-h-dvh flex-col bg-band text-on-dark">
	<header class="flex items-center justify-between px-5 py-4">
		<div class="flex items-center gap-2.5">
			<Mark size={32} />
			<div>
				<p class="leading-tight font-extrabold">{roster?.device.location ?? t('counter.title')}</p>
				<p class="text-xs text-on-dark-mute">{roster?.device.name ?? t('app.name')}</p>
			</div>
		</div>
		<LanguageSwitcher dark />
	</header>

	<main class="mx-auto flex w-full max-w-3xl flex-1 flex-col justify-center px-5 pb-10">
		{#if !token}
			<form class="mx-auto w-full max-w-md rounded-2xl bg-paper p-6 text-ink" onsubmit={link}>
				<h1 class="mb-2 text-2xl font-extrabold">{t('counter.link_title')}</h1>
				<p class="mb-5 text-slate">{t('counter.link_intro')}</p>
				{#if error}<div class="mb-4"><Notice kind="danger">{error}</Notice></div>{/if}
				<label for="code" class="mb-1.5 block text-sm font-semibold text-ink-2">{t('counter.code')}</label>
				<textarea id="code" class="input mb-4 font-mono text-sm" rows="3" bind:value={code} required></textarea>
				<Button type="submit" loading={busy} class="w-full">{t('counter.link')}</Button>
			</form>
		{:else if roster && !chosen}
			<h1 class="mb-6 text-center text-3xl font-extrabold">{t('counter.who')}</h1>
			{#if !roster.members.length}
				<p class="text-center text-on-dark-2">{t('counter.no_staff')}</p>
			{:else}
				<ul class="grid grid-cols-2 gap-3 sm:grid-cols-3">
					{#each roster.members as m (m.id)}
						<li>
							<button
								class="flex w-full flex-col items-center gap-2 rounded-2xl bg-white/5 p-5 ring-1 ring-dark-edge transition hover:bg-white/10"
								onclick={() => ((chosen = m), (pin = ''), (error = ''))}
							>
								<span class="grid size-16 place-items-center rounded-full bg-accent text-2xl font-extrabold">{m.name.slice(0, 1)}</span>
								<span class="text-lg font-bold">{m.name}</span>
								<span class="text-sm text-on-dark-mute">{m.title || m.role}</span>
							</button>
						</li>
					{/each}
				</ul>
			{/if}
		{:else if chosen}
			<div class="mx-auto w-full max-w-xs text-center">
				<p class="text-on-dark-2">{chosen.name}</p>
				<h1 class="mb-5 text-2xl font-extrabold">{t('counter.enter_pin')}</h1>
				<div class="mb-4 flex justify-center gap-3" aria-live="polite">
					{#each Array(6) as _, i (i)}
						<span class="size-4 rounded-full {i < pin.length ? 'bg-accent' : 'bg-white/15'}"></span>
					{/each}
				</div>
				{#if error}<p class="mb-3 font-semibold text-accent-400" role="alert">{error}</p>{/if}
				<div class="grid grid-cols-3 gap-3">
					{#each ['1', '2', '3', '4', '5', '6', '7', '8', '9'] as d (d)}
						<button class="h-16 rounded-2xl bg-white/5 text-2xl font-bold ring-1 ring-dark-edge hover:bg-white/10" onclick={() => press(d)}>{d}</button>
					{/each}
					<button class="h-16 rounded-2xl text-sm font-bold text-on-dark-mute hover:bg-white/10" onclick={() => (pin = '')}>{t('counter.clear')}</button>
					<button class="h-16 rounded-2xl bg-white/5 text-2xl font-bold ring-1 ring-dark-edge hover:bg-white/10" onclick={() => press('0')}>0</button>
					<button
						class="h-16 rounded-2xl bg-accent text-lg font-extrabold disabled:opacity-40"
						disabled={pin.length < 4 || busy}
						onclick={signIn}>OK</button
					>
				</div>
				<button class="mt-6 text-sm font-semibold text-on-dark-mute underline" onclick={() => ((chosen = null), (pin = ''))}>{t('common.back')}</button>
			</div>
		{/if}
	</main>

	{#if token}
		<footer class="px-5 py-4 text-center">
			<button class="text-xs text-on-dark-mute underline" onclick={unlink}>{t('counter.unlink')}</button>
		</footer>
	{/if}
</div>
