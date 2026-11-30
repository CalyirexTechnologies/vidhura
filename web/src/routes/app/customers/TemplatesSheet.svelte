<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import { readError, type FieldErrors } from '#lib/api/errors.ts';
	import type { components } from '#lib/api/schema.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Button from '#lib/ui/Button.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Sheet from '#lib/ui/Sheet.svelte';

	// Message templates: the ready-made ones and the business's own, with {placeholders} filled in per customer.
	type Template = components['schemas']['MessageTemplate'];
	type Channel = components['schemas']['MessageTemplateChannelEnum'];
	type Purpose = components['schemas']['MessageTemplatePurposeEnum'];
	type Form = { id: string | null; name: string; channel: Channel; purpose: Purpose; subject: string; body: string; attach_bill: boolean };

	let { open = $bindable(false), onsaved }: { open?: boolean; onsaved?: () => void } = $props();

	let templates = $state<Template[]>([]);
	let placeholders = $state<{ name: string; about: string }[]>([]);
	let loadError = $state('');
	let form = $state<Form | null>(null);
	let fields = $state<FieldErrors>({});
	let error = $state('');
	let notice = $state('');
	let busy = $state(false);
	const canManage = $derived(app.can('customers.records.manage'));
	const CHANNELS: Channel[] = ['both', 'whatsapp', 'email'];
	const PURPOSES: Purpose[] = ['transactional', 'promotional'];

	async function load() {
		loadError = '';
		const [list, ph] = await Promise.all([
			api.GET('/api/message-templates/').catch(() => null),
			api.GET('/api/message-templates/placeholders/').catch(() => null)
		]);
		if (!list || list.error || !list.data) loadError = readError((list as { error?: unknown } | null)?.error).message || t('common.error');
		else templates = list.data;
		if (ph?.data) placeholders = ph.data;
	}

	$effect(() => {
		if (!open) return;
		untrack(() => {
			form = null;
			notice = '';
			load();
		});
	});

	function edit(tpl: Template | null) {
		fields = {};
		error = '';
		notice = '';
		form = tpl
			? { id: tpl.id, name: tpl.name, channel: tpl.channel ?? 'both', purpose: tpl.purpose ?? 'transactional', subject: tpl.subject ?? '', body: tpl.body, attach_bill: !!tpl.attach_bill }
			: { id: null, name: '', channel: 'both', purpose: 'transactional', subject: '', body: '', attach_bill: false };
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (!form) return;
		busy = true;
		const body = { name: form.name.trim(), channel: form.channel, purpose: form.purpose, subject: form.subject, body: form.body, attach_bill: form.attach_bill };
		const res = form.id
			? await api.PATCH('/api/message-templates/{id}/', { params: { path: { id: form.id } }, body }).catch(() => null)
			: await api.POST('/api/message-templates/', { body }).catch(() => null);
		busy = false;
		if (!res || res.error) {
			const parsed = readError((res as { error?: unknown } | null)?.error);
			fields = parsed.fields;
			error = parsed.message || (Object.keys(parsed.fields).length ? '' : t('common.error'));
			return;
		}
		form = null;
		notice = t('msg.template_saved');
		await load();
		onsaved?.();
	}

	async function remove(tpl: Template) {
		if (!confirm(t('msg.template_delete_confirm', { name: tpl.name }))) return;
		const res = await api.DELETE('/api/message-templates/{id}/', { params: { path: { id: tpl.id } } }).catch(() => null);
		if (!res || !res.response.ok) {
			error = readError((res as { error?: unknown } | null)?.error).message || t('common.error');
			return;
		}
		notice = t('msg.template_removed');
		await load();
		onsaved?.();
	}

	function insert(name: string) {
		if (form) form.body = `${form.body}${form.body && !form.body.endsWith(' ') ? ' ' : ''}{${name}}`;
	}
</script>

