<template>
	<div class="space-y-4" data-shop="ai-account">
		<div>
			<h3 class="text-base font-medium text-ink-gray-9">AI account</h3>
			<p class="mt-0.5 text-p-sm text-ink-gray-6">
				The shop pays for the assistant through its own provider account.
			</p>
		</div>

		<Switch
			v-model="form.enabled"
			label="Assistant on"
			description="Needs a model and an API key."
		/>

		<div class="grid max-w-lg gap-4 sm:grid-cols-2">
			<FormControl
				v-model="form.provider"
				type="select"
				label="Provider"
				:options="providerOptions"
			/>
			<FormControl
				v-model="form.model"
				label="Model"
				list="ai-models-main"
				autocomplete="off"
				description="Pick a listed model: the daily cap can only count those."
				data-shop="ai-model"
			/>
			<datalist id="ai-models-main">
				<option v-for="model in modelsFor(form.provider)" :key="model" :value="model" />
			</datalist>
		</div>
		<AiKeyField
			v-model="apiKey"
			name="main"
			label="API key"
			:is-set="saved.api_key_set"
			:saved-provider="saved.provider"
			:needs-key-for="keyNeededFor(saved.provider, form.provider, apiKey)"
		/>

		<div class="space-y-4 pt-2">
			<div>
				<h4 class="text-sm font-medium text-ink-gray-8">Backup model</h4>
				<p class="mt-0.5 text-p-sm text-ink-gray-6">
					Optional. Used only when the main provider has a passing fault, never once the
					daily cap is reached.
				</p>
			</div>
			<div class="grid max-w-lg gap-4 sm:grid-cols-2">
				<FormControl
					v-model="form.fallback_provider"
					type="select"
					label="Backup provider"
					:options="fallbackOptions"
				/>
				<FormControl
					v-model="form.fallback_model"
					label="Backup model"
					list="ai-models-fallback"
					autocomplete="off"
					:disabled="!form.fallback_provider"
					data-shop="ai-fallback-model"
				/>
				<datalist id="ai-models-fallback">
					<option
						v-for="model in modelsFor(form.fallback_provider)"
						:key="model"
						:value="model"
					/>
				</datalist>
			</div>
			<AiKeyField
				v-if="form.fallback_provider || saved.fallback_api_key_set"
				v-model="fallbackApiKey"
				name="fallback"
				label="Backup API key"
				:is-set="saved.fallback_api_key_set"
				:saved-provider="saved.fallback_provider"
				:needs-key-for="
					keyNeededFor(saved.fallback_provider, form.fallback_provider, fallbackApiKey)
				"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, watch } from 'vue'
import { FormControl, Switch } from 'frappe-ui'

import AiKeyField from '@/components/AiKeyField.vue'
import {
	type AiForm,
	type AiSettings,
	type KeyEdit,
	keyNeededFor,
	untouchedKey,
} from '@/utils/aiSettings'

const props = defineProps<{ saved: AiSettings }>()

const form = defineModel<AiForm>('form', { required: true })
const apiKey = defineModel<KeyEdit>('apiKey', { required: true })
const fallbackApiKey = defineModel<KeyEdit>('fallbackApiKey', { required: true })

const providerOptions = computed(() =>
	(props.saved.providers || []).map((name) => ({ label: name, value: name })),
)

// Choosing "No backup" hides the backup key field when no key is stored; a key typed into it must
// not be saved, unseen, against no provider.
watch(
	() => form.value.fallback_provider,
	(provider) => {
		if (!provider && !props.saved.fallback_api_key_set) fallbackApiKey.value = untouchedKey()
	},
)

/** Suggestions for a model field: the models priced for that provider. */
function modelsFor(provider: string): string[] {
	return (provider && props.saved.priced_models?.[provider]) || []
}

const fallbackOptions = computed(() => [
	{ label: 'No backup', value: '' },
	...providerOptions.value,
])
</script>
