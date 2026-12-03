<template>
	<div
		class="rounded-lg border bg-surface-white p-4"
		:class="action.status === 'Proposed' ? 'border-outline-gray-3' : 'border-outline-gray-2'"
		data-shop="agent-action"
		:data-status="action.status"
	>
		<div class="flex items-start justify-between gap-3">
			<h3 class="text-base font-medium leading-6 text-ink-gray-9">{{ action.title }}</h3>
			<Badge class="shrink-0" variant="subtle" :theme="badge.theme">{{ badge.label }}</Badge>
		</div>

		<dl
			v-if="rows.length"
			class="mt-3 grid grid-cols-1 gap-x-4 sm:grid-cols-[9rem_1fr] gap-y-1.5 text-sm leading-5"
		>
			<template v-for="row in rows" :key="row.label">
				<dt class="break-words text-ink-gray-6">{{ row.label }}</dt>
				<dd class="min-w-0 break-words text-ink-gray-8" :title="row.full">
					{{ row.value }}
				</dd>
			</template>
		</dl>

		<!-- Polite live region: the decision's outcome is announced where the buttons were.
		     frappe-ui's Button uses `label` as its aria-label; the slot stays the visible text. -->
		<div aria-live="polite" data-shop="agent-action-status">
			<div v-if="action.status === 'Proposed'" class="mt-4 flex items-center gap-2">
				<Button
					variant="solid"
					:disabled="disabled"
					:loading="deciding === 'approve'"
					:label="`Approve: ${action.title}`"
					data-shop="agent-approve"
					@click="emit('approve')"
				>
					Approve
				</Button>
				<Button
					variant="subtle"
					:disabled="disabled"
					:loading="deciding === 'reject'"
					:label="`Reject: ${action.title}`"
					data-shop="agent-reject"
					@click="emit('reject')"
				>
					Reject
				</Button>
			</div>

			<div
				v-else
				ref="statusLine"
				tabindex="-1"
				class="mt-3 flex items-start gap-2 rounded text-sm leading-5 outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
				:class="statusTone"
				data-shop="agent-action-outcome"
			>
				<LucideCheck
					v-if="action.status === 'Done'"
					class="mt-0.5 size-4 shrink-0 text-ink-green-7"
				/>
				<LucideCircleAlert
					v-else-if="action.status === 'Failed'"
					class="mt-0.5 size-4 shrink-0"
				/>
				<span
					class="break-words"
					:class="{ 'whitespace-pre-wrap': action.status === 'Failed' }"
					:data-shop="action.status === 'Failed' ? 'agent-action-error' : undefined"
				>
					<span class="sr-only">{{ action.title }}, {{ badge.label }}: </span
					>{{ outcome }}
				</span>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { Badge, Button } from 'frappe-ui'

import LucideCheck from '~icons/lucide/check'
import LucideCircleAlert from '~icons/lucide/circle-alert'

import { type AgentAction, argumentRows, resultSummary } from '@/utils/assistant'

const props = defineProps<{
	action: AgentAction
	/** Another decision in this batch is running. */
	disabled?: boolean
	/** Which of this card's buttons is running, if any. */
	deciding?: 'approve' | 'reject' | null
}>()

const emit = defineEmits<{ approve: []; reject: [] }>()

const rows = computed(() => argumentRows(props.action.arguments))
const summary = computed(() => resultSummary(props.action.result))

const badges: Record<string, { label: string; theme: 'gray' | 'orange' | 'green' | 'red' }> = {
	Proposed: { label: 'Needs your approval', theme: 'orange' },
	Done: { label: 'Done', theme: 'green' },
	Failed: { label: 'Failed', theme: 'red' },
	Rejected: { label: 'Rejected', theme: 'gray' },
}

const statusLine = ref<HTMLElement | null>(null)

const outcome = computed(() => {
	if (props.action.status === 'Done') return summary.value || 'The change was made.'
	if (props.action.status === 'Failed')
		return props.action.error || 'The change could not be made.'
	if (props.action.status === 'Rejected') return 'You rejected this. Nothing was changed.'
	return ''
})

const statusTone = computed(() =>
	props.action.status === 'Failed'
		? 'text-ink-red-8'
		: props.action.status === 'Rejected'
			? 'text-ink-gray-6'
			: 'text-ink-gray-7',
)

/** Moves focus to the outcome line once the decision has rendered, without scrolling the chat. */
async function focusStatus() {
	await nextTick()
	statusLine.value?.focus({ preventScroll: true })
}

defineExpose({ focusStatus })

const badge = computed(
	() => badges[props.action.status] || { label: props.action.status, theme: 'gray' },
)
</script>
