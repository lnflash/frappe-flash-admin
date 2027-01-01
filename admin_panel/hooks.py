app_name = "admin_panel"
app_title = "Admin Panel"
app_publisher = "Ben Hindman"
app_description = "Tool for admin users to manage the Flash application"
app_email = "bhindman@proton.me"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "admin_panel",
# 		"logo": "/assets/admin_panel/logo.png",
# 		"title": "Admin Panel",
# 		"route": "/admin_panel",
# 		"has_permission": "admin_panel.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/admin_panel/css/admin_panel.css"
# Desk-wide: the Back-to-Dashboard button on every dashboard destination.
# Lists and reports show stored text as text, not as HTML.
app_include_js = [
	"/assets/admin_panel/js/back_to_dashboard.js",
	"/assets/admin_panel/js/plain_text_cells.js",
	"/assets/admin_panel/js/read_only.js",
]

# include js, css files in header of web template
# web_include_css = "/assets/admin_panel/css/admin_panel.css"
# web_include_js = "/assets/admin_panel/js/admin_panel.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "admin_panel/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "admin_panel/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "admin_panel.utils.jinja_methods",
# 	"filters": "admin_panel.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "admin_panel.install.before_install"
# after_install = "admin_panel.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "admin_panel.uninstall.before_uninstall"
# after_uninstall = "admin_panel.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "admin_panel.utils.before_app_install"
# after_app_install = "admin_panel.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "admin_panel.utils.before_app_uninstall"
# after_app_uninstall = "admin_panel.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "admin_panel.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# The sign-up box in the website's footer; the newsletter isn't used.
website_context = {"hide_footer_signup": 1}

override_doctype_class = {
	"Personal Data Download Request": "admin_panel.api.data_requests.DataDownloadRequest",
}

doc_events = {
	"Activity Log": {
		# Lists show the sign-in name as stored, so it must be plain text.
		"validate": "admin_panel.api.sign_in_log.plain_names",
	},
	"Account Upgrade Request": {
		# The form links to the ID document, so it must be a file path.
		"validate": "admin_panel.api.document_keys.require_file_path",
	},
	"Bank Account": {
		# The customer-removal marker never outlives a re-enable (see the handler).
		"validate": "admin_panel.api.banking.clear_removal_marker_when_enabled",
	},
	"Personal Data Deletion Request": {
		# Its emails repeat the address as typed, so it must be only an address.
		"validate": "admin_panel.api.email_safety.require_bare_address",
	},
}

# Scheduled Tasks
# ---------------
# `daily` (the ledger anchor) and two `cron` jobs (the Bridge KYC auto-upgrade
# and the asset-manifest heal) are enabled. These fire ONLY when a
# scheduler worker is running (`bench schedule` / the scheduler container) and
# the site's scheduler is not paused — without one no job runs and nothing
# warns about it.

scheduler_events = {
	"daily": [
		# Publish the compliance ledger's chain head to the ops Discord webhook
		# (site_config `ops_discord_webhook_url`); no-op when unset.
		"admin_panel.api.compliance_audit.post_daily_anchor",
	],
	"cron": {
		# Bridge KYC → Level 2 auto-upgrade. A no-op until "Auto-Upgrade Bridge
		# KYC to Level 2" is switched on in ID Verification Settings.
		"*/15 * * * *": [
			"admin_panel.api.bridge_kyc_upgrade.run_auto_upgrade",
		],
		# Deletes frappe's shared asset-manifest cache when an old-image
		# process re-cached it during a deploy (unstyled pages, 404ing CSS/JS).
		# A no-op whenever the cached manifest is this image's own.
		"* * * * *": [
			"admin_panel.admin_panel.setup.heal_stale_assets_manifest",
		],
	},
}

# scheduler_events = {
# 	"all": [
# 		"admin_panel.tasks.all"
# 	],
# 	"daily": [
# 		"admin_panel.tasks.daily"
# 	],
# 	"hourly": [
# 		"admin_panel.tasks.hourly"
# 	],
# 	"weekly": [
# 		"admin_panel.tasks.weekly"
# 	],
# 	"monthly": [
# 		"admin_panel.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "admin_panel.install.before_tests"

# Overriding Methods
# ------------------------------

# Two-factor login: no session without a code, whichever way someone signs in.
on_login = "admin_panel.api.two_factor.require_code"
override_whitelisted_methods = {
	"frappe.www.contact.send_message": "admin_panel.api.email_safety.send_contact_message",
	"erpnext.templates.utils.send_message": "admin_panel.api.email_safety.send_contact_message",
	"frappe.email.doctype.newsletter.newsletter.subscribe": "admin_panel.api.email_safety.subscribe",
	"frappe.email.doctype.newsletter.newsletter.confirm_subscription": "admin_panel.api.email_safety.confirm_subscription",
	"frappe.templates.includes.comments.comments.add_comment": "admin_panel.api.visitor_answers.add_comment",
	"frappe.core.doctype.user.user.update_password": "admin_panel.api.two_factor.update_password",
}

# SendGrid must not rewrite links in ERP emails, password reset links above all.
make_email_body_message = "admin_panel.api.email_tracking.turn_off_tracking"

# Emails are styled with the ERP's own stylesheets only.
before_request = [
	"admin_panel.api.email_safety.install",
	"admin_panel.api.visitor_answers.install",
]
auth_hooks = ["admin_panel.api.visitor_answers.refuse_unreadable_records"]
before_job = ["admin_panel.api.email_safety.install"]
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "admin_panel.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "admin_panel.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["admin_panel.utils.before_request"]
# after_request = ["admin_panel.utils.after_request"]

# Job Events
# ----------
# before_job = ["admin_panel.utils.before_job"]
# after_job = ["admin_panel.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"admin_panel.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

after_migrate = ["admin_panel.admin_panel.setup.after_migrate"]

doctype_dashboards = {
	"Allowed Country": "admin_panel.admin_panel.doctype.allowed_country.allowed_country_dashboard",
}

fixtures = [
	{"doctype": "Workspace", "filters": [["module", "=", "Admin Panel"]]},
	{"doctype": "Client Script", "filters": [["module", "=", "Admin Panel"]]},
	{
		"doctype": "Custom Field",
		"filters": [["dt", "=", "Bank Account"], ["fieldname", "in", ["currency", "removed_by_customer"]]],
	},
	{"doctype": "Number Card", "filters": [["module", "=", "Admin Panel"]]},
	{"doctype": "Dashboard Chart", "filters": [["module", "=", "Admin Panel"]]},
]
