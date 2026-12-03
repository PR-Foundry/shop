<template>
	<div class="flex h-full flex-col">
		<div v-if="status.loading && !status.data" class="flex flex-1 items-center justify-center">
			<LoadingIndicator class="size-5 text-ink-gray-5" />
		</div>

		<AgentNotReady
			v-else-if="!ready"
			:reason="status.data?.reason"
			:can-configure="Boolean(status.data?.can_configure)"
		/>

		<template v-else>
			<header
				class="flex h-12 shrink-0 items-center justify-between gap-3 border-b border-outline-gray-1 px-6"
			>
				<h1 class="text-base font-semibold text-ink-gray-9">Assistant</h1>
				<div class="flex items-center gap-2">
					<AgentSessions
						:sessions="sessions.data || []"
						:current="sessionId"
						@select="openSession"
					/>
					<Button
						variant="subtle"
						:disabled="busy"
						data-shop="agent-new-chat"
						@click="newChat"
					>
						<template #prefix><LucidePlus class="size-4" /></template>
						New chat
					</Button>
				</div>
			</header>

			<div ref="scroller" class="flex-1 overflow-y-auto">
				<div
					class="mx-auto flex min-h-full w-full max-w-[820px] flex-col gap-6 px-6 py-8"
					:class="{ 'justify-center': empty }"
				>
					<AgentSuggestions v-if="empty" @pick="send" />

					<template v-for="(item, index) in items" :key="itemKey(item, index)">
						<AgentMessage
							v-if="item.kind === 'message'"
							:role="item.role"
							:content="item.content"
						/>

						<section
							v-else-if="batchActions(item.batch).length"
							class="flex flex-col gap-3"
							data-shop="agent-batch"
						>
							<div
								v-if="proposedIn(item.batch) >= 2"
								class="flex items-center justify-between gap-3"
							>
								<span class="text-sm text-ink-gray-6">
									{{ proposedIn(item.batch) }} changes are waiting for your
									approval
								</span>
								<Button
									variant="solid"
									:disabled="Boolean(deciding[item.batch])"
									:loading="deciding[item.batch]?.kind === 'all'"
									:label="`Approve all ${proposedIn(item.batch)} changes`"
									data-shop="agent-approve-all"
									@click="approveAll(item.batch)"
								>
									Approve all
								</Button>
							</div>
							<ActionCard
								v-for="action in batchActions(item.batch)"
								:key="action.name"
								:ref="(card) => setCard(action.name, card)"
								:action="shown(action)"
								:disabled="Boolean(deciding[item.batch])"
								:deciding="decidingKind(item.batch, action.name)"
								@approve="decide(action, 'approve')"
								@reject="decide(action, 'reject')"
							/>
						</section>

						<AgentNotice
							v-if="notice && noticeAfter === index"
							:notice="notice"
							:can-retry="Boolean(lastMessage)"
							:can-refresh="Boolean(sessionId)"
							:busy="busy"
							:refreshing="loadingSession"
							@retry="retry"
							@refresh="refresh"
						/>
					</template>

					<AgentTyping v-if="busy" />

					<AgentNotice
						v-if="notice && noticeAfter === -1"
						:notice="notice"
						:can-retry="Boolean(lastMessage)"
						:can-refresh="Boolean(sessionId)"
						:busy="busy"
						:refreshing="loadingSession"
						@retry="retry"
						@refresh="refresh"
					/>
				</div>
			</div>

			<div class="shrink-0 px-6 pb-6">
				<div class="mx-auto w-full max-w-[820px]">
					<AgentComposer
						:disabled="busy"
						:placeholder="sending ? 'The assistant is working on it' : undefined"
						@send="send"
					/>
					<p class="mt-2 text-center text-xs text-ink-gray-4">
						Enter to send, Shift and Enter for a new line. Changes need your approval.
					</p>
				</div>
			</div>
		</template>
	</div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { Button, LoadingIndicator, call, createResource } from 'frappe-ui'

import LucidePlus from '~icons/lucide/plus'

import ActionCard from '@/components/ActionCard.vue'
import AgentComposer from '@/components/AgentComposer.vue'
import AgentMessage from '@/components/AgentMessage.vue'
import AgentNotice, { type Notice } from '@/components/AgentNotice.vue'
import AgentNotReady from '@/components/AgentNotReady.vue'
import AgentSessions, { type AgentSession } from '@/components/AgentSessions.vue'
import AgentSuggestions from '@/components/AgentSuggestions.vue'
import AgentTyping from '@/components/AgentTyping.vue'
import {
	type AgentAction,
	LIMIT_COPY,
	DECISION_TIMEOUT_COPY,
	EXPIRED_COPY,
	TIMEOUT_COPY,
	isTimeout,
	notReadyCopy,
	readable,
	serverMs,
	startedSince,
} from '@/utils/assistant'

