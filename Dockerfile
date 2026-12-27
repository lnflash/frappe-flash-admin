FROM frappe/erpnext:v15

USER frappe

# ENG-643: bake assets/admin_panel into the image. In k8s, sites/ is a PVC and
# sites/assets symlinks to this image dir, so every pod must carry the link
# itself (the after_migrate heal only writes into the short-lived migrate pod).
# The test lines fail the build if the link is missing, is a real directory,
# or does not resolve to the app's public JS.
#
# The app comes from the build's own folder, so the build needs no access to the
# repository. It must be a git checkout: bench clones the commit it is on, and
# leaves out changes that aren't committed.
COPY --chown=frappe:frappe . /tmp/admin-panel
RUN git -C /tmp/admin-panel checkout -q -B build && \
    bench get-app admin-panel --branch build file:///tmp/admin-panel && \
    bench build --apps admin_panel && \
    ln -sfn /home/frappe/frappe-bench/apps/admin_panel/admin_panel/public /home/frappe/frappe-bench/assets/admin_panel && \
    test -L /home/frappe/frappe-bench/assets/admin_panel && \
    test -f /home/frappe/frappe-bench/assets/admin_panel/js/back_to_dashboard.js

# Live updates are for signed-in users only. Fails the build if Frappe's files changed.
RUN python3 /home/frappe/frappe-bench/apps/admin_panel/docker/harden_realtime.py /home/frappe/frappe-bench/apps/frappe/realtime
