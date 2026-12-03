app_name = "oms"
app_title = "Oms"
app_publisher = "Sai Krishna"
app_description = "Order Management System"
app_email = "apsaikrishna4@gmail.com"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "oms",
# 		"logo": "/assets/oms/logo.png",
# 		"title": "Oms",
# 		"route": "/oms",
# 		"has_permission": "oms.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/oms/css/oms.css"
# app_include_js = "/assets/oms/js/oms.js"

# include js, css files in header of web template
# web_include_css = "/assets/oms/css/oms.css"
# web_include_js = "/assets/oms/js/oms.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "oms/public/scss/website"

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
# app_include_icons = "oms/public/icons.svg"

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
# 	"methods": "oms.utils.jinja_methods",
# 	"filters": "oms.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "oms.install.before_install"
# after_install = "oms.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "oms.uninstall.before_uninstall"
# after_uninstall = "oms.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "oms.utils.before_app_install"
# after_app_install = "oms.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "oms.utils.before_app_uninstall"
# after_app_uninstall = "oms.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "oms.build.after_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "oms.notifications.get_notification_config"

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

# Scheduled Tasks
# ---------------

scheduler_events = {
	"cron": {
		# Orders placed in the last few days, every 15 minutes.
		"*/15 * * * *": ["oms.order_sync.sync_recent"],
		# The last 30 days again, to catch status changes, at 02:30 every day.
		"30 2 * * *": ["oms.order_sync.sync_recheck"],
	},
}

# scheduler_events = {
# 	"all": [
# 		"oms.tasks.all"
# 	],
# 	"daily": [
# 		"oms.tasks.daily"
# 	],
# 	"hourly": [
# 		"oms.tasks.hourly"
# 	],
# 	"weekly": [
# 		"oms.tasks.weekly"
# 	],
# 	"monthly": [
# 		"oms.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "oms.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "oms.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "oms.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "oms.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["oms.utils.before_request"]
# after_request = ["oms.utils.after_request"]

# Job Events
# ----------
# before_job = ["oms.utils.before_job"]
# after_job = ["oms.utils.after_job"]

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
# 	"oms.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# Marketplace Request Log rows are deleted after this many days
# (changeable per site in Log Settings).
# Each seller's orders are visible only to its own users (see oms.permissions).
permission_query_conditions = {
	"Marketplace Order": "oms.permissions.order_query",
	"Marketplace Seller": "oms.permissions.seller_query",
}
has_permission = {
	"Marketplace Order": "oms.permissions.order_has_permission",
	"Marketplace Seller": "oms.permissions.seller_has_permission",
}
doc_events = {
	"User": {"on_update": "oms.permissions.clear_cache", "on_trash": "oms.permissions.clear_cache"},
}
before_migrate = ["oms.permissions.ensure_role"]
after_install = "oms.permissions.ensure_role"

default_log_clearing_doctypes = {"Marketplace Request Log": 30}

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