<Sheet bind:open title={t('msg.templates')}>
	<div class="flex flex-col gap-4">
		<p class="text-sm text-slate">{t('msg.templates_intro')}</p>
		{#if notice}<Notice kind="success">{notice}</Notice>{/if}
		{#if loadError}<Notice kind="danger">{loadError}</Notice>{/if}

		{#if form}
			<form class="flex flex-col gap-4" onsubmit={save}>
				{#if error}<Notice kind="danger">{error}</Notice>{/if}
				<Field id="tpl-name" label={t('msg.template_name')} error={fields.name}>
					<input id="tpl-name" class="input" maxlength="80" bind:value={form.name} required />
				</Field>
				<div class="grid grid-cols-2 gap-3">
					<Field id="tpl-channel" label={t('msg.channel')} error={fields.channel}>
						<select id="tpl-channel" class="input" bind:value={form.channel}>
							{#each CHANNELS as c (c)}<option value={c}>{t(`msg.channel.${c}`)}</option>{/each}
						</select>
					</Field>
					<Field id="tpl-purpose" label={t('msg.purpose')} error={fields.purpose}>
						<select id="tpl-purpose" class="input" bind:value={form.purpose}>
							{#each PURPOSES as p (p)}<option value={p}>{t(`msg.purpose.${p}`)}</option>{/each}
						</select>
					</Field>
				</div>
				{#if form.channel !== 'whatsapp'}
					<Field id="tpl-subject" label={t('msg.subject')} optional={t('common.optional')} error={fields.subject}>
						<input id="tpl-subject" class="input" maxlength="200" bind:value={form.subject} />
					</Field>
				{/if}
				<Field id="tpl-body" label={t('msg.body')} error={fields.body}>
					<textarea id="tpl-body" class="input" rows="5" maxlength="2000" bind:value={form.body} required></textarea>
				</Field>
				{#if placeholders.length}
					<div>
						<p class="mb-1.5 text-sm font-semibold text-ink-2">{t('msg.placeholders')}</p>
						<div class="flex flex-wrap gap-1.5">
							{#each placeholders as p (p.name)}
								<button type="button" class="rounded-full bg-paper px-2.5 py-1 font-mono text-xs font-bold ring-1 ring-rule-2 hover:bg-surface" title={p.about} onclick={() => insert(p.name)}
									>{`{${p.name}}`}</button
								>
							{/each}
						</div>
					</div>
				{/if}
				<label class="flex items-center gap-2 text-sm font-semibold text-ink-2">
					<input type="checkbox" class="size-4 accent-[var(--color-accent)]" bind:checked={form.attach_bill} />
					{t('msg.attach_bill_auto')}
				</label>
				<div class="flex justify-end gap-2">
					<Button variant="ghost" onclick={() => (form = null)}>{t('common.cancel')}</Button>
					<Button type="submit" loading={busy}>{t('common.save')}</Button>
				</div>
			</form>
		{:else}
			{#if canManage}<Button class="self-start" onclick={() => edit(null)}>{t('msg.template_new')}</Button>{/if}
			<ul class="divide-y divide-rule">
				{#each templates as tpl (tpl.id)}
					<li class="py-3">
						<div class="flex items-start justify-between gap-3">
							<div class="min-w-0">
								<p class="font-bold">{tpl.name}</p>
								<p class="text-xs text-slate">{t(`msg.channel.${tpl.channel ?? 'both'}`)} · {t(`msg.purpose.${tpl.purpose ?? 'transactional'}`)}</p>
							</div>
							{#if canManage}
								<div class="flex shrink-0 gap-1">
									<button type="button" class="rounded-lg px-2 py-1 text-sm font-bold text-ink-2 hover:bg-surface" onclick={() => edit(tpl)}>{t('msg.template_edit')}</button>
									<button type="button" class="rounded-lg px-2 py-1 text-sm font-bold text-danger hover:bg-danger-100" onclick={() => remove(tpl)}>{t('msg.template_delete')}</button>
								</div>
							{/if}
						</div>
						<p class="mt-1 text-sm whitespace-pre-line text-ink-2">{tpl.body}</p>
					</li>
				{/each}
			</ul>
		{/if}
	</div>
</Sheet>
