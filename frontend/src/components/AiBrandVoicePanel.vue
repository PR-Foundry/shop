<template>
	<div class="space-y-4" data-shop="ai-brand-voice">
		<div>
			<h3 class="text-base font-medium text-ink-gray-9">Brand voice</h3>
			<p class="mt-0.5 text-p-sm text-ink-gray-6">
				How the assistant speaks for the shop, and the words it must not use.
			</p>
		</div>

		<div class="grid max-w-2xl gap-4 sm:grid-cols-2">
			<FormControl
				v-model="form.brand_name"
				label="Brand name"
				:placeholder="storeName || 'Your store name'"
				description="Left empty, the assistant uses your store name."
			/>
			<FormControl
				v-model="form.tone_of_voice"
				type="select"
				label="Tone"
				:options="toneOptions"
			/>
		</div>
		<FormControl
			v-model="form.tone_notes"
			type="textarea"
			:rows="3"
			label="Tone notes"
			:description="
				custom
					? 'Describe the tone in your own words.'
					: 'Optional. Added to the chosen tone.'
			"
			:error="(attempted && toneProblem(form)) || undefined"
			:required="custom"
			class="max-w-2xl"
		/>
		<div class="grid max-w-2xl gap-4 sm:grid-cols-2">
			<FormControl
				v-model="form.brand_style"
				type="textarea"
				:rows="3"
				label="Style"
				description="What the brand is and stands for."
			/>
			<FormControl
				v-model="form.personality"
				type="textarea"
				:rows="3"
				label="Personality"
				description="How it comes across: curious, calm, precise."
			/>
		</div>

		<div class="grid max-w-2xl gap-4 sm:grid-cols-2">
			<FormControl
				v-model="form.always_say"
				type="textarea"
				:rows="4"
				label="Always say"
				description="Preferred terms, one per line."
			/>
			<FormControl
				v-model="form.banned_terms"
				type="textarea"
				:rows="4"
				label="Banned terms"
				description="One term or phrase per line. Changes using them are refused."
			/>
		</div>
		<FormControl
			v-model="form.banned_term_note"
			type="textarea"
			:rows="2"
			label="Note shown when a term is blocked"
			description="Tells staff why the change was refused."
			class="max-w-2xl"
		/>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { FormControl } from 'frappe-ui'

import { type AiForm, CUSTOM_TONE, toneProblem } from '@/utils/aiSettings'

const props = defineProps<{
	tones: string[]
	storeName?: string
	/** A save was tried: show the missing tone notes, not before the user had a chance. */
	attempted?: boolean
}>()

const form = defineModel<AiForm>('form', { required: true })

const toneOptions = computed(() => props.tones.map((tone) => ({ label: tone, value: tone })))
const custom = computed(() => form.value.tone_of_voice === CUSTOM_TONE)
</script>
