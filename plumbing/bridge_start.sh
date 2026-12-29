# Sourced by every bridge's start command (runtipi/docker-compose.yml) right before the bridge itself (issue 967).
# connector_setup.py and unified_setup.py put a copy next to each bridge's data.
#
# After Disconnect, Messenger (disconnect.py) leaves the file `disconnected` here. The bridge is then stopped, Docker starts
# this container again, and the bridge begins with an empty database: no chats, contacts or sign-in of the old account.
# Its settings and keys (config.yaml, configured, Telegram's application.json) stay.
if [ -f /data/disconnected ]; then
  rm -rf /data/*.db /data/*.db-* /data/*.log /data/logs /data/tmp /data/data
  rm -f /data/disconnected
fi
# The start command's `exec` keeps this shell's process id ($$), so this stops the bridge.
(
  until [ -f /data/disconnected ]; do sleep 2; done
  kill -TERM $$
  sleep 10
  kill -KILL $$
) &
