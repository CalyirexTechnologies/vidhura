// Cameras screen (backend: cctv/views.py, cctv/services.py). Shapes the schema leaves loose, frame grabbing and the
// small helpers every tab shares. A frame is read by the AI and thrown away unless it shows a rule break (then it is
// kept a few days as the alert's screenshot). Test feeds (a looping demo video, a shared tab) are kept apart.
import { aiProblem } from '#lib/ai/shared.ts';
import { readError } from '#lib/api/errors.ts';
import type { components } from '#lib/api/schema.ts';
import { formatNumber } from '#lib/format.ts';
import { has, i18n, t } from '#lib/i18n/index.svelte.ts';

export type Camera = components['schemas']['Camera'];
export type Area = components['schemas']['CameraAreaEnum'];
/** Who sees a camera and its alerts: the owner only, the owner and managers, or everyone at work. */
export type Audience = components['schemas']['CameraAudienceEnum'];
export type Tab = 'overview' | 'live' | 'alerts' | 'history' | 'cameras';
export type FeedKind = components['schemas']['CameraFeedKindEnum'];
export type DressCode = { gloves: boolean; uniform: string; hair_covered: boolean; mask: boolean; no_jewellery: boolean };
export type Rule = components['schemas']['CameraAlertRuleEnum'];
export type AlertStatus = components['schemas']['CameraAlertStatusEnum'];
/** Which feeds a list shows: real cameras only, test feeds only, or both. */
export type FeedFilter = 'exclude' | 'only' | 'include';
export type Box = { x: number; y: number; w: number; h: number };
export type Violation = { rule: Rule; person: string; detail: string; confidence: number; severity: Severity; box: Box | null; alert?: boolean };
/** One alert as the API returns it, with the JSON fields typed. */
export type Alert = Omit<components['schemas']['Alert'], 'box' | 'severity'> & { box: Box | null; severity: Severity };
/** GET /api/cctv/cameras/setup/: dress-code presets by area and what one check costs. */
export type Setup = {
	presets: Record<string, DressCode>;
	credits_per_check: string;
	value_paise_per_check: number;
	basis: 'recent' | 'typical';
	min_seconds: number;
	max_seconds: number;
	test_default_seconds: number;
};
export type TableState = 'in_use' | 'needs_cleaning' | 'clean_empty';
export type Severity = 'low' | 'medium' | 'high';
export type Issue = { kind: string; severity: Severity; detail: string };

/** One check as the API returns it, with the JSON fields typed. */
export type Check = Omit<components['schemas']['Check'], 'tables' | 'issues' | 'actions' | 'violations'> & {
	tables: { name: string; state: TableState }[];
	issues: Issue[];
	violations: Violation[];
	actions: string[];
};

/** GET /api/cctv/overview/ (cctv/services.py overview). */
export type OpenIssue = Issue & { camera: string; at: string };
export type OverviewRow = {
	camera: string;
	location: string;
	area: Area;
	is_test?: boolean;
	last_checked_at: string | null;
	latest: {
		summary: string;
		people: number | null;
		queue: number | null;
		issues: Issue[];
		violations?: Violation[];
		actions: string[];
		at: string;
		is_test?: boolean;
	} | null;
};
export type AlertsToday = { count: number; open: number; by_rule: Record<string, number> };
export type Overview = {
	cameras: OverviewRow[];
	checks_today: number;
	tables_updated_today: number;
	open_issues: OpenIssue[];
	alerts_today?: AlertsToday;
	test_alerts_today?: AlertsToday;
};

export const AREAS: Area[] = ['tables', 'kitchen', 'counter', 'entrance', 'chairs', 'store', 'other'];
export const AUDIENCES: Audience[] = ['owner', 'managers', 'team'];
export const SEVERITY_ORDER: Record<Severity, number> = { high: 0, medium: 1, low: 2 };
export const FEED_KINDS: FeedKind[] = ['live', 'test'];
export const DRESS_FLAGS = ['gloves', 'hair_covered', 'mask', 'no_jewellery'] as const;
export const NO_RULES: DressCode = { gloves: false, uniform: '', hair_covered: false, mask: false, no_jewellery: false };
/** Seconds between frames: 10 s to 10 min. A test feed starts at 20 s so a demo shows alerts quickly. */
export const MIN_SECONDS = 10;
export const MAX_SECONDS = 600;
export const TEST_SECONDS = 20;