type Item =
	{ kind: 'message'; role: string; content?: string | null } | { kind: 'batch'; batch: string }

interface Decision {
	kind: 'approve' | 'reject' | 'all'
	action?: string
}

interface TurnReply {
	conversation?: string | null
	reply?: string | null
	actions?: AgentAction[]
	limited?: boolean
	message?: string
	ready?: boolean
	reason?: string
}

interface Outcome {
	action: string
	status: AgentAction['status']
	result?: unknown
	error?: string | null
}

interface SessionData {
	conversation: string
	messages: { role: string; content?: string | null; timestamp?: string | null }[]
	actions: AgentAction[]
}

// Server clock minus this browser's, from the status call: the page compares server times only.
let clockOffset: number | null = null

const status = createResource({
	url: 'shop.agent.setup.get_agent_status',
	auto: true,
	onSuccess(data: { server_time?: string }) {
		const server = serverMs(data?.server_time)
		clockOffset = server === null ? null : server - Date.now()
	},
})
// Loaded only once the assistant is ready: anyone else would only get a refusal.
const sessions = createResource({ url: 'shop.agent.chat.list_sessions' })

const ready = computed(() => Boolean(status.data?.ready))
watch(ready, (isReady) => isReady && sessions.fetch(), { immediate: true })

/** Now by the server's clock, in `serverMs` terms; null before the status call answered. */
function serverNow(): number | null {
	return clockOffset === null ? null : Date.now() + clockOffset
}

const sessionId = ref<string | null>(null)
const items = ref<Item[]>([])
const actions = ref<AgentAction[]>([])
const deciding = ref<Record<string, Decision>>({})
const notice = ref<Notice | null>(null)
const sending = ref(false)
const loadingSession = ref(false)
const lastMessage = ref('')
const scroller = ref<HTMLElement | null>(null)
const cards = new Map<string, { focusStatus: () => Promise<void> }>()

function setCard(name: string, card: unknown) {
	if (card) cards.set(name, card as { focusStatus: () => Promise<void> })
	else cards.delete(name)
}

const busy = computed(
	() => sending.value || loadingSession.value || Object.keys(deciding.value).length > 0,
)
// The timeout notice says the proposals are "shown below", so it sits under the person's last
// message, above what the server had; every other notice follows the conversation.
const noticeAfter = computed(() => {
	if (notice.value?.action !== 'refresh') return -1
	for (let index = items.value.length - 1; index >= 0; index--) {
		const item = items.value[index]
		if (item.kind === 'message' && item.role === 'user') return index
	}
	return -1
})
const empty = computed(() => !items.value.length && !busy.value && !notice.value)

// When each Proposed action stops being approvable, by this browser's clock: the server says how
// many seconds were left when the action reached the page.
const deadlines = new Map<string, number>()
const now = ref(Date.now())
const ticker = window.setInterval(() => (now.value = Date.now()), 10_000)
onBeforeUnmount(() => window.clearInterval(ticker))

function trackDeadlines(list: AgentAction[]) {
	const at = Date.now()
	for (const action of list) {
		if (action.status === 'Proposed' && typeof action.expires_in === 'number')
			deadlines.set(action.name, at + action.expires_in * 1000)
	}
}

/** An action as the page shows it: one past its time is Failed, as the server will record it. */
function shown(action: AgentAction): AgentAction {
	const deadline = deadlines.get(action.name)
	if (action.status !== 'Proposed' || deadline === undefined || now.value < deadline)
		return action
	return { ...action, status: 'Failed', error: EXPIRED_COPY }
}

const batchActions = (batch: string) => actions.value.filter((action) => action.batch === batch)
const proposedIn = (batch: string) =>
	batchActions(batch).filter((action) => shown(action).status === 'Proposed').length

function decidingKind(batch: string, action: string) {
	const decision = deciding.value[batch]
	return decision?.action === action && decision.kind !== 'all' ? decision.kind : null
}

function itemKey(item: Item, index: number) {
	return item.kind === 'batch' ? `batch-${item.batch}` : `message-${index}`
}

