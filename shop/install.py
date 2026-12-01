import os

import click

import frappe


def after_install():
	setup()
	# PR-Foundry fork patch (framework#393): the default theme is a first-install
	# decision only. Migrate must never publish pages or touch the home page.
	apply_default_theme()
	report_skipped_pages()
	warn_if_signup_disabled()


def after_migrate():
	setup()


def setup():
	create_shop_manager_role()
	sync_templates()
	sync_agent()
	warn_if_server_scripts_disabled()


def report_skipped_pages():
	"""Say, where the installer sees it, which theme pages were not published and why."""
	from shop.themes import get_skipped_pages

	for entry in get_skipped_pages():
		click.secho(
			f"Shop did not publish /{entry['route']}: {entry['reason']}. "
			"Review it under Shop Settings and publish it there if you want it.",
			fg="yellow",
		)


def warn_if_signup_disabled():
	"""PR-Foundry fork patch (framework#393): sign-up is the site's own security choice.

	Shop's guest checkout creates the Customer itself, so it never needs sign-up. Report
	the setting; never write it.
	"""
	if frappe.db.get_single_value("Website Settings", "disable_signup"):
		click.secho(
			"Sign-up is disabled on this site. Shop leaves it that way: guest checkout "
			"does not need an account.",
			fg="yellow",
		)


def sync_agent():
	from shop.agent.setup import sync

	sync()


def create_shop_manager_role():
	if frappe.db.exists("Role", "Shop Manager"):
		return
	frappe.get_doc({"doctype": "Role", "role_name": "Shop Manager", "desk_access": 1}).insert(
		ignore_permissions=True
	)


def sync_templates():
	if not os.path.exists(frappe.get_app_path("shop", "builder_templates")):
		return
	from builder.template_sync import sync_builder_templates

	from shop.themes import organize_template_folders

	sync_builder_templates(app="shop", publish=False)
	organize_template_folders()


def apply_default_theme():
	from shop.themes import ensure_default_theme

	ensure_default_theme()


def warn_if_server_scripts_disabled():
	from frappe.utils.safe_exec import is_safe_exec_enabled

	if not is_safe_exec_enabled():
		click.secho(
			"Shop storefront pages require server scripts. "
			"Run: bench set-config --global server_script_enabled 1",
			fg="yellow",
		)


def demo_data_opted_in() -> bool:
	"""PR-Foundry fork patch (framework#393): demo data is written only on explicit opt-in.

	Opt in with the env var SHOP_DEMO_DATA=1 or, inside one test run, the flag
	frappe.flags.shop_demo_data. Never a site-config key: that would outlive the run and
	write demo rows into the site on every later test run.
	"""
	return bool(os.environ.get("SHOP_DEMO_DATA") == "1" or frappe.flags.get("shop_demo_data"))


def before_tests():
	frappe.clear_cache()
	if not demo_data_opted_in():
		return
	from shop.demo import setup as setup_demo_data

	setup_demo_data()
