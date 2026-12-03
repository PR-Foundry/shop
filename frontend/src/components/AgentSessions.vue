<template>
	<Dropdown :options="options" placement="right">
		<Button data-shop="agent-history">
			<template #prefix><LucideHistory class="size-4" /></template>
			History
		</Button>
	</Dropdown>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button, Dropdown } from 'frappe-ui'

import LucideHistory from '~icons/lucide/history'

export interface AgentSession {
	name: string
	preview?: string | null
	started_at?: string | null
}

const props = defineProps<{ sessions: AgentSession[]; current?: string | null }>()

const emit = defineEmits<{ select: [name: string] }>()

const options = computed(() => {
	if (!props.sessions.length)
		return [{ label: 'No chats yet', onClick: () => {}, disabled: true }]
	return props.sessions.map((chat) => ({
		label: `${shorten(chat.preview || 'Untitled chat')} · ${when(chat.started_at)}`,
		onClick: () => emit('select', chat.name),
		active: chat.name === props.current,
	}))
})

function shorten(title: string) {
	return title.length > 44 ? `${title.slice(0, 43).trimEnd()}…` : title
}

function when(started?: string | null) {
	if (!started) return ''
	const date = new Date(started.replace(' ', 'T'))
	if (Number.isNaN(date.getTime())) return ''
	const sameDay = date.toDateString() === new Date().toDateString()
	return sameDay
		? date.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
		: date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
}
</script>
