// Helpers shared by the AI Manager screen, the Home card and the Ask Vidhura command bar.
import type { components } from '#lib/api/schema.ts';
import { formatNumber, rupees } from '#lib/format.ts';
import { t } from '#lib/i18n/index.svelte.ts';

export type Proposal = components['schemas']['Proposal'];

/** Why an AI call failed: 503 ai_unavailable, 402 no_credits, no connection, or anything else. */
export type AiProblem = 'unavailable' | 'no_credits' | 'network' | 'other';

export function aiProblem(response: Response | undefined, error: unknown): AiProblem {
	const code = error && typeof error === 'object' ? (error as { code?: unknown }).code : undefined;
	if (response?.status === 402 || code === 'no_credits') return 'no_credits';
	if (response?.status === 503 || code === 'ai_unavailable') return 'unavailable';
	return response ? 'other' : 'network';
}

/** The model's reply as plain text: drop the markdown emphasis and headings it sometimes adds. */
export function plain(text: string): string {
	return text
		.replace(/\*\*(.+?)\*\*/g, '$1')
		.replace(/__(.+?)__/g, '$1')
		.replace(/^#{1,6}\s*/gm, '')
		.replace(/^\s*[-•]\s+/gm, '')
		.trim();
}

/** The first few sentences (Hindi ends sentences with "।"). */
export function firstSentences(text: string, count = 2): string {
	const parts = text.replace(/\s+/g, ' ').trim().split(/(?<=[.!?।])\s+/);
	return parts.slice(0, count).join(' ');
}

/** What one reply used: credits, and what they are worth in paise at the pack price. */
export type Cost = { credits: number; paise: number };

/** The cost an API reply carries (an answer, a voice reply), or null when it used nothing. */
export function costOf(
	data: { credits_used?: string | number | null; credits_value_paise?: number | string | null } | null | undefined
): Cost | null {
	const credits = Number(data?.credits_used ?? 0);
	return credits > 0 ? { credits, paise: Number(data?.credits_value_paise ?? 0) || 0 } : null;
}

/** An answer's cost plus reading it aloud. */
export function addCost(a: Cost | null | undefined, b: Cost | null | undefined): Cost | null {
	if (!a) return b ?? null;
	if (!b) return a;
	return { credits: a.credits + b.credits, paise: a.paise + b.paise };
}

/** "2.4 credits · ≈ ₹2.40" (under one credit keeps two decimals: "0.13 credits · ≈ ₹0.13"). */
export function costText(cost: Cost): string {
	const n = formatNumber(cost.credits, cost.credits < 1 ? 2 : 1);
	return t(n === '1' ? 'ai.cost_one' : 'ai.cost', { n, amount: rupees(cost.paise, { decimals: true }) });
}
