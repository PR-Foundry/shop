import frappe
from frappe import _
from frappe.utils import now

HOME_ROUTE = "home"
LIVE_FOLDER = "Shop"


@frappe.whitelist()
def list_themes() -> list[dict]:
	ensure_manager()
	from builder.template_sync import get_all_group_manifests

	settings = frappe.get_cached_doc("Shop Settings")
	themes = [
		{
			"group": group,
			"title": manifest.get("title") or group.title(),
			"description": manifest.get("description"),
			"preview": manifest.get("preview") or home_preview(group),
			"order": manifest.get("order", 0),
			"pages": manifest.get("pages", []),
			"active": group == settings.active_theme,
		}
		for group, manifest in get_all_group_manifests(app="shop").items()
	]
	return sorted(themes, key=lambda theme: theme["order"])


def home_preview(group: str) -> str | None:
	return frappe.db.get_value(
		"Builder Page",
		{"is_template": 1, "template_group": group, "route": HOME_ROUTE},
		"preview",
	)


def ensure_default_theme():
	"""Apply the lowest-order theme so a fresh install has a live storefront.

	Called on first install only (PR-Foundry fork patch, framework#393) and a no-op
	once any theme is active.
	"""
	settings = frappe.get_cached_doc("Shop Settings")
	if settings.active_theme:
		return
	from builder.template_sync import get_all_group_manifests

	manifests = get_all_group_manifests(app="shop")
	if not manifests:
		return
	default_group = min(manifests, key=lambda group: manifests[group].get("order", 0))
	apply_theme(default_group)


@frappe.whitelist(methods=["POST"])
def apply_theme(group: str) -> None:
	ensure_manager()
	templates = template_pages(group)
	if not templates:
		frappe.throw(_("Theme {0} has no pages").format(group))
	settings = frappe.get_doc("Shop Settings")
	unpublish_active_theme(settings)
	tracked = {
		row.source_page: row
		for row in settings.theme_pages
		if row.template_group == group and frappe.db.exists("Builder Page", row.page)
	}
	skipped = publish_group(group, templates, tracked, settings)
	settings.active_theme = group
	settings.save(ignore_permissions=True)
	record_skips(group, skipped)
	set_home_page(settings)
	clear_render_cache()
	return skipped


def publish_group(group: str, templates: list[str], tracked: dict, settings) -> list[dict]:
	"""Publish each template page unless its route is taken. Returns the skipped entries."""
	skipped = []
	for template in templates:
		if template in tracked:
			row = tracked[template]
			owner = route_owner(row.route)
			if owner:
				skipped.append(skip_entry(frappe.get_doc("Builder Page", template), group, owner))
			else:
				republish(row.page)
		else:
			entry = clone_template(template, group, settings)
			if entry:
				skipped.append(entry)
	return skipped


@frappe.whitelist()
def list_skipped_pages() -> list[dict]:
	ensure_manager()
	return get_skipped_pages()


@frappe.whitelist(methods=["POST"])
def publish_skipped_page(route: str) -> None:
	"""PR-Foundry fork patch (framework#393): the deliberate "Publish anyway" for one skipped page.

	The admin UI asks the Shop Manager to confirm first; this is the only path that
	publishes onto a route the site already serves.
	"""
	ensure_manager()
	entries = get_skipped_pages()
	entry = next((item for item in entries if item["route"] == route), None)
	if not entry:
		frappe.throw(_("{0} is not a skipped page").format(route))
	settings = frappe.get_doc("Shop Settings")
	tracked = next(
		(
			row
			for row in settings.theme_pages
			if row.source_page == entry["template"] and frappe.db.exists("Builder Page", row.page)
		),
		None,
	)
	if tracked:
		republish(tracked.page)
	else:
		clone_template(entry["template"], entry["group"], settings, force=True)
	settings.save(ignore_permissions=True)
	set_skipped_pages([item for item in entries if item is not entry])
	set_home_page(settings)
	clear_render_cache()


def clear_render_cache():
	"""Builder resolves a page's components through the cached Builder Component doc.

	A stale entry no longer matches the block ids the pages reference, so navbars,
	footers and drawers render as empty divs. clear-website-cache does not touch it.
	"""
	frappe.clear_cache()


def template_pages(group: str) -> list[str]:
	return frappe.get_all(
		"Builder Page", filters={"is_template": 1, "template_group": group}, pluck="name"
	)


def unpublish_active_theme(settings=None):
	settings = settings or frappe.get_doc("Shop Settings")
	for row in settings.theme_pages:
		if row.template_group != settings.active_theme:
			continue
		if not frappe.db.exists("Builder Page", row.page):
			continue
		page = frappe.get_doc("Builder Page", row.page)
		if page.published:
			page.published = 0
			page.save(ignore_permissions=True)


def republish(name: str):
	page = frappe.get_doc("Builder Page", name)
	page.published = 1
	page.published_at = now()
	page.project_folder = ensure_folder(LIVE_FOLDER)
	page.save(ignore_permissions=True)


