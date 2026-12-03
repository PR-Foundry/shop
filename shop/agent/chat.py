"""The store assistant's endpoints for the Shop page.

The conversation, the model and the confirmations live in agent_commerce; these endpoints
keep the names the page calls, check the caller manages the store, and delegate.
"""

import frappe
from frappe import _

from shop.api import only_managers

NOT_INSTALLED = "The assistant isn't installed on this site."


def delegate(function: str, **kwargs):
	"""Call ``agent_commerce.api.<function>``, or say the assistant is missing."""
	if "agent_commerce" not in frappe.get_installed_apps():
		frappe.throw(_(NOT_INSTALLED))
	return frappe.get_attr(f"agent_commerce.api.{function}")(**kwargs)


@frappe.whitelist(methods=["POST"])
def send(message: str, session: str | None = None) -> dict:
	"""Ask the store assistant to do something. Changes it proposes wait for approval."""
	only_managers()
	return delegate("send", message=message, conversation=session)


@frappe.whitelist(methods=["POST"])
def approve(action: str) -> dict:
	"""Approve one change the assistant proposed."""
	only_managers()
	return delegate("approve", action=action)


@frappe.whitelist(methods=["POST"])
def reject(action: str) -> dict:
	"""Reject one change the assistant proposed."""
	only_managers()
	return delegate("reject", action=action)


@frappe.whitelist(methods=["POST"])
def approve_all(batch: str) -> dict:
	"""Approve every change still waiting in one batch."""
	only_managers()
	return delegate("approve_all", batch=batch)


@frappe.whitelist()
def get_session(session: str) -> dict:
	"""One of the caller's assistant conversations, with its messages and actions."""
	only_managers()
	return delegate("get_conversation", conversation=session)


@frappe.whitelist()
def list_sessions() -> list[dict]:
	"""The caller's assistant conversations, newest first."""
	only_managers()
	return delegate("list_conversations")
