import frappe


@frappe.whitelist()
def get_agent_status() -> dict:
	"""Whether the assistant is installed and ready, and why not when it is not."""
	from shop.api import only_managers

	only_managers()
	if "agent_commerce" not in frappe.get_installed_apps():
		return {"installed": False, "ready": False, "reason": "not_installed"}
	status = frappe.get_attr("agent_commerce.api.status")()
	return {"installed": True, **status}
