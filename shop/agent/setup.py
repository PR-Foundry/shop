import frappe
from frappe.utils import now_datetime

# Shop's own pages let a System Manager in; the assistant itself is for Shop Managers only.
NOT_STORE_MANAGER = "not_store_manager"


@frappe.whitelist()
def get_agent_status() -> dict:
	"""Whether the assistant is installed and ready, and why not when it is not.

	``can_configure`` says whether the caller may change the shop's AI settings (Settings →
	AI assistant), by agent_commerce's own ``can_manage_settings``: the page shows the section
	and the "add a key" link only then. It is False when agent_commerce is absent, as there is
	nothing to configure. ``server_time`` is the server's clock, so the page can tell which
	conversation a timed-out first message started without trusting its own clock.
	"""
	from shop.api import only_managers

	only_managers()
	base = {"can_configure": False, "server_time": str(now_datetime())}
	if "agent_commerce" not in frappe.get_installed_apps():
		return {"installed": False, "ready": False, "reason": "not_installed", **base}
	try:
		can_manage = frappe.get_attr("agent_commerce.desk_permission.can_manage_settings")
	except ImportError, AttributeError:
		# An agent_commerce older than its settings gate: say "can't configure" and still answer
		# with the reason, rather than fail the whole status call.
		can_manage = None
	base["can_configure"] = bool(can_manage and can_manage())
	log = getattr(frappe.local, "message_log", None)
	mark = len(log) if isinstance(log, list) else None
	try:
		status = frappe.get_attr("agent_commerce.api.status")()
	except frappe.PermissionError:
		# A System Manager without Shop Manager passes Shop's check but not the assistant's.
		if mark is not None:
			del log[mark:]  # the refusal is the answer here, not an error for the page to show
		return {"installed": True, "ready": False, "reason": NOT_STORE_MANAGER, **base}
	return {"installed": True, **status, **base}
