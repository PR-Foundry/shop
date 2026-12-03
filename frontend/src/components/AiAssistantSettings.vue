<template>
	<CatalogSection
		v-if="visible || statusFailed"
		id="ai-assistant"
		ref="section"
		class="scroll-mt-6"
		title="AI assistant"
		description="The shop's own AI account, what it may spend each day, and how it speaks."
		data-shop="ai-settings"
	>
		<!-- The status read failed for a reason other than a refusal: say so, with a retry,
		rather than leaving the section silently missing. -->
		<CatalogListState
			v-if="statusFailed"
			:error="status.error"
			empty-title=""
			data-shop="ai-status-error"
			@retry="status.reload()"
		/>
		<CatalogListState
			v-else
			:loading="settings.loading && !settings.data"
			:error="settings.data ? null : settings.error"
			empty-title=""
			@retry="settings.reload()"
		/>

		<div v-if="settings.data && form" class="divide-y divide-outline-gray-1">
			<AiAccountPanel
				v-model:form="form"
				v-model:api-key="apiKey"
				v-model:fallback-api-key="fallbackApiKey"
				:saved="settings.data"
				class="pb-6 pt-2"
			/>
			<AiBudgetPanel v-model:form="form" class="py-6" />
			<AiBrandVoicePanel
				v-model:form="form"
				:tones="settings.data.tones || []"
				:store-name="storeName"
				:attempted="attempted"
				class="py-6"
			/>
			<AiSpendPanel
				:spend="spend.data"
				:loading="spend.loading"
				:error="spend.error ? serverMessage(spend.error, 'Try again.') : null"
				class="pt-6"
				@refresh="spend.reload()"
			/>
		</div>

		<template v-if="settings.data && form" #footer>
			<div class="flex flex-wrap items-center gap-x-4 gap-y-2">
				<Button
					variant="solid"
					:loading="saving"
					data-shop="ai-settings-save"
					@click="save"
				>
					Save
				</Button>
				<p
					v-if="saveError"
					class="min-w-0 flex-1 text-p-sm text-ink-red-8"
					role="alert"
					data-shop="ai-settings-error"
				>
					{{ saveError }}
				</p>
				<div
					v-else-if="notices.length"
					class="min-w-0 flex-1 space-y-1 text-p-sm text-ink-amber-7"
					role="status"
					data-shop="ai-settings-notice"
				>
					<p v-for="notice in notices" :key="notice">{{ notice }}</p>
				</div>
			</div>
		</template>
	</CatalogSection>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Button, createResource, toast } from 'frappe-ui'

import AiAccountPanel from '@/components/AiAccountPanel.vue'
import AiBrandVoicePanel from '@/components/AiBrandVoicePanel.vue'
import AiBudgetPanel from '@/components/AiBudgetPanel.vue'
import AiSpendPanel from '@/components/AiSpendPanel.vue'
import CatalogListState from '@/components/CatalogListState.vue'
import CatalogSection from '@/components/CatalogSection.vue'
import {
	type AiForm,
	type AiSettings,
	formFrom,
	formProblem,
	keyToSend,
	saveAiSettings,
	serverMessage,
	untouchedKey,
} from '@/utils/aiSettings'

defineProps<{ storeName?: string }>()

const route = useRoute()

const form = ref<AiForm | null>(null)
// What the user typed into the key inputs lives only here, until the save sends it.
const apiKey = ref(untouchedKey())
const fallbackApiKey = ref(untouchedKey())
const saving = ref(false)
const saveError = ref('')
// Warnings from the last successful save (a banned term in the brand voice); saved all the same.
const notices = ref<string[]>([])
const attempted = ref(false)
// A refusal (not a manager, or agent_commerce gone) hides the section rather than showing an error.
const refused = ref(false)
const section = ref<{ $el?: HTMLElement } | null>(null)

// Only someone agent_commerce lets change these settings sees the section; anyone else, or a
// site without the assistant, sees nothing here.
const status = createResource({ url: 'shop.agent.setup.get_agent_status', auto: true })

const settings = createResource({
	url: 'shop.agent.chat.get_ai_settings',
	onError(error: { status?: number; exc_type?: string }) {
		if (isRefusal(error)) refused.value = true
	},
})

const spend = createResource({ url: 'shop.agent.chat.ai_spend' })

const visible = computed(
	() => !refused.value && !!status.data?.installed && !!status.data?.can_configure,
)

const statusFailed = computed(
	() => !status.loading && !!status.error && !isRefusal(status.error as { status?: number }),
)

watch(
	visible,
	(show) => {
		if (show && !settings.data && !settings.loading) {
			settings.fetch()
			spend.fetch()
		}
	},
	{ immediate: true },
)

watch(
	() => settings.data as AiSettings | null,
	(doc) => {
		if (!doc) return
		form.value = formFrom(doc)
		apiKey.value = untouchedKey()
		fallbackApiKey.value = untouchedKey()
	},
	{ immediate: true },
)

// The Assistant page links here as /settings#ai-assistant; the section loads after the page.
watch(
	() => !!settings.data,
	async (loaded) => {
		if (!loaded || route.hash !== '#ai-assistant') return
		await nextTick()
		section.value?.$el?.scrollIntoView({ behavior: 'smooth', block: 'start' })
	},
	{ immediate: true },
)

function isRefusal(error: { status?: number; exc_type?: string } | null) {
	return error?.status === 403 || error?.exc_type === 'PermissionError'
}

async function save() {
	if (!form.value) return
	attempted.value = true
	saveError.value = ''
	notices.value = []
	const problem = formProblem(form.value)
	if (problem) {
		saveError.value = problem
		return
	}
	saving.value = true
	try {
		const { settings: saved, notices: warnings } = await saveAiSettings(
			form.value,
			keyToSend(apiKey.value),
			keyToSend(fallbackApiKey.value),
		)
		settings.setData(saved)
		notices.value = warnings
		attempted.value = false
		spend.reload()
		toast.success('AI assistant settings saved')
	} catch (error) {
		saveError.value = serverMessage(error, 'Could not save the AI assistant settings.')
	} finally {
		saving.value = false
	}
}
</script>
