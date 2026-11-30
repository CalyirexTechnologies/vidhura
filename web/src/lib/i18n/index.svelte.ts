// UI languages (spec §9): English, Hindi, Kannada, Telugu. Missing keys fall back to English, then the key.
import en from './en';
import hi from './hi';
import kn from './kn';
import te from './te';

export type Lang = 'en' | 'hi' | 'kn' | 'te';

export const LANGS: { code: Lang; label: string }[] = [
	{ code: 'en', label: 'English' },
	{ code: 'hi', label: 'हिन्दी' },
	{ code: 'kn', label: 'ಕನ್ನಡ' },
	{ code: 'te', label: 'తెలుగు' }
];

const DICTS: Record<Lang, Record<string, string>> = { en: { ...en }, hi: { ...hi }, kn: { ...kn }, te: { ...te } };

// Each screen keeps its own words in i18n/pages/<screen>.ts as { en, hi, kn, te }; they are merged here.
type PageDict = Partial<Record<Lang, Record<string, string>>>;
const PAGES = import.meta.glob<{ default: PageDict }>('./pages/*.ts', { eager: true });
for (const mod of Object.values(PAGES)) {
	for (const [lang, words] of Object.entries(mod.default) as [Lang, Record<string, string>][]) {
		if (lang in DICTS) Object.assign(DICTS[lang], words);
	}
}
const STORAGE_KEY = 'eq.lang';

export function isLang(value: unknown): value is Lang {
	return typeof value === 'string' && value in DICTS;
}

function storedLang(): Lang {
	try {
		const value = localStorage.getItem(STORAGE_KEY);
		if (isLang(value)) return value;
	} catch {
		// storage blocked (private mode): fall back to English
	}
	return 'en';
}

class I18n {
	lang = $state<Lang>('en');

	init(): void {
		this.set(storedLang());
	}

	set(lang: string): void {
		if (!isLang(lang)) return;
		this.lang = lang;
		try {
			localStorage.setItem(STORAGE_KEY, lang);
		} catch {
			// per-device convenience only
		}
		if (typeof document !== 'undefined') document.documentElement.lang = lang;
	}

	/** BCP 47 tag for number and date formatting, e.g. kn-IN. */
	get locale(): string {
		return `${this.lang}-IN`;
	}
}

export const i18n = new I18n();

export function has(key: string): boolean {
	return key in DICTS[i18n.lang] || key in DICTS.en;
}

export function t(key: string, vars?: Record<string, string | number>): string {
	const text = DICTS[i18n.lang][key] ?? DICTS.en[key] ?? key;
	if (!vars) return text;
	return text.replace(/\{(\w+)\}/g, (match, name: string) => (name in vars ? String(vars[name]) : match));
}

/** The first key that exists (most specific first), else the fallback text from the server. */
export function tFirst(keys: string[], fallback: string): string {
	for (const key of keys) if (has(key)) return t(key);
	return fallback;
}
