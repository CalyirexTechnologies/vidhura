<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import { formatDateTime, formatNumber } from '#lib/format.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { app } from '#lib/state.svelte.ts';
	import Sheet from '#lib/ui/Sheet.svelte';
	import { actorName, call, diff, fieldName, moduleName, riskLabel, showValue, type Entry } from './audit.ts';

	// One entry: what happened, who and when, the before → after of each field, the reason given, and where it came from.
	// Read only: the log can't be changed.
	let { open = $bindable(false), entry }: { open?: boolean; entry: Entry | null } = $props();

	const changed = $derived(entry ? diff(entry.before, entry.after) : { changes: [], unchanged: 0 });
	const isNew = $derived(entry ? entry.before == null && entry.after != null : false);

	// Role changes save permission codes; show their names when the catalogue can be read (else the codes).
	let names = $state<Map<string, string> | null>(null);
	$effect(() => {
		if (names || !changed.changes.some((c) => c.kind === 'list' && c.key === 'permissions')) return;
		names = new Map();
		call(api.GET('/api/permissions/')).then((res) => {
			if (res.data) names = new Map(res.data.map((p) => [p.code, p.label] as [string, string]));
		});
	});
	const label = (key: string, code: string) => (key === 'permissions' ? (names?.get(code) ?? code) : code);
</script>

<Sheet bind:open title={t('audit.detail.title')}>
	{#if entry}
		<div class="flex flex-col gap-5">
			<div>
				{#if entry.risk}
					<p class="mb-2 inline-flex items-center gap-1.5 rounded-full bg-warning-100 px-2.5 py-1 text-xs font-bold text-warning ring-1 ring-warning/20">
						<svg viewBox="0 0 20 20" class="size-3.5" fill="currentColor" aria-hidden="true"
							><path d="M8.48 3.1a1.75 1.75 0 0 1 3.04 0l6 10.5A1.75 1.75 0 0 1 16 16.25H4a1.75 1.75 0 0 1-1.52-2.65l6-10.5ZM10 7a.75.75 0 0 0-.75.75v3.5a.75.75 0 0 0 1.5 0v-3.5A.75.75 0 0 0 10 7Zm0 7a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" /></svg
						>
						{riskLabel(entry)}
					</p>
				{/if}
				<p class="text-lg leading-snug font-bold [overflow-wrap:anywhere]">{entry.summary}</p>
			</div>

			<dl class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
				<dt class="text-slate">{t('audit.detail.who')}</dt>
				<dd class="font-semibold">{actorName(entry.actor_label)}</dd>
				<dt class="text-slate">{t('audit.detail.when')}</dt>
				<dd class="font-semibold tabular">{formatDateTime(entry.created_at)}</dd>
				<dt class="text-slate">{t('audit.detail.area')}</dt>
				<dd><span class="rounded-full bg-surface px-2 py-0.5 text-xs font-bold text-ink-2">{moduleName(entry.module, app.template)}</span></dd>
				<dt class="text-slate">{t('audit.detail.action')}</dt>
				<dd><code class="text-xs [overflow-wrap:anywhere] text-ink-2">{entry.action}</code></dd>
			</dl>

			<section aria-labelledby="audit-changes">
				<h3 id="audit-changes" class="eyebrow mb-2">{t('audit.detail.changes')}</h3>
				{#if !changed.changes.length}
					<p class="rounded-xl bg-wash p-3 text-sm text-slate">{t('audit.detail.no_changes')}</p>
				{:else}
					<ul class="divide-y divide-rule rounded-xl bg-paper text-sm ring-1 ring-rule">
						{#each changed.changes as c (c.key)}
							<li class="px-3.5 py-3">
								<p class="mb-1 font-semibold text-ink-2">{fieldName(c.key)}</p>
								{#if c.kind === 'list'}
									{#if c.added.length}
										<p class="text-success"><span class="font-bold">{t('audit.detail.added')}:</span> <span class="[overflow-wrap:anywhere]">{c.added.map((x) => label(c.key, x)).join(', ')}</span></p>
									{/if}
									{#if c.removed.length}
										<p class="text-danger"><span class="font-bold">{t('audit.detail.removed')}:</span> <span class="[overflow-wrap:anywhere]">{c.removed.map((x) => label(c.key, x)).join(', ')}</span></p>
									{/if}
								{:else}
									<p class="flex flex-wrap items-baseline gap-x-2 gap-y-1 [overflow-wrap:anywhere]">
										{#if c.from !== undefined && !isNew}
											<span class="text-slate line-through decoration-rule-2">{showValue(c.key, c.from)}</span>
											<span class="text-slate" aria-hidden="true">→</span>
										{/if}
										{#if c.to === undefined}
											<span class="font-semibold text-danger">{t('audit.detail.gone')}</span>
										{:else}
											<span class="font-bold">{showValue(c.key, c.to)}</span>
										{/if}
									</p>
								{/if}
							</li>
						{/each}
					</ul>
					{#if changed.unchanged}<p class="mt-2 text-xs text-slate">{t('audit.detail.unchanged', { n: formatNumber(changed.unchanged) })}</p>{/if}
				{/if}
			</section>

			{#if entry.reason}
				<section aria-labelledby="audit-reason">
					<h3 id="audit-reason" class="eyebrow mb-2">{t('audit.detail.reason')}</h3>
					<blockquote class="rounded-xl bg-accent-100 px-4 py-3 text-sm font-semibold text-ink [overflow-wrap:anywhere]">{entry.reason}</blockquote>
				</section>
			{/if}

			<section aria-labelledby="audit-where">
				<h3 id="audit-where" class="eyebrow mb-2">{t('audit.detail.where')}</h3>
				<dl class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
					<dt class="text-slate">{t('audit.detail.ip')}</dt>
					<dd class="font-mono text-xs leading-5">{entry.ip || '—'}</dd>
					<dt class="text-slate">{t('audit.detail.device')}</dt>
					<dd class="font-mono text-xs leading-5 [overflow-wrap:anywhere]">{entry.device_id || '—'}</dd>
					{#if entry.entity_type}
						<dt class="text-slate">{t('audit.detail.record')}</dt>
						<dd class="font-mono text-xs leading-5 [overflow-wrap:anywhere]">{entry.entity_type}{entry.entity_id ? ` · ${entry.entity_id}` : ''}</dd>
					{/if}
					{#if entry.request_id}
						<dt class="text-slate">{t('audit.detail.request')}</dt>
						<dd class="font-mono text-xs leading-5 [overflow-wrap:anywhere]">{entry.request_id}</dd>
					{/if}
				</dl>
			</section>

			<p class="flex items-center gap-2 text-xs text-slate">
				<svg viewBox="0 0 20 20" class="size-3.5 shrink-0" fill="currentColor" aria-hidden="true"
					><path fill-rule="evenodd" d="M10 1a4.5 4.5 0 0 0-4.5 4.5V9H5a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6a2 2 0 0 0-2-2h-.5V5.5A4.5 4.5 0 0 0 10 1Zm3 8V5.5a3 3 0 1 0-6 0V9h6Z" clip-rule="evenodd" /></svg
				>
				{t('audit.locked')}
			</p>
		</div>
	{/if}
</Sheet>