// ---------------------------------------------------------------------------
// Sending

async function send(message: string) {
	if (busy.value) return
	lastMessage.value = message
	notice.value = null
	items.value = [...items.value, { kind: 'message', role: 'user', content: message }]
	sending.value = true
	const sentAt = serverNow()
	try {
		let out: TurnReply
		try {
			out = await call<TurnReply>('shop.agent.chat.send', {
				message,
				session: sessionId.value,
			})
		} catch (exception) {
			if (isTimeout(exception)) {
				// Never resend: the turn may still be running and committing proposals.
				await recover(TIMEOUT_COPY, sentAt)
			} else {
				notice.value = { tone: 'error', text: readable(exception), action: 'retry' }
			}
			return
		}
		// Outside the try above, so a fault in showing the answer is never reported as a timeout.
		if (out?.ready === false) {
			// The assistant stopped being ready (key removed, switched off): show why.
			status.setData({ ...(status.data || {}), ready: false, reason: out.reason })
			return
		}
		if (out?.limited && !out.reply) {
			notice.value = {
				tone: 'info',
				text: out.message || "Today's assistant limit is reached. Try again tomorrow.",
			}
			if (out.conversation) sessionId.value = out.conversation
			return
		}
		addTurn(out)
	} finally {
		sending.value = false
		sessions.reload()
	}
}

/** Shows a turn's reply and the changes it proposed. */
function addTurn(out: TurnReply) {
	if (out.conversation) sessionId.value = out.conversation
	if (out.reply)
		items.value = [...items.value, { kind: 'message', role: 'assistant', content: out.reply }]
	const proposed = out.actions || []
	if (!proposed.length) return
	trackDeadlines(proposed)
	const known = new Set(actions.value.map((action) => action.name))
	actions.value = [...actions.value, ...proposed.filter((action) => !known.has(action.name))]
	const batches = [...new Set(proposed.map((action) => action.batch))]
	items.value = [...items.value, ...batches.map((batch) => ({ kind: 'batch' as const, batch }))]
}

/**
 * After a timeout: load what the server has, then say so with `copy` unless the load failed.
 *
 * `sentAt`: when a first message was sent, by the server's clock. Such a message always starts a new
 * conversation, so the one it started is the newest that began at or after it.
 */
async function recover(copy: string, sentAt?: number | null) {
	let conversation = sessionId.value
	if (!conversation && sentAt != null) {
		try {
			const list = await call<AgentSession[]>('shop.agent.chat.list_sessions')
			conversation = startedSince(list, sentAt)
		} catch {
			conversation = null
		}
	}
	// A failed load leaves its own error, which says more than the timeout copy would.
	if (conversation && !(await load(conversation))) return
	notice.value = { tone: 'info', text: copy, action: 'refresh' }
}

function retry() {
	if (!lastMessage.value) return
	// Drop the failed message so Retry does not show it twice.
	const last = items.value[items.value.length - 1]
	if (last?.kind === 'message' && last.role === 'user' && last.content === lastMessage.value) {
		items.value = items.value.slice(0, -1)
	}
	send(lastMessage.value)
}

// ---------------------------------------------------------------------------
// Decisions

async function decide(action: AgentAction, kind: 'approve' | 'reject') {
	await decideIn(action.batch, { kind, action: action.name }, () =>
		call<Outcome & TurnReply>(`shop.agent.chat.${kind}`, { action: action.name }),
	)
}

async function approveAll(batch: string) {
	await decideIn(batch, { kind: 'all' }, () =>
		call<{ outcomes: Outcome[] } & TurnReply>('shop.agent.chat.approve_all', { batch }),
	)
}

async function decideIn(
	batch: string,
	decision: Decision,
	request: () => Promise<TurnReply & { outcomes?: Outcome[]; action?: string }>,
) {
	if (deciding.value[batch] || sending.value || loadingSession.value) return
	notice.value = null
	deciding.value = { ...deciding.value, [batch]: decision }
	try {
		let out: TurnReply & { outcomes?: Outcome[]; action?: string }
		try {
			out = await request()
		} catch (exception) {
			if (isTimeout(exception)) {
				// The decision and its follow-up turn may still be running: read, never repeat.
				await recover(DECISION_TIMEOUT_COPY)
			} else {
				notice.value = { tone: 'error', text: readable(exception) }
			}
			return
		}
		// Outside the try above, so a fault in showing the outcome is never reported as a timeout.
		const outcomes = out.outcomes || (out.action ? [out as unknown as Outcome] : [])
		if (!outcomes.length) {
			// Approve all found nothing left to run (decided elsewhere): show what the server has.
			if (sessionId.value) await load(sessionId.value)
			return
		}
		applyOutcomes(outcomes)
		followUp(
			out,
			outcomes.some((outcome) => outcome.status === 'Done'),
		)
		focusOutcome(outcomes)
	} finally {
		const { [batch]: _done, ...rest } = deciding.value
		deciding.value = rest
	}
}

