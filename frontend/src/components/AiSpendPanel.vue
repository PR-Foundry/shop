<template>
	<div class="space-y-4" data-shop="ai-spend">
		<div class="flex items-start justify-between gap-4">
			<div>
				<h3 class="text-base font-medium text-ink-gray-9">Spend</h3>
				<p class="mt-0.5 text-p-sm text-ink-gray-6">
					What the assistant has cost the shop, every user and provider.
				</p>
			</div>
			<Button
				v-if="spend || error"
				variant="ghost"
				:loading="loading"
				label="Refresh spend"
				@click="emit('refresh')"
			>
				<LucideRefreshCw class="size-4" />
			</Button>
		</div>

		<div v-if="loading && !spend" class="flex h-16 items-center">
			<LoadingIndicator class="size-4 text-ink-gray-5" />
		</div>
		<p v-else-if="error && !spend" class="text-p-sm text-ink-red-8">
			Couldn't load spend. {{ error }}
		</p>

		<div v-else-if="spend" class="grid max-w-2xl gap-6 sm:grid-cols-2">
			<div class="space-y-2" data-shop="ai-spend-today">
				<div class="text-sm text-ink-gray-5">Last 24 hours</div>
				<div class="text-lg font-semibold tabular-nums text-ink-gray-9">
					{{ formatUsd(spend.last_24h.cost_usd) }}
					<span class="text-base font-normal text-ink-gray-6">
						of {{ formatUsd(spend.cap) }} today
					</span>
				</div>
				<div
					class="h-1.5 w-full overflow-hidden rounded-full bg-surface-gray-2"
					role="progressbar"
					aria-label="Spend against the daily cap"
					:aria-valuenow="Math.round(share)"
					aria-valuemin="0"
					aria-valuemax="100"
				>
					<div
						class="h-full rounded-full"
						:class="barTone"
						:style="{ width: `${share}%` }"
					/>
				</div>
				<div class="text-sm tabular-nums text-ink-gray-6">
					{{ messages(spend.last_24h.messages) }}
					<span v-if="share >= 100" class="text-ink-red-7">· Cap reached</span>
				</div>
			</div>
			<div class="space-y-2" data-shop="ai-spend-month">
				<div class="text-sm text-ink-gray-5">This month</div>
				<div class="text-lg font-semibold tabular-nums text-ink-gray-9">
					{{ formatUsd(spend.month.cost_usd) }}
				</div>
				<div class="text-sm tabular-nums text-ink-gray-6">
					{{ messages(spend.month.messages) }}
				</div>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button, LoadingIndicator } from 'frappe-ui'

import LucideRefreshCw from '~icons/lucide/refresh-cw'

import { type AiSpend, capShare, formatUsd } from '@/utils/aiSettings'

const props = defineProps<{ spend?: AiSpend | null; loading?: boolean; error?: string | null }>()

const emit = defineEmits<{ refresh: [] }>()

const share = computed(() => (props.spend ? capShare(props.spend) : 0))

const barTone = computed(() => {
	if (share.value >= 100) return 'bg-surface-red-5'
	if (share.value >= 80) return 'bg-surface-amber-5'
	return 'bg-surface-gray-7'
})

function messages(count: number) {
	const n = Number(count) || 0
	return `${n} ${n === 1 ? 'message' : 'messages'}`
}
</script>
