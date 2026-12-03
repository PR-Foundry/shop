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

		<div v-if="action.status === 'Proposed'" class="mt-4 flex items-center gap-2">
			<Button
				variant="solid"
				:disabled="disabled"
				:loading="deciding === 'approve'"
				data-shop="agent-approve"
				@click="emit('approve')"
			>
				Approve
			</Button>
			<Button
				variant="subtle"
				:disabled="disabled"
				:loading="deciding === 'reject'"
				data-shop="agent-reject"
				@click="emit('reject')"
			>
				Reject
			</Button>
		</div>

		<div
			v-else-if="action.status === 'Done'"
			class="mt-3 flex items-start gap-2 text-sm leading-5 text-ink-gray-7"
		>
			<LucideCheck class="mt-0.5 size-4 shrink-0 text-ink-green-7" />
			<span class="break-words">{{ summary || 'The change was made.' }}</span>
		</div>

		<div
			v-else-if="action.status === 'Failed'"
			class="mt-3 flex items-start gap-2 text-sm leading-5 text-ink-red-8"
			data-shop="agent-action-error"
		>
			<LucideCircleAlert class="mt-0.5 size-4 shrink-0" />
			<span class="whitespace-pre-wrap break-words">{{
				action.error || 'The change could not be made.'
			}}</span>
		</div>

		<p v-else-if="action.status === 'Rejected'" class="mt-3 text-sm leading-5 text-ink-gray-6">
			You rejected this. Nothing was changed.
		</p>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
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

const badge = computed(
	() => badges[props.action.status] || { label: props.action.status, theme: 'gray' },
)
</script>
