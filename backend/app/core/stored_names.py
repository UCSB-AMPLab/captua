"""Names Captua writes into stored data under the entity's old name, collection, in one place.

What the code calls a collection is what the interface calls a volume.
The values below are stored on units: in system_logs.action, in the text
of system_logs.detail, and in the volume-layout journal on disk. Rows and
journals written by earlier releases carry them, and code reads them
back, so the values must not change when the entity is renamed in the
code. The constants are named for the volume; their values keep the old
word. The names sent to Fisqua are in app.core.fisqua_contract.

Version: 0.5.0
"""

# System log actions (system_logs.action) for a volume's life, written by
# app.api.collections and app.api.projects. Stored on units and read back
# by the system log screen, whose catalogue keys are log_event_<action>.
# The values must not change with the rename.
ACTION_VOLUME_CREATED = "collection_created"
ACTION_VOLUME_PROMOTED = "collection_promoted"
ACTION_VOLUME_RENAMED = "collection_renamed"
ACTION_VOLUME_TAKEN_BACK = "collection_taken_back"
ACTION_VOLUME_DELETED = "collection_deleted"
ACTION_VOLUME_MOVED = "collection_moved"
# The summary of a move of several volumes into another project.
ACTION_VOLUMES_MOVED = "collections_moved"

# The text that opens system_logs.detail for an event about one volume,
# followed by the volume's id and a space: "collection_id=<id> ...".
# Written by app.core.recapture_turn, app.core.capture_counter and
# app.core.rebuild_volume; app.core.recapture_turn finds its turn events
# by it (a LIKE pattern and a regular expression). Stored on units: the
# value must not change with the rename, or the rows already written stop
# matching.
DETAIL_VOLUME_ID = "collection_id="

# The key that holds the volume id in the volume-layout journal, in a
# batch and in each of its entries (app.core.volume_layout). A journal
# left pending by an earlier release is replayed at start with this key:
# the value must not change with the rename.
JOURNAL_VOLUME_ID = "collection_id"
