<template>
	<div
		class="flex h-full items-center justify-center px-6 py-12"
		data-shop="agent-not-ready"
		:data-reason="reason"
	>
		<div
			class="w-full max-w-md rounded-xl border border-outline-gray-2 bg-surface-white p-6 text-center"
		>
			<div
				class="mx-auto flex size-11 items-center justify-center rounded-full bg-surface-gray-2"
			>
				<LucideSparkles class="size-5 text-ink-gray-7" />
			</div>
			<h1 class="mt-4 text-balance text-lg font-semibold text-ink-gray-9">
				{{ copy.title }}
			</h1>
			<p class="mt-2 text-base leading-6 text-ink-gray-6">{{ copy.text }}</p>
			<Button
				v-if="showSettings"
				class="mt-5"
				variant="solid"
				link="/app/support-bot-settings"
				data-shop="agent-settings-link"
			>
				<template #suffix><LucideExternalLink class="size-4" /></template>
				Open Support Bot Settings
			</Button>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button } from 'frappe-ui'

import LucideExternalLink from '~icons/lucide/external-link'
import LucideSparkles from '~icons/lucide/sparkles'

import { notReadyCopy } from '@/utils/assistant'

const props = defineProps<{ reason?: string | null; canConfigure?: boolean }>()

const copy = computed(() => notReadyCopy(props.reason))

// The key lives in Support Bot Settings, a Desk form only a System Manager can open.
const showSettings = computed(() => props.reason === 'no_key' && props.canConfigure)
</script>
