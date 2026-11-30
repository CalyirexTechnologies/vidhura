// Words Vidhura says in Focus mode, in a given language: the language the person spoke (when the app has words for
// it), else the app's language. The screen's own words use t() as usual. Vidhura never speaks first, so there is no
// greeting here: its first words are its answer to the person.
import { i18n, isLang, type Lang } from '#lib/i18n/index.svelte.ts';
import focusWords from '#lib/i18n/pages/focus.ts';

const WORDS = focusWords as Record<Lang, Record<string, string>>;

/** The app language to say things in: the spoken one if the app has words for it, else the UI language. */
export const speechLang = (lang: string | null | undefined): Lang => (isLang(lang) ? lang : i18n.lang);

export function sayIn(lang: string, key: string, vars?: Record<string, string | number>): string {
	const text = WORDS[speechLang(lang)]?.[key] ?? WORDS.en[key] ?? key;
	if (!vars) return text;
	return text.replace(/\{(\w+)\}/g, (match, name: string) => (name in vars ? String(vars[name]) : match));
}
