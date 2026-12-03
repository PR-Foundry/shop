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
									data-shop="agent-approve-all"
									@click="approveAll(item.batch)"
								>
									Approve all
								</Button>
							</div>
							<ActionCard
								v-for="action in batchActions(item.batch)"
								:key="action.name"
								:action="action"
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
import { computed, nextTick, ref, watch } from 'vue'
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
	TIMEOUT_COPY,
	isTimeout,
	notReadyCopy,
	readable,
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

const status = createResource({ url: 'shop.agent.setup.get_agent_status', auto: true })
const sessions = createResource({ url: 'shop.agent.chat.list_sessions', auto: true })

const ready = computed(() => Boolean(status.data?.ready))

const sessionId = ref<string | null>(null)
const items = ref<Item[]>([])
const actions = ref<AgentAction[]>([])
const deciding = ref<Record<string, Decision>>({})
const notice = ref<Notice | null>(null)
const sending = ref(false)
const loadingSession = ref(false)
const lastMessage = ref('')
const scroller = ref<HTMLElement | null>(null)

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

const batchActions = (batch: string) => actions.value.filter((action) => action.batch === batch)
const proposedIn = (batch: string) =>
	batchActions(batch).filter((action) => action.status === 'Proposed').length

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
	try {
		const out = await call<TurnReply>('shop.agent.chat.send', {
			message,
			session: sessionId.value,
		})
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
	} catch (exception) {
		if (isTimeout(exception)) {
			// Never resend: the turn may still be running and committing proposals.
			await recover(message)
		} else {
			notice.value = { tone: 'error', text: readable(exception), action: 'retry' }
		}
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
	const known = new Set(actions.value.map((action) => action.name))
	actions.value = [...actions.value, ...proposed.filter((action) => !known.has(action.name))]
	const batches = [...new Set(proposed.map((action) => action.batch))]
	items.value = [...items.value, ...batches.map((batch) => ({ kind: 'batch' as const, batch }))]
}

/** After a timeout: load what the server has, and say the answer took too long. */
async function recover(message?: string) {
	let conversation = sessionId.value
	if (!conversation && message) {
		// A first message has no conversation id yet: find the chat it started.
		try {
			const list = await call<AgentSession[]>('shop.agent.chat.list_sessions')
			conversation =
				list?.find((chat) => chat.preview === message.slice(0, 80))?.name || null
		} catch {
			conversation = null
		}
	}
	if (conversation) await load(conversation)
	notice.value = { tone: 'info', text: TIMEOUT_COPY, action: 'refresh' }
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
		const out = await request()
		const outcomes = out.outcomes || (out.action ? [out as unknown as Outcome] : [])
		applyOutcomes(outcomes)
		followUp(out, decision.kind !== 'reject')
	} catch (exception) {
		if (isTimeout(exception)) {
			// The decision and its follow-up turn may still be running: read, never repeat.
			await recover()
		} else {
			notice.value = { tone: 'error', text: readable(exception) }
		}
	} finally {
		const { [batch]: _done, ...rest } = deciding.value
		deciding.value = rest
	}
}

function applyOutcomes(outcomes: Outcome[]) {
	const byName = new Map(outcomes.map((outcome) => [outcome.action, outcome]))
	actions.value = actions.value.map((action) => {
		const outcome = byName.get(action.name)
		if (!outcome) return action
		return { ...action, status: outcome.status, result: outcome.result, error: outcome.error }
	})
}

/** The assistant's turn after a decided batch, when the server ran one. `applied`: an approval. */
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
		// The brief's copy says the change was applied, which is untrue after a rejection.
		notice.value = { tone: 'info', text: applied ? LIMIT_COPY : out.message || LIMIT_COPY }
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

async function load(name: string) {
	loadingSession.value = true
	try {
		const data = await call<SessionData>('shop.agent.chat.get_session', { session: name })
		sessionId.value = data.conversation
		actions.value = data.actions || []
		items.value = timeline(data.messages || [], actions.value)
	} catch (exception) {
		notice.value = { tone: 'error', text: readable(exception) }
	} finally {
		loadingSession.value = false
	}
}

/** Messages in order, each batch of changes placed after the reply that proposed it. */
function timeline(messages: SessionData['messages'], all: AgentAction[]): Item[] {
	const batches: { batch: string; last: string }[] = []
	for (const action of all) {
		const found = batches.find((entry) => entry.batch === action.batch)
		const at = action.proposed_at || ''
		if (!found) batches.push({ batch: action.batch, last: at })
		else if (at > found.last) found.last = at
	}
	const out: Item[] = []
	for (const message of messages) {
		out.push({ kind: 'message', role: message.role, content: message.content })
		if (message.role !== 'assistant' || !message.timestamp) continue
		while (batches.length && batches[0].last && batches[0].last <= message.timestamp) {
			out.push({ kind: 'batch', batch: batches.shift()!.batch })
		}
	}
	return [...out, ...batches.map(({ batch }) => ({ kind: 'batch' as const, batch }))]
}

watch([items, actions, busy, notice], () => nextTick(scrollToEnd), { deep: true })

function scrollToEnd() {
	const element = scroller.value
	if (element) element.scrollTop = element.scrollHeight
}
</script>
