// The AI assistant section of Settings: the shapes agent_commerce returns, the write-only key
// handling and the one save call. The API key never leaves the password input except in the
// save request's body; nothing here logs it or keeps it after the save.

export interface AiSettings {
	enabled: 0 | 1 | boolean
	provider: string
	model: string | null
	fallback_provider: string | null
	fallback_model: string | null
	daily_cost_cap_usd: number
	daily_message_limit_per_user: number
	max_response_tokens: number
	brand_name: string | null
	brand_style: string | null
	personality: string | null
	tone_of_voice: string | null
	tone_notes: string | null
	always_say: string | null
	banned_terms: string | null
	banned_term_note: string | null
	api_key_set: boolean
	fallback_api_key_set: boolean
	providers: string[]
	tones: string[]
	/** Provider -> the model ids with a price on file: the only ones the daily cap can count. */
	priced_models?: Record<string, string[]>
}

export interface AiSpend {
	last_24h: { cost_usd: number; messages: number }
	cap: number
	month: { cost_usd: number; messages: number }
}

/** The editable fields, as the form holds them. */
export interface AiForm {
	enabled: boolean
	provider: string
	model: string
	fallback_provider: string
	fallback_model: string
	daily_cost_cap_usd: number
	daily_message_limit_per_user: number | ''
	max_response_tokens: number
	brand_name: string
	brand_style: string
	personality: string
	tone_of_voice: string
	tone_notes: string
	always_say: string
	banned_terms: string
	banned_term_note: string
}

/** What the user did with one key field: nothing, typed a new key, or chose Remove. */
export interface KeyEdit {
	mode: 'keep' | 'replace' | 'remove'
	value: string
}

export const CUSTOM_TONE = 'Custom'

export function formFrom(doc: AiSettings): AiForm {
	return {
		enabled: !!doc.enabled,
		provider: doc.provider || '',
		model: doc.model || '',
		fallback_provider: doc.fallback_provider || '',
		fallback_model: doc.fallback_model || '',
		daily_cost_cap_usd: Number(doc.daily_cost_cap_usd) || 0,
		daily_message_limit_per_user: Number(doc.daily_message_limit_per_user) || 0,
		max_response_tokens: Number(doc.max_response_tokens) || 0,
		brand_name: doc.brand_name || '',
		brand_style: doc.brand_style || '',
		personality: doc.personality || '',
		tone_of_voice: doc.tone_of_voice || '',
		tone_notes: doc.tone_notes || '',
		always_say: doc.always_say || '',
		banned_terms: doc.banned_terms || '',
		banned_term_note: doc.banned_term_note || '',
	}
}

export function untouchedKey(): KeyEdit {
	return { mode: 'keep', value: '' }
}

/**
 * The value to send for one key: the new key, "" to remove it, or undefined to leave it out so
 * the server keeps the stored one. An opened but empty Replace field keeps the stored key.
 */
export function keyToSend(edit: KeyEdit): string | undefined {
	if (edit.mode === 'remove') return ''
	if (edit.mode === 'replace' && edit.value.trim()) return edit.value
	return undefined
}

/**
 * The provider to name in "Enter the API key for <provider>", or null: shown when the provider
 * changed from the saved one and no new key has been typed. The server enforces the same rule.
 */
export function keyNeededFor(saved: string | null, current: string, edit: KeyEdit): string | null {
	if (!current || current === (saved || '')) return null
	if (edit.mode === 'replace' && edit.value.trim()) return null
	return current
}

/** The page's own checks, worded as the server words them; the server still decides. */
export function budgetProblem(form: AiForm): string | null {
	return Number(form.daily_cost_cap_usd) > 0
		? null
		: 'The daily cost cap must be above 0. A cap is always on.'
}

/**
 * An emptied or negative message limit: the server would read it as 0, "no limit", which the
 * field says only 0 means.
 */
