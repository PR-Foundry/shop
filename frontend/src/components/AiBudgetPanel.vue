<template>
	<div class="space-y-4" data-shop="ai-budget">
		<div>
			<h3 class="text-base font-medium text-ink-gray-9">Budget</h3>
			<p class="mt-0.5 text-p-sm text-ink-gray-6">
				A daily cap is always on. When it is reached the assistant stops until spend drops
				back under it.
			</p>
		</div>
		<div class="grid max-w-2xl gap-4 sm:grid-cols-3">
			<FormControl
				v-model.number="form.daily_cost_cap_usd"
				type="number"
				label="Daily cap (USD)"
				description="Rolling 24 hours, every provider."
				:error="capError"
				min="0.01"
				step="0.5"
				required
			/>
			<FormControl
				v-model.number="form.daily_message_limit_per_user"
				type="number"
				label="Messages per person a day"
				description="0 means no limit."
				:error="limitError"
				min="0"
				step="1"
			/>
			<FormControl
				v-model.number="form.max_response_tokens"
				type="number"
				label="Max reply length (tokens)"
				description="About ¾ of a word each."
				min="1"
				step="100"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { FormControl } from 'frappe-ui'

import { type AiForm, budgetProblem, limitProblem } from '@/utils/aiSettings'

const form = defineModel<AiForm>('form', { required: true })

const capError = computed(() => budgetProblem(form.value) || undefined)
const limitError = computed(() => limitProblem(form.value) || undefined)
</script>
