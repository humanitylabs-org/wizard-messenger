"""Faster updates: keep rebuildable caches out of backups (issue 563, switch `lean-backups`).

Before every update the App Manager's Runtipi backs Messenger's data up, and the last pass of that copy runs while
every Messenger container is stopped. Its time grows with the number of files, and most of Messenger's files are
copies that can be made again: Messenger's own media cache (full, view and thumbnail copies of photos and videos it
fetched from Synapse or Blossom, capped and evicted by Messenger itself) and Synapse's generated thumbnails (Synapse
makes a missing one again the next time it is asked for it).

A folder that holds a regular file named `.wizard-no-backup` is left out of the app's backups by the App Manager
(wizard-app-manager `NO_BACKUP_MARKER`, backup-archive.ts). With the switch on Messenger puts that file in those
folders; off, it takes it away again and backups are exactly as before. A backup without the caches restores fine:
Messenger fetches a photo again the first time it is shown, Synapse makes its thumbnail again.
"""
import json
import os
from pathlib import Path

SWITCH = 'lean-backups'
MARKER = '.wizard-no-backup'
NOTE = ('This folder holds copies Messenger or Synapse can make again. With Messenger\'s "Faster updates" switch on, '
        'your Wizard leaves it out of backups so updates stop Messenger for a shorter time.\n')
# Relative to Messenger's data folder (MESSENGER_DATA, the app's data/).
FOLDERS = ('unified/media-cache', 'matrix/media/local_thumbnails')


def switch_on(root):
    """The owner's `lean-backups` switch as stored by switches.SwitchStore (off when unreadable)."""
    try:
        values = json.loads((Path(root) / 'switches.json').read_text()).get('switches')
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(values, dict) and values.get(SWITCH) is True


def marked(root):
    """The cache folders that carry the marker now."""
    return [f for f in FOLDERS if (Path(root) / f / MARKER).is_file() and not (Path(root) / f / MARKER).is_symlink()]


def apply(root, on):
    """Put the marker in every cache folder (on) or take it out (off). Never raises: a folder that can't be written
    simply stays in the backup, as it always was."""
    for folder in FOLDERS:
        path = Path(root) / folder
        marker = path / MARKER
        try:
            if on:
                if path.is_symlink():
                    continue
                path.mkdir(mode=0o700, parents=True, exist_ok=True)
                fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, 'w') as f:
                    f.write(NOTE)
            elif marker.is_symlink() or marker.is_file():
                marker.unlink()
        except OSError:
            continue
    return marked(root)


def sync(root):
    return apply(root, switch_on(root))
