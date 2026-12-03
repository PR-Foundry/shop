// Helpers for the Assistant page. Everything here returns plain text: the page renders it with
// interpolation, so record data from the server can never become markup.

export type ActionStatus = 'Proposed' | 'Done' | 'Failed' | 'Rejected'

export interface AgentAction {
	name: string
	title: string
	arguments?: unknown
	status: ActionStatus
	batch: string
	result?: unknown
	error?: string | null
	proposed_at?: string
	/** Seconds left to approve, by the server's clock; only on a Proposed action. */
	expires_in?: number
}

/** The server's text for a proposal past its time (agent_commerce `EXPIRED_ERROR`). */
export const EXPIRED_COPY = 'This proposal expired; ask again.'

/**
 * Milliseconds since the epoch for a server datetime ("2026-12-03 10:15:00.123456"), read as UTC.
 *
 * The site's timezone is not known here, so both server times the page compares (`server_time` and
 * a conversation's `started_at`) are read the same way; only their difference matters.
 */
export function serverMs(text?: string | null): number | null {
	const match = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?/.exec(
		text || '',
	)
	if (!match) return null
	const [, y, mo, d, h, mi, s, frac] = match
	const ms = frac ? Math.floor(Number((frac + '000000').slice(0, 6)) / 1000) : 0
	return Date.UTC(+y, +mo - 1, +d, +h, +mi, +s, ms)
}

/**
 * The conversation a timed-out first message started: the newest one that began at or after the
 * send, by the server's clock. `sentAt` is in `serverMs` terms; `slackMs` absorbs the error in
 * reading the server's clock from the status call.
 */
export function startedSince<T extends { name: string; started_at?: string | null }>(
	sessions: T[] | null | undefined,
	sentAt: number,
	slackMs = 5000,
): string | null {
	let best: { name: string; at: number } | null = null
	for (const session of sessions || []) {
		const at = serverMs(session.started_at)
		if (at === null || at < sentAt - slackMs) continue
		if (!best || at > best.at) best = { name: session.name, at }
	}
	return best?.name ?? null
}

export const LIMIT_COPY =
	'Daily assistant limit reached. Your change was applied; the assistant will reply tomorrow.'

export const DECISION_TIMEOUT_COPY =
	'Your decision may still be going through. Check again in a moment before deciding again.'

export const TIMEOUT_COPY =
	'The assistant took too long to answer. Any changes it proposed are shown below.'

const VALUE_MAX = 120

/**
 * Plain copy for each support_bot `profile_ready` reason, plus Shop's `not_installed` and
 * `not_store_manager`.
 */
export function notReadyCopy(reason?: string | null): { title: string; text: string } {
	switch (reason) {
		case 'not_store_manager':
			return {
				title: 'The assistant is for Shop Managers',
				text: 'Ask an administrator to add the Shop Manager role to your user.',
			}
		case 'not_installed':
			return {
				title: "The assistant isn't installed",
				text: "This site doesn't have the store assistant. Ask an administrator to install it.",
			}
		case 'no_profile':
			return {
				title: "The assistant isn't set up yet",
				text: 'Its settings are missing on this site. Ask an administrator to finish setting it up.',
			}
		case 'not_migrated':
			return {
				title: 'The assistant is waiting for a site update',
				text: 'The site needs to finish updating before the assistant can run. Ask an administrator to run the update.',
			}
		case 'disabled':
			return {
				title: 'The store assistant is off',
				text: 'Turn it on under Settings → AI assistant.',
			}
		case 'no_key':
			return {
				title: "This shop's AI account isn't set up yet",
				text: 'Add an API key under Settings → AI assistant',
			}
		case 'no_tool_provider':
			return {
				title: "The configured AI provider can't use tools",
				text: 'The assistant needs a provider that can look things up and propose changes. Choose another provider under Settings → AI assistant.',
			}
		case 'unpriced_model':
			return {
				title: 'Choose a listed AI model',
				text: "The chosen AI model has no price on file, so the daily cap can't be enforced. Choose a listed model under Settings → AI assistant.",
			}
		default:
			return {
				title: "The assistant isn't available right now",
				text: 'Its status could not be read. Try again in a moment.',
			}
	}
}

/**
 * For the reasons a shop manager fixes under Settings → AI assistant: the text for someone who
 * can't open it (`can_configure` false). The card links there for everyone else.
 */
export const ASK_A_MANAGER: Record<string, string> = {
	no_key: 'Ask a shop manager to add an API key under Settings → AI assistant.',
	disabled: 'Ask a shop manager to turn it on.',
	no_tool_provider: 'Ask a shop manager to choose another AI provider.',
	unpriced_model: 'Ask a shop manager to choose a listed AI model.',
}

