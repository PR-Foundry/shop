<template>
	<div class="space-y-1.5" :data-shop="`ai-key-${name}`">
		<div class="text-base text-ink-gray-5">{{ label }}</div>

		<div
			v-if="edit.mode === 'replace'"
			ref="replaceRow"
			class="flex max-w-sm items-center gap-2"
		>
			<FormControl
				v-model="edit.value"
				type="password"
				class="min-w-0 flex-1"
				autocomplete="off"
				data-1p-ignore
				data-lpignore="true"
				data-bwignore
				:placeholder="isSet ? 'Paste the new key' : 'Paste the key'"
				:aria-label="label"
				:aria-describedby="needsKeyFor ? hintId : undefined"
				data-shop="ai-key-input"
			/>
			<Button variant="ghost" :label="`Cancel: ${label}`" @click="reset">Cancel</Button>
		</div>

		<div v-else class="flex min-h-7 flex-wrap items-center gap-x-3 gap-y-1">
			<span
				class="inline-flex items-center gap-1.5 text-base"
				:class="statusTone"
				data-shop="ai-key-status"
			>
				<LucideCircleCheck
					v-if="edit.mode === 'keep' && isSet && !needsKeyFor"
					class="size-4 shrink-0"
				/>
				<LucideCircleDashed v-else class="size-4 shrink-0" />
				{{ statusText }}
			</span>
			<template v-if="edit.mode === 'remove'">
				<Button variant="ghost" :label="`Undo: ${label}`" @click="reset">Undo</Button>
			</template>
			<template v-else>
				<Button
					ref="replaceButton"
					variant="subtle"
					:label="`${isSet ? 'Replace key' : 'Add key'}: ${label}`"
					data-shop="ai-key-replace"
					@click="replace"
				>
					{{ isSet ? 'Replace key' : 'Add key' }}
				</Button>
				<Button
					v-if="isSet"
					variant="ghost"
					theme="red"
					:label="`Remove key: ${label}`"
					data-shop="ai-key-remove"
					@click="edit = { mode: 'remove', value: '' }"
				>
					Remove key
				</Button>
			</template>
		</div>

		<p
			v-if="needsKeyFor"
			:id="hintId"
			class="text-p-sm text-ink-amber-7"
			data-shop="ai-key-hint"
		>
			Enter the API key for {{ needsKeyFor }}
		</p>
	</div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { Button, FormControl } from 'frappe-ui'

import LucideCircleCheck from '~icons/lucide/circle-check'
import LucideCircleDashed from '~icons/lucide/circle-dashed'

import { type KeyEdit, untouchedKey } from '@/utils/aiSettings'

const props = defineProps<{
	name: string
	label: string
	/** A key is stored on the server. The key itself is never sent to the page. */
	isSet: boolean
	/** The provider a new key is needed for, when the provider changed; else null. */
	needsKeyFor?: string | null
	/** The provider the stored key was saved for. */
	savedProvider?: string | null
}>()

const edit = defineModel<KeyEdit>({ required: true })

const replaceRow = ref<HTMLElement | null>(null)
const replaceButton = ref<{ $el?: Element } | null>(null)
const hintId = computed(() => `ai-key-hint-${props.name}`)

const statusText = computed(() => {
	if (edit.value.mode === 'remove') return 'The key will be removed when you save'
	// After a provider change the stored key belongs to the old vendor and will be refused.
	if (props.isSet && props.needsKeyFor) {
		return props.savedProvider
			? `Key saved for ${props.savedProvider}`
			: 'Key saved for the old provider'
	}
	return props.isSet ? 'Key saved' : 'No key'
})

const statusTone = computed(() => {
	if (edit.value.mode === 'remove') return 'text-ink-red-7'
	if (props.isSet && props.needsKeyFor) return 'text-ink-gray-6'
	return props.isSet ? 'text-ink-green-7' : 'text-ink-gray-6'
})

async function replace() {
	edit.value = { mode: 'replace', value: '' }
	await nextTick()
	replaceRow.value?.querySelector('input')?.focus()
}

/** Cancel and Undo remove the button that was focused: hand focus back to Replace. */
async function reset() {
	edit.value = untouchedKey()
	await nextTick()
	const el = replaceButton.value?.$el
	if (el instanceof HTMLElement) el.focus()
}
</script>