SKIPPED_FIELD = "skipped_theme_pages"


def static_prefix(route: str) -> str | None:
	"""For a dynamic route (`product/:slug`) the part before the first parameter."""
	segments = []
	for segment in (route or "").strip("/").split("/"):
		if segment.startswith(":") or "<" in segment:
			return "/".join(segments) + "/" if segments else ""
		segments.append(segment)
	return None


def to_werkzeug(route: str) -> str:
	return "/" + "/".join(
		f"<{segment[1:]}>" if segment.startswith(":") else segment for segment in route.strip("/").split("/")
	)


def route_matches(rule_route: str, route: str) -> bool:
	"""True when a route written as a rule (`from_route`, `:param` or `<param>`) serves `route`."""
	from werkzeug.routing import Map, Rule

	rule = to_werkzeug(rule_route)
	try:
		Map([Rule(rule)]).bind("").match("/" + route.strip("/"))
	except Exception:
		return False
	return True


def route_owner(route: str) -> str | None:
	"""PR-Foundry fork patch (framework#393): what already serves `route`, if anything.

	Only things the site chose count: a published Builder Page, a Web Page, a website
	route rule, or a www file from an app other than frappe core (its stock about and
	contact pages are defaults, not a choice) and Shop. Shop's own tracked pages never
	count (they are republished in place). A dynamic route is taken when anything sits
	under its static prefix (`product/` for `product/:slug`).
	"""
	import os

	route = (route or "").strip("/")
	prefix = static_prefix(route)
	own = [row.page for row in frappe.get_doc("Shop Settings").theme_pages if row.page]
	base = {"published": 1, "is_template": 0, "name": ["not in", own or [""]]}

	if prefix is not None:
		if frappe.db.exists("Builder Page", {**base, "route": ["like", prefix.replace("_", r"\_") + "%"]}):
			return "a published Builder page"
		if frappe.db.exists("Web Page", {"published": 1, "route": ["like", prefix.replace("_", r"\_") + "%"]}):
			return "a Web Page"
	else:
		if frappe.db.exists("Builder Page", {**base, "route": route}):
			return "a published Builder page"
		for existing in frappe.get_all("Builder Page", filters={**base, "route": ["like", "%:%"]}, pluck="route"):
			if route_matches(existing, route):
				return "a published Builder page"
		if frappe.db.exists("Web Page", {"route": route, "published": 1}):
			return "a Web Page"
		if frappe.db.exists("Item Group", {"route": route, "show_in_website": 1}):
			return "an Item Group"

	for rule in frappe.get_hooks("website_route_rules") or []:
		source = (rule.get("from_route") or "").strip("/")
		if source == "shop" or source.startswith("shop/"):
			continue
		if (prefix is not None and source.startswith(prefix)) or (
			prefix is None and route_matches(source, route)
		):
			return "a website route rule"

	for app in frappe.get_installed_apps():
		if app in ("shop", "frappe"):
			continue
		root = os.path.join(frappe.get_app_path(app, "www"))
		if prefix is not None:
			folder = os.path.join(root, *prefix.strip("/").split("/")) if prefix else root
			if prefix and os.path.isdir(folder) and os.listdir(folder):
				return f"a www file in {app}"
			continue
		path = os.path.join(root, *route.split("/"))
		if any(os.path.exists(path + ext) for ext in (".html", ".md", ".py")) or os.path.exists(
			os.path.join(path, "index.html")
		):
			return f"a www file in {app}"
	return None


def get_skipped_pages() -> list[dict]:
	"""Theme pages Shop did not publish because the route is taken (PR-Foundry fork patch, framework#393)."""
	import json

	# Read the Singles row directly: it is the same storage the doctype field uses, and it
	# works before a site has migrated the new field into the DocType.
	raw = frappe.db.sql(
		"select value from tabSingles where doctype = %s and field = %s", ("Shop Settings", SKIPPED_FIELD)
	)
	raw = raw[0][0] if raw else None
	try:
		return json.loads(raw) if raw else []
	except ValueError:
		return []


def set_skipped_pages(entries: list[dict]) -> None:
	import json

	frappe.db.sql(
		"delete from tabSingles where doctype = %s and field = %s", ("Shop Settings", SKIPPED_FIELD)
	)
	if entries:
		frappe.db.sql(
			"insert into tabSingles (doctype, field, value) values (%s, %s, %s)",
			("Shop Settings", SKIPPED_FIELD, json.dumps(entries)),
		)


def record_skips(group: str, skipped: list[dict]) -> None:
	"""Replace this group's skipped list with the outcome of the latest apply/refresh."""
	others = [entry for entry in get_skipped_pages() if entry.get("group") != group]
	set_skipped_pages(others + skipped)
	for entry in skipped:
		frappe.logger("shop").warning(f"Shop did not publish /{entry['route']}: {entry['reason']}.")


def skip_entry(template, group: str, owner: str) -> dict:
	return {
		"group": group,
		"template": template.name,
		"route": template.route,
		"reason": f"already served by {owner}",
	}


