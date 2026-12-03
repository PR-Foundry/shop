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
			<p class="mt-2 text-base leading-6 text-ink-gray-6">{{ text }}</p>
			<Button
				v-if="showSettings"
				class="mt-5"
				variant="solid"
				:route="{ name: 'Settings', hash: '#ai-assistant' }"
				data-shop="agent-settings-link"
			>
				<template #suffix><LucideArrowRight class="size-4" /></template>
				Open AI assistant settings
			</Button>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button } from 'frappe-ui'

import LucideArrowRight from '~icons/lucide/arrow-right'
import LucideSparkles from '~icons/lucide/sparkles'

import { ASK_A_MANAGER, notReadyCopy } from '@/utils/assistant'

const props = defineProps<{ reason?: string | null; canConfigure?: boolean }>()

const copy = computed(() => notReadyCopy(props.reason))

// The key and the on switch live in the shop's own Settings → AI assistant, open to whoever
// can_configure (agent_commerce's settings gate); anyone else is sent to a shop manager instead.
const fixedInSettings = computed(() => !!props.reason && Object.hasOwn(ASK_A_MANAGER, props.reason))
const showSettings = computed(() => fixedInSettings.value && props.canConfigure)

const text = computed(() =>
	fixedInSettings.value && !props.canConfigure
		? ASK_A_MANAGER[props.reason as string]
		: copy.value.text,
)
</script>
