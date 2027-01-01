// Flash Read Only can open every admin page and call every read endpoint.
// Action buttons stay hidden when this is the caller's only Flash role; a
// user who also holds System Manager, Accounts Manager, or Flash Admin keeps
// the write controls those roles already grant. The backend gate is the
// real protection — this only keeps the desk from offering actions that
// would 403.
(function () {
	const WRITE_ROLES = ["System Manager", "Accounts Manager", "Flash Admin"];

	frappe.flash_is_read_only_only = function () {
		if (frappe.session.user === "Administrator") {
			return false;
		}
		const roles = frappe.user_roles || [];
		if (!roles.includes("Flash Read Only")) {
			return false;
		}
		return !WRITE_ROLES.some((role) => roles.includes(role));
	};
})();
