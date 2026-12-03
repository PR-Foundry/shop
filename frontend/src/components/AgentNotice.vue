<template>
	<div
		class="rounded-lg border p-4"
		:class="
			notice.tone === 'error'
				? 'border-outline-red-1 bg-surface-red-1'
				: 'border-outline-gray-2 bg-surface-gray-1'
		"
		role="status"
		aria-live="polite"
		data-shop="agent-notice"
		:data-tone="notice.tone"
	>
		<div v-if="notice.tone === 'error'" class="text-base font-medium text-ink-red-6">
			The assistant stopped
		</div>
		<p
			class="whitespace-pre-wrap break-words text-p-sm"
			:class="notice.tone === 'error' ? 'mt-1 text-ink-gray-7' : 'text-ink-gray-8'"
			v-text="notice.text"
		/>
		<Button
			v-if="notice.action === 'retry' && canRetry"
			class="mt-3"
			:disabled="busy"
			@click="emit('retry')"
		>
			Retry
		</Button>
		<Button
			v-else-if="notice.action === 'refresh' && canRefresh"
			class="mt-3"
			:disabled="busy"
			:loading="refreshing"
			data-shop="agent-check-again"
			@click="emit('refresh')"
		>
			Check again
		</Button>
	</div>
</template>

<script setup lang="ts">
import { Button } from 'frappe-ui'

export interface Notice {
	tone: 'info' | 'error'
	text: string
	/** retry resends a failed message; refresh re-reads the conversation after a timeout. */
	action?: 'retry' | 'refresh'
}

defineProps<{
	notice: Notice
	canRetry?: boolean
	canRefresh?: boolean
	busy?: boolean
	refreshing?: boolean
}>()

const emit = defineEmits<{ retry: []; refresh: [] }>()
</script>