export function asCheck(raw: components['schemas']['Check']): Check {
	const list = <T>(value: unknown): T[] => (Array.isArray(value) ? (value as T[]) : []);
	return {
		...raw,
		tables: list(raw.tables),
		issues: list(raw.issues),
		violations: list<Violation>(raw.violations),
		actions: list<string>(raw.actions).map(String)
	};
}

export function asAlert(raw: components['schemas']['Alert']): Alert {
	const box = raw.box && typeof raw.box === 'object' ? (raw.box as Box) : null;
	return { ...raw, box, severity: (raw.severity ?? 'medium') as Severity };
}

export function dressCodeOf(camera: Camera | null | undefined): DressCode {
	const d = (camera?.dress_code ?? {}) as Partial<DressCode>;
	return { ...NO_RULES, ...d, uniform: d.uniform ?? '' };
}

/** How many rules a camera checks (dress code plus the free-text one). */
export function ruleCount(camera: Camera | null | undefined): number {
	const d = dressCodeOf(camera);
	return DRESS_FLAGS.filter((k) => d[k]).length + (d.uniform.trim() ? 1 : 0) + (camera?.rules?.trim() ? 1 : 0);
}

/** A camera is a test feed when it is marked test or plays a test video. */
export const isTestCamera = (camera: Camera | null | undefined) => !!camera && (camera.feed_kind === 'test' || !!camera.has_test_video);

/** "every 20 s", "every 5 min", "every 1 min 30 s". */
export function everyLabel(seconds: number): string {
	const s = Math.max(1, Math.round(seconds));
	if (s < 60) return t('cam.every.sec', { n: formatNumber(s) });
	if (s % 60 === 0) return t('cam.every.min', { n: formatNumber(s / 60) });
	return t('cam.every.min_sec', { m: formatNumber(Math.floor(s / 60)), s: formatNumber(s % 60) });
}

