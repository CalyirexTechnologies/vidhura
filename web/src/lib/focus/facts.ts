// The key figures of the AI tools that don't have a card of their own (spending, customers, GST, loyalty and more):
// a few big numbers and a short list, read from each tool's own output.
import { formatNumber } from '#lib/format.ts';
import { t } from '#lib/i18n/index.svelte.ts';
import { inr, inrPaise, list, num, obj, str, tn, type Data } from './types.ts';

export type Figure = { label: string; value: string; tone?: 'hot' | 'gold' };
export type Row = { label: string; value?: string; note?: string; tone?: 'hot' | 'gold' };
export type Facts = { figures: Figure[]; rowsTitle: string; rows: Row[] };

const n = (v: unknown, digits = 0) => formatNumber(num(v) ?? 0, digits);
const pct = (v: unknown) => `${formatNumber(num(v) ?? 0, 1)}%`;
const money = (v: unknown) => inr(num(v) ?? 0);
const keep = <T>(items: (T | null | false | undefined)[]) => items.filter(Boolean) as T[];

export function factsFor(type: string, d: Data): Facts {
	switch (type) {
		case 'expenses_overview': {
			const waiting = obj(d.waiting_for_approval);
			const due = list(d.regular_bills_due).map(
				(b): Row => ({
					label: str(b.name),
					value: money(b.amount_rupees),
					note: str(b.state) === 'overdue' ? t('focus.f.overdue') : t('focus.f.due_soon'),
					tone: str(b.state) === 'overdue' ? 'hot' : 'gold'
				})
			);
			const over = list(d.over_budget).map(
				(b): Row => ({ label: str(b.label), value: t('focus.f.of_budget', { spent: money(b.spent_rupees), budget: money(b.budget_rupees) }), tone: 'gold' })
			);
			return {
				figures: keep<Figure>([
					{ label: t('focus.f.spent'), value: money(d.total_rupees) },
					{ label: t('focus.f.expenses'), value: n(d.expenses) },
					num(waiting.count) ? { label: t('focus.f.to_approve'), value: `${n(waiting.count)} · ${money(waiting.amount_rupees)}`, tone: 'gold' } : null,
					{ label: t('focus.f.gst_credit'), value: money(d.gst_input_credit_rupees) }
				]),
				rowsTitle: due.length ? t('focus.f.bills_due') : t('focus.f.over_budget'),
				rows: due.length ? [...due, ...over].slice(0, 5) : over
			};
		}
		case 'customers_overview': {
			const seg = obj(d.segments);
			return {
				figures: keep<Figure>([
					{ label: t('focus.f.regulars'), value: n(seg.regular) },
					{ label: t('focus.f.slipping'), value: n(seg.slipping), tone: num(seg.slipping) ? 'gold' : undefined },
					{ label: t('focus.f.new'), value: n(seg.new) },
					{ label: t('focus.f.udhaar'), value: money(d.udhaar_outstanding_rupees) },
					num(d.due_back) ? { label: t('focus.f.due_back'), value: n(d.due_back) } : null
				]),
				rowsTitle: t('focus.f.top_udhaar'),
				rows: list(d.top_udhaar).map((c) => ({ label: str(c.name), value: money(c.owed_rupees) }))
			};
		}
		case 'gst_summary':
			return {
				figures: [
					{ label: t('focus.f.cgst'), value: money(d.cgst_rupees) },
					{ label: t('focus.f.sgst'), value: money(d.sgst_rupees) },
					{ label: t('focus.f.igst'), value: money(d.igst_rupees) },
					{ label: t('focus.f.bills'), value: n(d.bills) }
				],
				rowsTitle: t('focus.f.by_rate'),
				rows: list(d.by_rate).map((r) => ({ label: t('focus.f.rate', { rate: n(r.rate_pct, 1) }), value: money(r.tax_rupees), note: money(r.taxable_rupees) }))
			};
		case 'money_check': {
			const voids = list(d.voids);
			const refunds = list(d.refunds);
			const drawers = list(d.drawers);
			const diff = drawers.reduce((s, x) => s + (num(x.difference_rupees) ?? 0), 0);
			return {
				figures: [
					{ label: t('focus.f.cancelled_bills'), value: n(voids.length), tone: voids.length > 3 ? 'gold' : undefined },
					{ label: t('focus.f.refunds'), value: money(refunds.reduce((s, r) => s + (num(r.amount_rupees) ?? 0), 0)) },
					{ label: t('focus.f.drawer_diff'), value: money(diff), tone: diff < 0 ? 'hot' : undefined }
				],
				rowsTitle: t('focus.f.drawers'),
				rows: drawers.map((x) => ({
					label: str(x.location),
					value: x.counted ? money(x.difference_rupees) : t('focus.f.not_counted'),
					tone: x.counted ? ((num(x.difference_rupees) ?? 0) < 0 ? 'hot' : undefined) : 'gold'
				}))
			};
		}
		case 'loyalty_overview':
			return {
				figures: [
					{ label: t('focus.f.members'), value: n(d.members) },
					{ label: t('focus.f.points'), value: n(d.points_outstanding) },
					{ label: t('focus.f.points_worth'), value: money(d.liability_rupees) },
					{ label: t('focus.f.member_share'), value: pct(d.member_share_of_sales_pct) }
				],
				rowsTitle: t('focus.f.top_members'),
				rows: list(d.top_members).map((m) => ({ label: str(m.name), value: tn('focus.f.points_n', num(m.points) ?? 0) }))
			};
		case 'marketing_overview': {
			const ads = obj(d.ads_this_month);
			return {
				figures: keep<Figure>([
					{ label: t('focus.f.campaigns'), value: n(list(d.campaigns).length) },
					Object.keys(ads).length ? { label: t('focus.f.ads_live'), value: n(ads.live) } : null,
					Object.keys(ads).length ? { label: t('focus.f.ad_views'), value: n(ads.views) } : null,
					Object.keys(ads).length ? { label: t('focus.f.ad_earnings'), value: money(ads.partner_earnings_rupees) } : null
				]),
				rowsTitle: t('focus.f.campaigns'),
				rows: [
					...list(d.campaigns).map((c) => ({ label: str(c.name), value: money(c.revenue_rupees), note: tn('focus.f.visits', num(c.visits) ?? 0) })),
					...list(d.influencers).map((i) => ({ label: str(i.name), value: money(i.revenue_rupees), note: tn('focus.f.visits', num(i.visits) ?? 0) }))
				]
			};
		}
		case 'audit_check':
			return {
				figures: [
					{ label: t('focus.f.risky'), value: n(d.risky), tone: num(d.risky) ? 'gold' : undefined },
					{ label: t('focus.f.days'), value: n(d.days) }
				],
				rowsTitle: list(d.unusual_today).length ? t('focus.f.unusual') : t('focus.f.by_kind'),
				rows: list(d.unusual_today).length
					? list(d.unusual_today).map((u) => ({ label: str(u.text), tone: 'gold' as const }))
					: list(d.by_kind).map((k) => ({ label: str(k.kind), value: n(k.count) }))
			};
		case 'customer_feedback':
			return {
				figures: [
					{ label: t('focus.f.average'), value: `${n(d.average, 1)} ★` },
					{ label: t('focus.f.responses'), value: n(d.responses) },
					{ label: t('focus.f.happy'), value: pct(d.happy_pct) },
					{ label: t('focus.f.to_google'), value: n(d.sent_to_google) }
				],
				rowsTitle: t('focus.f.to_fix'),
				rows: list(d.to_fix).map((f) => ({ label: str(f.comment), note: `${str(f.customer)} · ${n(f.rating)} ★`, tone: 'hot' as const }))
			};
		case 'google_reviews': {
			const place = obj(list(d.places)[0]);
			if (!Object.keys(place).length) return { figures: [], rowsTitle: '', rows: str(d.note) ? [{ label: str(d.note) }] : [] };
			const change = num(place.rating_change);
			return {
				figures: keep<Figure>([
					{ label: t('focus.f.rating'), value: `${n(place.rating, 1)} ★` },
					{ label: t('focus.f.ratings'), value: n(place.rating_count) },
					change ? { label: t('focus.f.change'), value: `${change > 0 ? '+' : ''}${formatNumber(change, 1)}`, tone: change < 0 ? 'hot' : undefined } : null,
					num(place.new_ratings) ? { label: t('focus.f.new_ratings'), value: n(place.new_ratings) } : null
				]),
				rowsTitle: t('focus.f.latest'),
				rows: list(place.reviews).map((r) => ({
					label: str(r.text),
					note: `${str(r.author)} · ${n(r.rating)} ★ · ${str(r.when)}`,
					tone: (num(r.rating) ?? 5) <= 2 ? ('hot' as const) : undefined
				}))
			};
		}
		case 'camera_checks':
			return {
				figures: [
					{ label: t('focus.f.checks'), value: n(d.checks_today) },
					{ label: t('focus.f.issues'), value: n(list(d.open_issues).length), tone: list(d.open_issues).length ? 'hot' : undefined },
					{ label: t('focus.f.tables_updated'), value: n(d.tables_updated_today) }
				],
				rowsTitle: t('focus.f.cameras'),
				rows: list(d.cameras).map((c) => {
					const latest = obj(c.latest);
					return { label: str(latest.summary) || '—', note: str(c.camera), tone: list(latest.issues).length ? ('gold' as const) : undefined };
				})
			};
		case 'eod_report': {
			// Today's report: the headline figures, and what stood out.
			const sales = obj(d.sales);
			const change = num(obj(d.comparison).change_pct);
			const owed = num(obj(d.dues).owed_paise);
			const seen = obj(d.observations).seen;
			return {
				figures: keep<Figure>([
					{ label: t('focus.f.sales'), value: inrPaise(num(sales.sales_paise)) },
					{ label: t('focus.f.bills'), value: n(sales.bills) },
					change !== null ? { label: t('focus.f.vs_yesterday'), value: `${change > 0 ? '+' : ''}${n(change)}%`, tone: change < 0 ? 'hot' : undefined } : null,
					owed ? { label: t('focus.f.udhaar'), value: inrPaise(owed), tone: 'gold' } : null
				]),
				rowsTitle: t('focus.f.seen'),
				rows: (Array.isArray(seen) ? seen : []).map((s) => ({ label: String(s) }))
			};
		}
		case 'campaigns': {
			// "Show my campaigns": each one's channel, status, how many got it, who came back and what they spent.
			const rows = list(d.rows);
			const sent = rows.filter((c) => num(c.sent_count));
			const back = rows.reduce((s, c) => s + (num(obj(c.results).came_back) ?? 0), 0);
			const sales = rows.reduce((s, c) => s + (num(obj(c.results).revenue_paise) ?? 0), 0);
			return {
				figures: [
					{ label: t('focus.f.campaigns'), value: n(d.count) },
					{ label: t('focus.f.sent'), value: n(sent.length) },
					{ label: t('focus.f.came_back'), value: n(back) },
					{ label: t('focus.f.sales'), value: inrPaise(sales) }
				],
				rowsTitle: '',
				rows: rows.slice(0, 6).map((c) => ({
					label: str(c.name),
					value: inrPaise(num(obj(c.results).revenue_paise) ?? 0),
					note: `${str(c.channel) === 'email' ? 'Email' : 'WhatsApp'} · ${str(c.status)} · ${t('focus.f.recipients')} ${n(num(c.sent_count) || num(c.audience_size))}`
				}))
			};
		}
		case 'campaign_draft':
		case 'campaign_preview':
		case 'campaign': {
			if (str(d.channel) === 'whatsapp') {
				// A WhatsApp campaign: drafted (who it can reach, waiting for a yes), saved, sent (what came back).
				const aud = obj(d.audience);
				const res = obj(d.results);
				const draft = type === 'campaign_draft';
				return {
					figures: keep<Figure>([
						draft
							? { label: t('focus.f.eligible'), value: n(aud.eligible) }
							: { label: num(d.sent_count) ? t('focus.f.sent') : t('focus.f.recipients'), value: n(num(d.sent_count) || num(d.audience_size)) },
						draft && num(aud.no_consent) ? { label: t('focus.f.left_out'), value: n(aud.no_consent), tone: 'gold' } : null,
						!draft && num(d.sent_count) ? { label: t('focus.f.came_back'), value: n(res.came_back) } : null,
						!draft && num(d.sent_count) ? { label: t('focus.f.sales'), value: inrPaise(num(res.revenue_paise) ?? 0) } : null
					]),
					rowsTitle: t('focus.f.message'),
					rows: [
						{ label: str(d.message), note: [str(aud.label) || str(d.audience_label), str(d.offer_code), str(d.status)].filter(Boolean).join(' · ') }
					]
				};
			}
			// An email campaign: drafted (who it can reach), previewed (how many, how fast), or sending (what happened).
			const aud = obj(d.audience);
			const stats = obj(d.email_stats);
			const left = (num(aud.no_email) ?? 0) + (num(aud.no_consent) ?? 0) + (num(aud.unsubscribed) ?? 0);
			const figures: Figure[] =
				type === 'campaign_draft'
					? [
							{ label: t('focus.f.eligible'), value: n(aud.eligible) },
							{ label: t('focus.f.left_out'), value: n(left), tone: left ? 'gold' : undefined }
						]
					: type === 'campaign_preview'
						? [
								{ label: t('focus.f.recipients'), value: n(d.to_count) },
								{ label: t('focus.f.left_today'), value: n(d.left_today) },
								{ label: t('focus.f.days_to_send'), value: n(d.days_to_send) }
							]
						: keep<Figure>([
								{ label: t('focus.f.accepted'), value: n(stats.accepted) },
								{ label: t('focus.f.held'), value: n(stats.held), tone: num(stats.held) ? 'gold' : undefined },
								num(stats.failed) ? { label: t('focus.f.failed'), value: n(stats.failed), tone: 'hot' } : null,
								num(stats.queued) ? { label: t('focus.f.queued'), value: n(stats.queued) } : null
							]);
			const warnings = (Array.isArray(d.warnings) ? d.warnings : []).map((w) => ({ label: String(w) }));
			return {
				figures,
				rowsTitle: t('focus.f.subject'),
				rows: [...(str(d.subject) ? [{ label: str(d.subject), note: str(aud.label) }] : []), ...warnings]
			};
		}
		case 'open_proposals':
		case 'find_opportunities':
			return {
				figures: [],
				rowsTitle: '',
				rows: list(d.proposals).map((p) => ({
					label: str(p.title),
					value: num(p.expected_gain_per_month_rupees) ? t('focus.f.gain', { amount: money(p.expected_gain_per_month_rupees) }) : '',
					note: str(p.summary)
				}))
			};
		default: {
			// Anything else: its plain numbers, labelled from their keys.
			const figures: Figure[] = [];
			for (const [key, value] of Object.entries(d)) {
				if (figures.length >= 4) break;
				if (typeof value !== 'number') continue;
				const label = key.replace(/_rupees$|_pct$/, '').replace(/_/g, ' ');
				figures.push({ label: label.charAt(0).toUpperCase() + label.slice(1), value: key.endsWith('_rupees') ? money(value) : key.endsWith('_pct') ? pct(value) : n(value, 1) });
			}
			return { figures, rowsTitle: '', rows: [] };
		}
	}
}
