/* Shows text fields as text in lists, report views and forms.
 *
 * Frappe's formatters return these values as they are stored, and the lists put
 * them into the page as HTML. Only the angle brackets are replaced: that is
 * enough inside a cell, and it leaves values that are already escaped alone.
 * Line breaks stay, because ERPNext stores addresses with them.
 */
(function () {
	const PLAIN = ["Data", "Phone", "Read Only", "Autocomplete", "Select", "Text", "Long Text"];
	const formatters = frappe.form.formatters;
	const plain = (value) =>
		typeof value === "string"
			? value
					.replace(/</g, "&lt;")
					.replace(/>/g, "&gt;")
					.replace(/&lt;br *\/?&gt;/gi, "<br>")
			: value;

	const data = formatters.Data;
	formatters.Data = function (value, df, ...rest) {
		// A DocType's own field has a parent. Report columns don't, and scripts put links in those.
		// Frappe escapes web addresses itself.
		const text = df && df.parent && PLAIN.includes(df.fieldtype) && df.options !== "URL";
		return data.call(this, text ? plain(value) : value, df, ...rest);
	};

	const small_text = formatters.SmallText;
	formatters.SmallText = function (value, ...rest) {
		return small_text.call(this, plain(value), ...rest);
	};
})();
