<script lang="ts">
	import ActionCardView from './cards/ActionCard.svelte';
	import AttentionCardView from './cards/AttentionCard.svelte';
	import BillCardView from './cards/BillCard.svelte';
	import CampaignCard from './cards/CampaignCard.svelte';
	import DraftsCardView from './cards/DraftsCard.svelte';
	import FactsCard from './cards/FactsCard.svelte';
	import MenuCard from './cards/MenuCard.svelte';
	import OpenBillsCard from './cards/OpenBillsCard.svelte';
	import OperationCardView from './cards/OperationCard.svelte';
	import OrderCardView from './cards/OrderCard.svelte';
	import ProfitCard from './cards/ProfitCard.svelte';
	import CreditsCard from './cards/CreditsCard.svelte';
	import CustomerCard from './cards/CustomerCard.svelte';
	import MessageCard from './cards/MessageCard.svelte';
	import SalesCard from './cards/SalesCard.svelte';
	import SalesTrendCard from './cards/SalesTrendCard.svelte';
	import StockCard from './cards/StockCard.svelte';
	import TablesCard from './cards/TablesCard.svelte';
	import ChecklistCard from './cards/ChecklistCard.svelte';
	import TeamCard from './cards/TeamCard.svelte';
	import TransactionsCard from './cards/TransactionsCard.svelte';
	import WorkflowCard from './cards/WorkflowCard.svelte';
	import { cardTitle, showsChecklists } from './titles.ts';
	import { list, str, type Attention, type CardState, type FocusCard } from './types.ts';

	// One Focus card, whichever kind it is.
	let {
		card,
		cardState,
		ondecide,
		onopen,
		onsell,
		onupi,
		onclose,
		onsay
	}: {
		card: FocusCard;
		cardState: CardState;
		ondecide: (answer: 'yes' | 'no') => void;
		onopen: (href: string) => void;
		onsell: () => void;
		/** A bill's UPI QR: the test "customer paid" or Cancel. */
		onupi?: (what: 'test_paid' | 'cancel') => void;
		onclose: () => void;
		/** Something tapped on a card that is the same as saying it (a payment method). */
		onsay?: (text: string) => void;
	} = $props();

	/** Sending operations shown on the message card (preview, the yes, then the real status). */
	const SENDS = new Set(['customers_send_message_create', 'messages_send_bill_create']);
	/** Saving or sending a campaign: the campaign card (its message, who gets it), with the same Yes and No. */
	const CAMPAIGN_OPS = new Set(['marketing_campaigns_create', 'marketing_campaigns_send_create']);
	const CAMPAIGN_VISUALS = new Set(['campaign_draft', 'campaign_preview', 'campaign', 'campaigns']);
	const operationOf = (c: FocusCard) => (c.kind === 'action' && c.action.kind === 'api_operation' ? str((c.action.params as Record<string, unknown> | undefined)?.operation_id) : '');

	const attention = (items: unknown): Attention[] =>
		list(items).map((i) => ({ severity: str(i.severity), title: str(i.title), detail: str(i.detail), href: str(i.href) || null }));
</script>

{#if card.kind === 'visual'}
	{#if card.type === 'sales_summary'}
		<SalesCard data={card.data} {onclose} />
	{:else if card.type === 'profit_and_loss'}
		<ProfitCard data={card.data} {onclose} />
	{:else if card.type === 'stock_status'}
		<StockCard data={card.data} {onclose} />
	{:else if card.type === 'needs_attention'}
		<AttentionCardView items={attention(card.data.items)} title={cardTitle(card)} {onclose} />
	{:else if card.type === 'team_today'}
		<TeamCard data={card.data} {onclose} />
	{:else if card.type === 'item_profit'}
		<MenuCard data={card.data} {onclose} />
	{:else if card.type === 'floor_and_checklists' && showsChecklists(card.data, card.asked)}
		<ChecklistCard data={card.data} {onclose} />
	{:else if card.type === 'floor_and_checklists'}
		<TablesCard data={card.data} {onclose} />
	{:else if card.type === 'sales_trend'}
		<SalesTrendCard data={card.data} {onclose} />
	{:else if card.type === 'ai_credits'}
		<CreditsCard data={card.data} {onclose} />
	{:else if card.type === 'customer'}
		<CustomerCard customer={card.data} {onclose} />
	{:else if card.type === 'message_preview'}
		<MessageCard preview={card.data} {onclose} />
	{:else if card.type === 'message_result'}
		<MessageCard result={card.data} {onclose} />
	{:else if card.type === 'open_bills'}
		<OpenBillsCard data={card.data} {onclose} />
	{:else if card.type === 'transactions'}
		<TransactionsCard data={card.data} {onclose} />
	{:else if card.type === 'workflow'}
		<WorkflowCard data={card.data} {onclose} />
	{:else if CAMPAIGN_VISUALS.has(card.type)}
		<CampaignCard type={card.type} data={card.data} {onclose} />
	{:else}
		<FactsCard type={card.type} data={card.data} title={cardTitle(card)} {onclose} />
	{/if}
{:else if card.kind === 'attention'}
	<AttentionCardView items={card.items} title={cardTitle(card)} {onclose} {onopen} />
{:else if card.kind === 'bill'}
	<BillCardView {card} state={cardState} {ondecide} {onupi} {onclose} {onsay} />
{:else if card.kind === 'action' && card.action.kind === 'api_operation' && SENDS.has(str((card.action.params as Record<string, unknown> | undefined)?.operation_id))}
	<!-- A message waiting for "yes, send it", then what really happened to it. -->
	<MessageCard action={card.action} state={cardState} {ondecide} {onclose} />
{:else if card.kind === 'action' && CAMPAIGN_OPS.has(operationOf(card))}
	<CampaignCard action={card.action} state={cardState} {ondecide} {onclose} />
{:else if card.kind === 'action' && card.action.kind === 'api_operation'}
	<OperationCardView {card} state={cardState} {ondecide} {onclose} />
{:else if card.kind === 'action'}
	<ActionCardView {card} state={cardState} {ondecide} {onclose} />
{:else if card.kind === 'drafts'}
	<DraftsCardView {card} state={cardState} {ondecide} {onopen} {onclose} />
{:else if card.kind === 'order'}
	<OrderCardView bill={card.bill} {onsell} {onclose} />
{/if}