def clone_template(template_name: str, group: str, settings, force: bool = False):
	"""Publish a theme page. Returns a skip entry (not published) or None.

	PR-Foundry fork patch (framework#393): a route the site already serves is skipped
	unless a Shop Manager forces it with publish_skipped_page.
	"""
	template = frappe.get_doc("Builder Page", template_name)
	owner = None if force else route_owner(template.route)
	if owner:
		return skip_entry(template, group, owner)
	clone = frappe.copy_doc(template)
	clone.page_name = live_page_name(template.page_name)
	clone.is_template = 0
	clone.template_group = None
	clone.is_standard = 0
	clone.app = None
	clone.route = template.route
	clone.draft_blocks = template.blocks
	clone.published = 1
	clone.published_at = now()
	clone.project_folder = ensure_folder(LIVE_FOLDER)
	clone.insert(ignore_permissions=True)
	settings.append(
		"theme_pages",
		{
			"template_group": group,
			"source_page": template_name,
			"page": clone.name,
			"route": clone.route,
		},
	)


def live_page_name(page_name: str) -> str:
	name = f"{page_name}-live"
	if frappe.db.exists("Builder Page", name):
		name = f"{name}-{frappe.generate_hash(length=6)}"
	return name


def set_home_page(settings=None):
	"""PR-Foundry fork patch (framework#393): fill the site's home page only when the site
	has none anywhere (Builder Settings, Website Settings, any role), and only with a home
	page Shop has actually published."""
	if frappe.db.get_single_value("Builder Settings", "home_page"):
		return
	if frappe.db.get_single_value("Website Settings", "home_page"):
		return
	if frappe.db.exists("Role", {"home_page": ["is", "set"]}):
		return
	settings = settings or frappe.get_doc("Shop Settings")
	if not any(
		row.route == HOME_ROUTE
		and row.page
		and frappe.db.get_value("Builder Page", row.page, "published")
		for row in settings.theme_pages
	):
		return
	frappe.db.set_value("Builder Settings", None, "home_page", HOME_ROUTE)
	frappe.cache.delete_key("home_page")


def refresh_theme(group: str):
	"""Push updated template blocks into the live clones without unpublishing anything.

	reset + apply deletes the live pages first, which briefly serves shoppers a broken
	site. This updates each page in place and only clones pages that are new.
	"""
	ensure_manager()
	settings = frappe.get_doc("Shop Settings")
	tracked = {
		row.source_page: row
		for row in settings.theme_pages
		if row.template_group == group and frappe.db.exists("Builder Page", row.page)
	}
	skipped = []
	for template_name in template_pages(group):
		template = frappe.get_doc("Builder Page", template_name)
		if template_name in tracked:
			page = frappe.get_doc("Builder Page", tracked[template_name].page)
			page.blocks = template.blocks
			page.draft_blocks = template.blocks
			page.page_data_script = template.page_data_script
			page.body_html = template.body_html
			page.client_scripts = []
			for script in template.client_scripts:
				page.append("client_scripts", {"builder_script": script.builder_script})
			page.save(ignore_permissions=True)
		else:
			entry = clone_template(template_name, group, settings)
			if entry:
				skipped.append(entry)
	settings.save(ignore_permissions=True)
	if skipped or any(e.get("group") == group for e in get_skipped_pages()):
		record_skips(group, skipped)
	set_home_page(settings)
	clear_render_cache()


def reset_theme(group: str):
	"""Discard materialized pages for a group so the next apply re-clones from templates."""
	ensure_manager()
	settings = frappe.get_doc("Shop Settings")
	keep = []
	for row in settings.theme_pages:
		if row.template_group != group:
			keep.append(row)
		elif frappe.db.exists("Builder Page", row.page):
			frappe.delete_doc("Builder Page", row.page, ignore_permissions=True, force=True)
	settings.theme_pages = keep
	if settings.active_theme == group:
		settings.active_theme = None
	settings.save(ignore_permissions=True)


def ensure_folder(name: str) -> str:
	if not frappe.db.exists("Builder Project Folder", name):
		frappe.get_doc({"doctype": "Builder Project Folder", "folder_name": name}).insert(
			ignore_permissions=True
		)
	return name


def organize_template_folders():
	"""Group synced template pages into a folder per theme."""
	from builder.template_sync import get_all_group_manifests

	for group, manifest in get_all_group_manifests(app="shop").items():
		folder = ensure_folder(manifest.get("title") or group.title())
		frappe.db.set_value(
			"Builder Page",
			{"is_template": 1, "template_group": group},
			"project_folder",
			folder,
			update_modified=False,
		)
	settings = frappe.get_cached_doc("Shop Settings")
	clones = [row.page for row in settings.theme_pages if frappe.db.exists("Builder Page", row.page)]
	if clones:
		frappe.db.set_value(
			"Builder Page",
			{"name": ["in", clones]},
			"project_folder",
			ensure_folder(LIVE_FOLDER),
			update_modified=False,
		)


def ensure_manager():
	frappe.only_for(("Shop Manager", "System Manager"))
