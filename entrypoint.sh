#!/bin/sh
# Start as root, make the data folder the app user's, then drop root for good and run the command.
set -eu
data="${VETLAYER_SITE_DATA_DIR:-/data}"
mkdir -p "$data"
chown -R 10001:10001 "$data"
chmod 700 "$data"
exec setpriv --reuid=10001 --regid=10001 --clear-groups --no-new-privs "$@"
