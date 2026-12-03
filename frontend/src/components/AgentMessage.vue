<template>
	<div v-if="role === 'user'" class="flex justify-end">
		<div
			class="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-md bg-surface-gray-3 px-4 py-2.5 text-base leading-7 text-ink-gray-9"
			v-text="content"
		/>
	</div>
	<div
		v-else-if="content"
		class="whitespace-pre-wrap break-words text-base leading-7 text-ink-gray-8"
		data-shop="agent-reply"
	>
		<template v-for="(part, index) in parts" :key="index">
			<strong v-if="part.kind === 'strong'" class="font-semibold text-ink-gray-9">{{
				part.text
			}}</strong>
			<code
				v-else-if="part.kind === 'code'"
				class="rounded bg-surface-gray-2 px-1 py-0.5 font-mono text-sm"
				>{{ part.text }}</code
			>
			<template v-else>{{ part.text }}</template>
		</template>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

import { segments } from '@/utils/assistant'

const props = defineProps<{
	role: string
	content?: string | null
}>()

// Rendered as text nodes, never v-html: the reply can quote record data.
const parts = computed(() => segments(props.content || ''))
</script>
