"""Build step: live updates are for signed-in users only.

Changes two files of Frappe's live-update service in the image. Each piece of
code must be there exactly once, so a Frappe update that moves it stops the build.
"""

import sys
from pathlib import Path

DEVELOPER_EVENT = """
	// ESBUild "open in editor" on error
	socket.on("open_in_editor", async (data) => {
		await subscriber.connect();
		subscriber.publish("open_in_editor", JSON.stringify(data));
	});
"""
KNOWN_USER = """			socket.user = res.body.message.user;
"""
SIGNED_IN_ONLY = """			if (!res.body.message.user || res.body.message.user === "Guest") {
				next(new Error("Unauthorized"));
				return;
			}
"""


def replace_once(path, old, new):
	source = path.read_text()
	if source.count(old) != 1:
		sys.exit(f"{path}: expected this once, found {source.count(old)} times:\n{old}")
	path.write_text(source.replace(old, new))


def main(realtime):
	replace_once(realtime / "index.js", DEVELOPER_EVENT, "")
	replace_once(realtime / "middlewares" / "authenticate.js", KNOWN_USER, SIGNED_IN_ONLY + KNOWN_USER)


if __name__ == "__main__":
	main(Path(sys.argv[1]))
