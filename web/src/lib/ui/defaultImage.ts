// The picture shown on an item, service or product that has no photo of its own: one of three per kind of business
// (static/defaults/<template>-<n>.webp, made by the backend's `manage.py make_default_images`). The item's category
// picks which, so a category shows the same picture on the Sell screen, the Menu and the customer's menu.

const KNOWN = new Set(['cafe', 'salon', 'retail', 'bakery', 'boutique', 'gym', 'custom']);

// Category words that clearly belong with one picture, checked in order (the first match wins):
// café 1 coffee & tea, 2 South Indian breakfast, 3 desserts · salon 1 hair, 2 skin, 3 nails ·
// kirana 1 staples, 2 packaged, 3 fresh & daily · bakery 1 cakes, 2 breads, 3 sweets ·
// boutique 1 clothes rack, 2 sarees & ethnic, 3 tailoring · gym 1 weights, 2 classes & yoga, 3 supplements.
const WORDS: Record<string, [RegExp, number][]> = {
	cafe: [
		[/dessert|sweet|cake|bake|pastr|brownie|ice ?cream/i, 3],
		[/coffee|\btea|chai|drink|beverage|juice|shake|lassi/i, 1],
		[/food|breakfast|tiffin|dosa|idli|meal|snack|south indian|lunch|dinner|starter|main|sandwich|burger|rice|bowl|thali/i, 2]
	],
	salon: [
		[/nail|manicure|pedicure/i, 3],
		[/skin|facial|face|clean-?up|spa|wax|thread|massage|body|bridal|make-?up/i, 2],
		[/hair|cut|colou?r|styl|retail|product/i, 1]
	],
	retail: [
		[/dairy|milk|bread|egg|fresh|fruit|vegetable|daily/i, 3],
		[/staple|grain|rice|atta|flour|dal|pulse|\boil|spice|masala|sugar/i, 1],
		[/packag|snack|biscuit|household|personal|care|toilet|clean|beverage|drink/i, 2]
	],
	bakery: [
		[/sweet|mithai|laddu|barfi|halwa/i, 3],
		[/cake|pastr|dessert/i, 1],
		[/bread|bun|pav|snack|puff|biscuit|cookie|rusk|khari/i, 2]
	],
	boutique: [
		[/alter|tailor|stitch/i, 3],
		[/women|ladies|saree|sari|ethnic|kurt|lehenga|bridal|dupatta/i, 2],
		[/men|kid|western|shirt|jean|foot|shoe|accessor/i, 1]
	],
	gym: [
		[/shop|supplement|protein|nutrition|drink|store/i, 3],
		[/class|yoga|zumba|train|session|diet|dance/i, 2],
		[/plan|member|pass|weight|gym|cardio/i, 1]
	]
};

/** A small stable hash (FNV-1a), so a category nothing above matches still keeps its picture. */
function hash(text: string): number {
	let h = 0x811c9dc5;
	for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 0x01000193);
	return h >>> 0;
}

/** `/defaults/<template>-<1..3>.webp` for an item without a photo. `key` is its category's name (or id). */
export function defaultImage(template: string | null | undefined, key: string | null | undefined): string {
	const tpl = template && KNOWN.has(template) ? template : 'custom';
	const text = (key ?? '').trim().toLowerCase();
	const n = WORDS[tpl]?.find(([words]) => words.test(text))?.[1] ?? (hash(text) % 3) + 1;
	return `/defaults/${tpl}-${n}.webp`;
}