/** `item_code` becomes "Item code". */
export function labelFor(key: string): string {
	const words = key.replace(/[_-]+/g, ' ').replace(/\s+/g, ' ').trim().toLowerCase()
	return words ? words[0].toUpperCase() + words.slice(1) : key
}

export function truncate(text: string, max = VALUE_MAX): string {
	return text.length > max ? `${text.slice(0, max - 1).trimEnd()}…` : text
}

/** One line of text for any argument value: lists and objects compact, never raw JSON. */
export function describeValue(value: unknown, depth = 0): string {
	if (value === null || value === undefined || value === '') return 'None'
	if (typeof value === 'boolean') return value ? 'Yes' : 'No'
	if (typeof value === 'number' || typeof value === 'string') return String(value)
	if (Array.isArray(value)) {
		if (!value.length) return 'None'
		if (depth > 0) {
			// a short list of plain values reads better inline than as a count
			const plain = value.every((item) => item === null || typeof item !== 'object')
			const inline = value.map((item) => describeValue(item, depth + 1)).join(', ')
			if (plain && inline.length <= 60) return inline
			return `${value.length} ${value.length === 1 ? 'item' : 'items'}`
		}
		return value.map((item) => describeValue(item, depth + 1)).join(depth ? ', ' : '; ')
	}
	if (typeof value === 'object') {
		const entries = Object.entries(value as Record<string, unknown>)
		if (!entries.length) return 'None'
		if (depth > 1) return `${entries.length} fields`
		return entries
			.map(([key, inner]) => `${labelFor(key)}: ${describeValue(inner, depth + 1)}`)
			.join(', ')
	}
	return String(value)
}

export interface ArgumentRow {
	label: string
	value: string
	full: string
}

/** Label and value rows for an action's arguments. */
export function argumentRows(args: unknown): ArgumentRow[] {
	if (args === null || args === undefined || args === '') return []
	if (typeof args !== 'object' || Array.isArray(args)) {
		const full = describeValue(args)
		return [{ label: 'Details', value: truncate(full), full }]
	}
	return Object.entries(args as Record<string, unknown>).map(([key, value]) => {
		const full = describeValue(value)
		return { label: labelFor(key), value: truncate(full), full }
	})
}

/** The marker agent_commerce leaves in `result` on an action refused for a banned term. */
export function isBannedTermRefusal(result: unknown): boolean {
	let parsed = result
	if (typeof result === 'string') {
		try {
			parsed = JSON.parse(result)
		} catch {
			return false
		}
	}
	if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return false
	const record = parsed as Record<string, unknown>
	return Object.keys(record).length === 1 && record.refused === 'banned_term'
}

/**
 * A short line saying what a Done action did. Never the banned-term marker: that is not a tool
 * result, and the action's error text says why it was refused.
 */
export function resultSummary(result: unknown): string {
	if (result === null || result === undefined || result === '') return ''
	if (isBannedTermRefusal(result)) return ''
	if (typeof result === 'string') return truncate(result, 200)
	if (typeof result === 'object' && !Array.isArray(result)) {
		const record = result as Record<string, unknown>
		for (const key of ['message', 'summary']) {
			if (typeof record[key] === 'string' && record[key])
				return truncate(record[key] as string, 200)
		}
	}
	return truncate(describeValue(result), 200)
}

/** True for the failures where the turn may still be running on the server. */
export function isTimeout(exception: unknown): boolean {
	const status = (exception as { status?: number })?.status
	if (status === 502 || status === 504 || status === 524) return true
	// fetch rejects with a TypeError when the connection drops or times out
	return exception instanceof TypeError
}

export function readable(exception: unknown): string {
	const failure = exception as { messages?: string[]; message?: string }
	return failure?.messages?.[0] || failure?.message || 'Something went wrong. Try again.'
}

export type Segment = { kind: 'text' | 'strong' | 'code'; text: string }

/** Splits a reply into plain, **bold** and `code` runs, rendered as text by the template. */
export function segments(content: string): Segment[] {
	const out: Segment[] = []
	const pattern = /\*\*([^*]+)\*\*|`([^`\n]+)`/g
	let last = 0
	for (const match of content.matchAll(pattern)) {
		const at = match.index ?? 0
		if (at > last) out.push({ kind: 'text', text: content.slice(last, at) })
		out.push(
			match[1] !== undefined
				? { kind: 'strong', text: match[1] }
				: { kind: 'code', text: match[2] },
		)
		last = at + match[0].length
	}
	if (last < content.length) out.push({ kind: 'text', text: content.slice(last) })
	return out
}