/** Focus the card the person acted on, or the one where Approve all stopped. */
function focusOutcome(outcomes: Outcome[]) {
	const target =
		outcomes.find((outcome) => outcome.status === 'Failed') || outcomes[outcomes.length - 1]
	cards.get(target.action)?.focusStatus()
}

function applyOutcomes(outcomes: Outcome[]) {
	const byName = new Map(outcomes.map((outcome) => [outcome.action, outcome]))
	actions.value = actions.value.map((action) => {
		const outcome = byName.get(action.name)
		if (!outcome) return action
		return { ...action, status: outcome.status, result: outcome.result, error: outcome.error }
	})
}

/** The assistant's turn after a decided batch, when the server ran one.
 *
 * `applied`: at least one change in this decision is Done. Only then is the limit copy, which says
 * the change was applied, true; otherwise the server's own limit message is shown.
 */
function followUp(out: TurnReply, applied: boolean) {
	if (out.ready === false) {
		notice.value = {
			tone: 'info',
			text: `Your decision is saved, but the assistant can't reply: ${notReadyCopy(out.reason).title}.`,
		}
		return
	}
	if (out.reply) {
		addTurn(out)
		return
	}
	if (out.limited) {
		notice.value = {
			tone: 'info',
			text: applied || !out.message ? LIMIT_COPY : out.message,
		}
	} else if (out.message) {
		notice.value = { tone: 'info', text: out.message }
	}
}

// ---------------------------------------------------------------------------
// Conversations

function newChat() {
	if (busy.value) return
	sessionId.value = null
	items.value = []
	actions.value = []
	notice.value = null
	lastMessage.value = ''
}

async function openSession(name: string) {
	if (busy.value) return
	newChat()
	await load(name)
}

async function refresh() {
	if (!sessionId.value || busy.value) return
	notice.value = null
	await load(sessionId.value)
}

/** Shows a stored conversation; false (with its error shown) when it could not be read. */
async function load(name: string): Promise<boolean> {
	loadingSession.value = true
	try {
		let data: SessionData
		try {
			data = await call<SessionData>('shop.agent.chat.get_session', { session: name })
		} catch (exception) {
			notice.value = { tone: 'error', text: readable(exception) }
			return false
		}
		sessionId.value = data.conversation
		actions.value = data.actions || []
		trackDeadlines(actions.value)
		items.value = timeline(data.messages || [], actions.value)
		return true
	} finally {
		loadingSession.value = false
	}
}

/**
 * Messages in order, each batch of changes placed after the reply that proposed it.
 *
 * Batches keep the server's order. One without a `proposed_at` cannot be placed by time, so it goes
 * out with the next timed batch behind it (or at the end), and never holds back a later batch.
 */
function timeline(messages: SessionData['messages'], all: AgentAction[]): Item[] {
	const queue: { batch: string; last: string }[] = []
	for (const action of all) {
		const found = queue.find((entry) => entry.batch === action.batch)
		const at = action.proposed_at || ''
		if (!found) queue.push({ batch: action.batch, last: at })
		else if (at > found.last) found.last = at
	}
	const out: Item[] = []
	for (const message of messages) {
		out.push({ kind: 'message', role: message.role, content: message.content })
		if (message.role !== 'assistant' || !message.timestamp) continue
		const stamp = message.timestamp
		// Place every batch up to and including the last timed one this reply covers.
		let upTo = -1
		for (let index = 0; index < queue.length; index++) {
			const at = queue[index].last
			if (!at) continue
			if (at <= stamp) upTo = index
			else break
		}
		for (const { batch } of queue.splice(0, upTo + 1)) out.push({ kind: 'batch', batch })
	}
	return [...out, ...queue.map(({ batch }) => ({ kind: 'batch' as const, batch }))]
}

watch([items, actions, busy, notice], () => nextTick(scrollToEnd), { deep: true })

function scrollToEnd() {
	const element = scroller.value
	if (element) element.scrollTop = element.scrollHeight
}
</script>