export function limitProblem(form: AiForm): string | null {
	const limit = form.daily_message_limit_per_user
	return limit === '' || !Number.isInteger(Number(limit)) || Number(limit) < 0
		? 'Enter 0 or more messages a day. 0 means no limit.'
		: null
}

export function toneProblem(form: AiForm): string | null {
	return form.tone_of_voice === CUSTOM_TONE && !form.tone_notes.trim()
		? 'A Custom tone of voice needs tone notes.'
		: null
}

export function formProblem(form: AiForm): string | null {
	return budgetProblem(form) || limitProblem(form) || toneProblem(form)
}

export function formatUsd(value: number): string {
	return `$${(Number(value) || 0).toFixed(2)}`
}

/** How far through the daily cap the last 24 hours are, 0 to 100. */
export function capShare(spend: AiSpend): number {
	if (!spend.cap || spend.cap <= 0) return 0
	return Math.min(100, Math.max(0, (spend.last_24h.cost_usd / spend.cap) * 100))
}

interface FrappeError extends Error {
	status?: number
	messages: string[]
}

/** The first server message on a failed call, or a plain fallback. */
export function serverMessage(error: unknown, fallback: string): string {
	const failure = error as { messages?: string[]; message?: string } | null
	return failure?.messages?.[0] || fallback
}

/**
 * POST the settings to Shop's delegation, without frappe-ui's `call`: that one prints the
 * request's params to the console when a response carries debug output, and these params can
 * hold an API key. Errors come back shaped like frappe-ui's (`messages`, `status`).
 */
export interface AiSaveResult {
	settings: AiSettings
	/** Warnings the server raised on a successful save (a banned term in the brand voice). */
	notices: string[]
}

export async function saveAiSettings(
	values: AiForm,
	apiKey: string | undefined,
	fallbackApiKey: string | undefined,
): Promise<AiSaveResult> {
	const body: Record<string, unknown> = { values }
	if (apiKey !== undefined) body.api_key = apiKey
	if (fallbackApiKey !== undefined) body.fallback_api_key = fallbackApiKey
	const headers: Record<string, string> = {
		Accept: 'application/json',
		'Content-Type': 'application/json; charset=utf-8',
		'X-Frappe-Site-Name': window.location.hostname,
	}
	const token = (window as { csrf_token?: string }).csrf_token
	if (token && token !== '{{ csrf_token }}') headers['X-Frappe-CSRF-Token'] = token

	const response = await fetch('/api/method/shop.agent.chat.save_ai_settings', {
		method: 'POST',
		headers,
		body: JSON.stringify(body),
	})
	const payload = await response.json().catch(() => ({}))
	// An OK response without the settings object (a proxy page, say) is not a save.
	const saved = payload?.message
	if (response.ok && saved && typeof saved === 'object' && !Array.isArray(saved)) {
		return { settings: saved as AiSettings, notices: serverMessages(payload) }
	}

	const error = new Error('Could not save the AI assistant settings') as FrappeError
	error.status = response.status
	error.messages = response.ok ? [] : serverMessages(payload)
	throw error
}

function serverMessages(payload: { _server_messages?: string; _error_message?: string }) {
	let messages: string[] = []
	try {
		messages = (JSON.parse(payload._server_messages || '[]') as string[]).map((raw) => {
			try {
				return JSON.parse(raw).message as string
			} catch {
				return raw
			}
		})
	} catch {
		messages = []
	}
	messages = messages.filter(Boolean).map(plainText)
	if (!messages.length && payload._error_message) messages = [plainText(payload._error_message)]
	return messages
}

/**
 * Server messages can carry markup (a bold field name); the page shows them as text. DOMParser,
 * not innerHTML on a live element: its document is inert, so no handler or image ever runs.
 */
function plainText(text: string): string {
	const parsed = new DOMParser().parseFromString(text, 'text/html')
	return (parsed.body.textContent || '').trim()
}