/** "0:42" into a looping test video. */
export function loopLabel(seconds: number | null | undefined): string {
	if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return '';
	const s = Math.max(0, Math.floor(seconds));
	return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

export const ruleLabel = (rule: string) => (has(`cam.rule.${rule}`) ? t(`cam.rule.${rule}`) : rule);
export const confidenceLabel = (c: number) => `${Math.round(c * 100)}%`;
/** "34.2" or "120" credits (the API sends "34.200"). */
export function creditsText(credits: string | number): string {
	const n = Number(credits) || 0;
	return formatNumber(n, n < 10 ? 2 : n < 100 ? 1 : 0);
}

export const areaLabel = (area: string) => (has(`cam.area.${area}`) ? t(`cam.area.${area}`) : area);
export const audienceLabel = (audience: string) => (has(`cam.audience.${audience}`) ? t(`cam.audience.${audience}`) : audience);
export const kindLabel = (kind: string) => (has(`cam.kind.${kind}`) ? t(`cam.kind.${kind}`) : kind);

// ---- API calls ------------------------------------------------------------------------------------------------------

/** Await an API call without throwing: `data` when it worked, else the error body and HTTP status (0 = offline). */
export async function call<T>(
	request: Promise<{ data?: T; error?: unknown; response: Response }>
): Promise<{ data: T | undefined; error: unknown; status: number; response?: Response }> {
	try {
		const { data, error, response } = await request;
		return { data: response.ok ? data : undefined, error, status: response.status, response };
	} catch {
		return { data: undefined, error: null, status: 0 };
	}
}

/** What to tell the person when a call failed. */
export function problem(result: { error: unknown; status: number; response?: Response }): string {
	if (!result.status || result.status === 502 || result.status === 504) return t('cam.offline');
	const ai = aiProblem(result.response, result.error);
	if (ai === 'no_credits') return t('cam.no_credits');
	if (ai === 'unavailable') return t('cam.ai_unavailable');
	const { message, fields } = readError(result.error);
	return [message, ...Object.entries(fields).filter(([key]) => key !== 'code').map(([, text]) => text)].filter(Boolean).join(' ') || t('common.error');
}

// ---- frames ---------------------------------------------------------------------------------------------------------

const MAX_SIDE = 1280;
const QUALITY = 0.8;

function toJpeg(source: CanvasImageSource, width: number, height: number): Promise<Blob | null> {
	const scale = Math.min(1, MAX_SIDE / Math.max(width, height));
	const canvas = document.createElement('canvas');
	canvas.width = Math.max(1, Math.round(width * scale));
	canvas.height = Math.max(1, Math.round(height * scale));
	const ctx = canvas.getContext('2d');
	if (!ctx) return Promise.resolve(null);
	ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
	return new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', QUALITY));
}

/** The frame showing now in a playing video (camera or shared screen), at most 1280 px, JPEG 0.8. */
export function frameFromVideo(video: HTMLVideoElement): Promise<Blob | null> {
	if (!video.videoWidth || !video.videoHeight) return Promise.resolve(null);
	return toJpeg(video, video.videoWidth, video.videoHeight);
}

/** A chosen photo, redrawn at most 1280 px as JPEG 0.8. Falls back to the file if the browser can't draw it. */
export async function frameFromFile(file: File): Promise<Blob> {
	try {
		const url = URL.createObjectURL(file);
		const img = new Image();
		img.src = url;
		await img.decode();
		const blob = await toJpeg(img, img.naturalWidth, img.naturalHeight);
		URL.revokeObjectURL(url);
		return blob ?? file;
	} catch {
		return file;
	}
}

/**
 * The multipart body for POST /check/ (openapi-fetch passes FormData through untouched). `source` says where the frame
 * came from (a test video is always a test feed on the server) and `loopPosition` where in the test video it was.
 */
export function frameForm(frame: Blob, source?: 'camera' | 'screen' | 'photo' | 'video', loopPosition?: number): FormData {
	const form = new FormData();
	const type = frame.type || 'image/jpeg';
	const ext = type === 'image/png' ? 'png' : type === 'image/webp' ? 'webp' : 'jpg';
	form.append('image', new File([frame], `frame.${ext}`, { type }));
	if (source) form.append('source', source);
	if (loopPosition !== undefined && Number.isFinite(loopPosition)) form.append('loop_position', loopPosition.toFixed(1));
	return form;
}

// ---- time -----------------------------------------------------------------------------------------------------------

/** "10 min ago", "2 hours ago", "yesterday" in the UI language. */
export function ago(iso: string | null | undefined, now = Date.now()): string {
	if (!iso) return '';
	const seconds = Math.round((new Date(iso).getTime() - now) / 1000);
	const rtf = new Intl.RelativeTimeFormat(i18n.locale, { numeric: 'auto', style: 'short' });
	const abs = Math.abs(seconds);
	if (abs < 45) return t('cam.just_now');
	if (abs < 3600) return rtf.format(Math.round(seconds / 60), 'minute');
	if (abs < 86_400) return rtf.format(Math.round(seconds / 3600), 'hour');
	return rtf.format(Math.round(seconds / 86_400), 'day');
}

/** "9:12 am" in the UI language. */
export function timeOf(iso: string | null | undefined): string {
	if (!iso) return '';
	return new Intl.DateTimeFormat(i18n.locale, { hour: 'numeric', minute: '2-digit' }).format(new Date(iso));
}

/** "Sat 21 Nov, 9:12 am". */
export function whenOf(iso: string | null | undefined): string {
	if (!iso) return '';
	return new Intl.DateTimeFormat(i18n.locale, { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }).format(new Date(iso));
}

/**
 * The server writes what changed in English, e.g. "Table 3: needs cleaning (seen on Front)". Say it in the UI
 * language when it has that shape; otherwise show it as it is.
 */
export function actionText(action: string): string {
	const m = /^(.*): (needs cleaning|ready) \(seen on (.*)\)$/.exec(action);
	if (!m) return action;
	return t(m[2] === 'ready' ? 'cam.action.ready' : 'cam.action.clean', { table: m[1], camera: m[3] });
}

/** The table or chair an action moved, and to what (for the AI line on the overview). */
export function actionParts(action: string): { table: string; to: 'clean' | 'ready' } | null {
	const m = /^(.*): (needs cleaning|ready) \(seen on .*\)$/.exec(action);
	return m ? { table: m[1], to: m[2] === 'ready' ? 'ready' : 'clean' } : null;
}
