import frappe


@frappe.whitelist()
def get_agent_status() -> dict:
	"""Whether the assistant is installed and ready, and why not when it is not.

	``can_configure`` says whether the caller may open Support Bot Settings, so the page links
	there only for a System Manager.
	"""
	from shop.api import only_managers

	only_managers()
	can_configure = "System Manager" in frappe.get_roles()
	if "agent_commerce" not in frappe.get_installed_apps():
		return {"installed": False, "ready": False, "reason": "not_installed", "can_configure": can_configure}
	status = frappe.get_attr("agent_commerce.api.status")()
	return {"installed": True, **status, "can_configure": can_configure}
