<template>
	<div>
		<div v-if="themes.loading" class="text-p-sm text-ink-gray-5">Loading themes...</div>
		<div v-else class="grid gap-3 sm:grid-cols-2">
			<div
				v-for="theme in rows"
				:key="theme.group"
				class="overflow-hidden rounded-lg border"
				:class="theme.active ? 'border-outline-gray-4' : 'border-outline-gray-1'"
			>
				<img
					v-if="theme.preview"
					:src="theme.preview"
					:alt="theme.title"
					class="h-36 w-full border-b border-outline-gray-1 object-cover object-top"
				/>
				<div v-else class="flex h-36 items-center justify-center bg-surface-gray-2">
					<LucideLayoutTemplate class="size-5 text-ink-gray-4" />
				</div>
				<div class="flex items-start justify-between gap-3 p-3">
					<div class="min-w-0">
						<div class="flex items-center gap-2">
							<span class="text-base font-medium text-ink-gray-8">{{ theme.title }}</span>
							<Badge v-if="theme.active" theme="green" variant="subtle" label="Active" />
						</div>
						<p v-if="theme.description" class="mt-0.5 text-p-sm text-ink-gray-6">
							{{ theme.description }}
						</p>
					</div>
					<Button
						v-if="!theme.active"
						:loading="applying === theme.group"
						@click="confirm(theme)"
					>
						Apply
					</Button>
				</div>
			</div>
		</div>

		<div v-if="skipped.length" class="mt-4 rounded-lg border border-outline-gray-1 p-3">
			<p class="text-base font-medium text-ink-gray-8">Pages not published</p>
			<p class="mt-0.5 text-p-sm text-ink-gray-6">
				Your site already serves these addresses, so Shop left them alone.
			</p>
			<ul class="mt-2 divide-y divide-outline-gray-1">
				<li v-for="page in skipped" :key="page.route" class="flex items-center justify-between gap-3 py-2">
					<span class="min-w-0 text-p-sm text-ink-gray-7">
						<span class="font-medium">/{{ page.route }}</span> {{ page.reason }}
					</span>
					<Button @click="askPublish(page)">Publish anyway</Button>
				</li>
			</ul>
		</div>

		<Dialog v-model="showConfirm" :options="confirmOptions" />
		<Dialog v-model="showForce" :options="forceOptions" />
	</div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Badge, Dialog, call, createResource, toast } from 'frappe-ui'

import LucideLayoutTemplate from '~icons/lucide/layout-template'

interface Theme {
	group: string
	title: string
	description?: string
	preview?: string
	active: boolean
}

interface SkippedPage {
	route: string
	reason: string
}

const emit = defineEmits<{ applied: [] }>()

const applying = ref('')
const showConfirm = ref(false)
const pending = ref<Theme | null>(null)

const themes = createResource({ url: 'shop.themes.list_themes', auto: true })
const skippedResource = createResource({ url: 'shop.themes.list_skipped_pages', auto: true })
const skipped = computed<SkippedPage[]>(() => skippedResource.data || [])
const showForce = ref(false)
const pendingPage = ref<SkippedPage | null>(null)
const forceOptions = computed(() => ({
	title: `Publish /${pendingPage.value?.route || ''} anyway`,
	message:
		'Your site already serves this address. Publishing puts the Shop page there as well, and Shop may then answer instead of the existing page.',
	size: 'sm',
	actions: [{ label: 'Publish anyway', variant: 'solid', theme: 'red', onClick: publishAnyway }],
}))

function askPublish(page: SkippedPage) {
	pendingPage.value = page
	showForce.value = true
}

async function publishAnyway() {
	const page = pendingPage.value
	if (!page) return
	showForce.value = false
	try {
		await call('shop.themes.publish_skipped_page', { route: page.route })
		toast.success(`/${page.route} is now published`)
		skippedResource.reload()
		emit('applied')
	} catch (error) {
		const messages = (error as { messages?: string[] }).messages
		toast.error(messages?.[0] || 'Could not publish the page')
	}
}

const rows = computed<Theme[]>(() => themes.data || [])

const confirmOptions = computed(() => ({
	title: `Switch to ${pending.value?.title || ''}`,
	message:
		'Your storefront pages will be rebuilt from this theme. Pages you edited in Builder are kept and restored if you switch back.',
	size: 'sm',
	actions: [{ label: 'Switch theme', variant: 'solid', onClick: apply }],
}))

function confirm(theme: Theme) {
	pending.value = theme
	showConfirm.value = true
}

async function apply() {
	const theme = pending.value
	if (!theme) return
	showConfirm.value = false
	applying.value = theme.group
	try {
		await call('shop.themes.apply_theme', { group: theme.group })
		toast.success(`${theme.title} is live on your storefront`)
		themes.reload()
		skippedResource.reload()
		emit('applied')
	} catch (error) {
		const messages = (error as { messages?: string[] }).messages
		toast.error(messages?.[0] || 'Could not switch the theme')
	} finally {
		applying.value = ''
	}
}
</script>
