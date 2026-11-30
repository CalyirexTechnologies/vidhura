// Order types (the server's Order.mode) and which ones each kind of business offers at the till.
import { tFirst } from '#lib/i18n/index.svelte.ts';

export type OrderMode = 'counter' | 'dine_in' | 'takeaway' | 'delivery' | 'appointment' | 'on_site';

export const ORDER_MODES: OrderMode[] = ['counter', 'dine_in', 'takeaway', 'delivery', 'appointment', 'on_site'];

const FOOD = new Set(['cafe', 'restaurant', 'qsr', 'bakery', 'cloud_kitchen']);
const SERVICES = new Set(['salon', 'services', 'gym']);

/** Cafés, restaurants, bakeries: businesses with a kitchen. */
export const isFood = (template: string): boolean => FOOD.has(template);

/** The order types shown at the till for a business type (`app.template`); the first is the usual one. */
export function modesFor(template: string): OrderMode[] {
	if (FOOD.has(template)) return ['counter', 'dine_in', 'takeaway', 'delivery'];
	if (SERVICES.has(template)) return ['appointment', 'on_site'];
	return ['counter', 'delivery'];
}

export const isMode = (value: unknown): value is OrderMode => typeof value === 'string' && (ORDER_MODES as string[]).includes(value);

/** "Takeaway", "Home visit"… in the screen's language; `fallback` is the server's own label. */
export const modeLabel = (mode: string | null | undefined, fallback = ''): string => (mode ? tFirst([`mode.${mode}`], fallback || mode) : fallback);
