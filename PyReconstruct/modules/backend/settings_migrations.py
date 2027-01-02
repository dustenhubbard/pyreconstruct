"""One-time corrections to stored settings the program wrote for itself.

`Series.getOption` persists a default the first time an option is read: the
miss branch does ``option = defaults[option_name]`` followed by
``self.setOption(option_name, option)``. So every machine that has ever
launched the app already has a value stored for every option it has read, put
there by a read rather than by anybody deciding anything.

That is what this module exists for. Changing a default in
`datatypes/default_settings.py` reaches nobody who already has the app,
because a stored value always beats a default -- and the stored value is not
a choice, it is a copy of the old default. A migration that overwrites it is
correcting the program's own bookkeeping, not overriding a user.

The distinction is the whole design, so it is enforced rather than described:

* each migration runs **once per machine** and records that it has, so a user
  who changes the setting afterwards is never overwritten. The record is the
  presence of a marker key in the same settings scope as the option, so it
  survives exactly as long as the option does;
* the option is written **before** the marker. A write that fails leaves no
  marker and is retried next launch, rather than being recorded as done;
* nothing here raises. These run on the startup path, and a settings
  correction that could stop the app from opening is worse than a stale
  setting. Same contract as the launch-time update check.

Migrations write through the settings seam (`backend/settings_store.py`)
rather than `QSettings` directly, so this module imports no Qt and tests can
drive it against `DictSettingsStore`.
"""

from typing import Optional

from PyReconstruct.modules.backend.settings_store import (
    SettingsStore,
    default_settings_store,
)
from PyReconstruct.modules.constants.roi_mode import roi_mode_enabled


#: The option corrected below. A global (machine-wide) setting, so it lives in
#: the ``code=None`` scope -- the same scope as ``update_channel`` and the
#: ``last_update_check_epoch`` stamp, and emphatically not a per-series value.
#: Kept as a literal rather than imported from `datatypes.default_settings`,
#: which would pull the datatypes package into a backend module.
UPDATE_CHECK_KEY = "update_check_on_startup"

#: Marker recording that the correction has run on this machine. Sits beside
#: the option in the same scope, and is named so that somebody reading their
#: own settings can see what happened: the on-by-default was applied here.
#: Deliberately *not* an entry in `default_settings` -- it is bookkeeping, not
#: a preference, and an option would be persisted by the first read of it.
UPDATE_CHECK_DEFAULT_APPLIED_KEY = "update_check_on_startup_default_applied"


def _reads_as_off(value) -> bool:
    """Whether a stored value means the launch-time check is off.

    `QSettings` backends hand booleans back as real bools or as the strings
    "true"/"false" depending on platform and format, and an injected store
    returns whatever was written to it, so both shapes are accepted. A missing
    or null value counts as off: the migration's job is to heal a value that
    does not read as on, and the option's own default is on.
    """
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in ("false", "0", "no", "")
    return not bool(value)


def apply_update_check_on_startup_default(
    store: Optional[SettingsStore] = None,
) -> bool:
    """Turn the launch-time update check on, once, on a machine that has it off.

    ``update_check_on_startup`` shipped ``False``, and `Series.getOption`
    wrote that ``False`` into the settings of every machine that has ever
    opened the app, as a side effect of reading it. Flipping the default alone
    therefore changes nothing for anybody who already has the app. This runs
    once and writes ``True`` over that inherited ``False``.

    What happens in each state, all four of them deliberate:

    * **marker already present** -- return immediately, whatever the option
      says. This is the case that protects a user who turned the check off
      after the migration ran: their ``False`` is a decision and is never
      touched again.
    * **stored value reads as off** -- write ``True``, set the marker. The
      only case that changes anything.
    * **stored value already reads as on** -- write nothing, set the marker.
      A no-op that still records itself, so it cannot run later.
    * **nothing stored at all** -- write nothing, set the marker. A machine
      with no stored value has never read the option, so it gets ``True`` from
      the default anyway; writing here would be a settings entry nobody needs,
      and worse, it would be indistinguishable from the inherited ``False``
      case if the marker were ever lost. Marking a fresh install done is what
      makes a later "off" permanent on it too.

    Idempotent by construction: the marker is checked first and set last, so a
    second call in the same session, or on the next launch, does nothing.

    Never raises. Settings that cannot be read or written (a read-only
    preferences directory, no Qt behind the default store) leave the migration
    unrecorded, so it is simply retried next launch. A background correction
    must not be able to stop the app from opening.

        Params:
            store (SettingsStore): where to read and write; defaults to the
                process-wide store, which is `QSettings`-backed for GUI
                callers.

        Returns:
            (bool) True if the option was written, False otherwise -- including
            every no-op case and every failure. Informational; callers on the
            startup path ignore it.
    """
    try:
        if store is None:
            store = default_settings_store()

        # Presence is the record, whatever the stored value is. A hand-edited
        # marker cannot cause a second write over somebody's deliberate "off".
        if store.contains(None, UPDATE_CHECK_DEFAULT_APPLIED_KEY):
            return False

        wrote = False
        if store.contains(None, UPDATE_CHECK_KEY):
            if _reads_as_off(store.value(None, UPDATE_CHECK_KEY, bool)):
                store.set_value(None, UPDATE_CHECK_KEY, True)
                wrote = True

        # Last, always: a failure above must leave this unset so the next
        # launch retries rather than recording an unfinished migration.
        store.set_value(None, UPDATE_CHECK_DEFAULT_APPLIED_KEY, True)
        return wrote
    except Exception:
        return False


#: View > Toggle ROI mode. Dev builds from 2026-10-16 to 2026-10-18 shipped it
#: with B, and `Series.getOption` stored that B on every machine that ran one.
ROI_TOGGLE_KEY = "roibox_act"

#: The ROI mode tool on the mouse palette. Dev builds from 2026-10-19 shipped
#: it with B, stored the same way.
ROI_TOOL_KEY = "useroi_act"

#: Marker recording that B has been taken off ROI mode on this machine. Not an
#: entry in `default_settings`, like the update-check marker above.
ROI_B_KEY_CLEARED_KEY = "roi_b_key_cleared"


def clear_roi_b_key(store: Optional[SettingsStore] = None) -> bool:
    """Take B off ROI mode, once per machine.

    ROI mode has no default key now. Its two actions each had B as a default
    in some Dev builds, and `Series.getOption` stored it, so a stored B on
    either one is a copy of an old default rather than a choice. This clears
    it once and records that it ran, so a B the user sets afterwards is kept:

    * **marker present** -- return; this ran here already.
    * **``roibox_act`` or ``useroi_act`` stored as B** -- write ``""`` to it,
      set the marker.
    * **anything else** (empty, another key, nothing stored) -- write nothing,
      set the marker.

    Call before the shortcuts are built. Never raises, for the same reason as
    the migration above; a failed write leaves no marker and is retried.

        Returns:
            (bool) True if a key was written, False otherwise.
    """
    try:
        if store is None:
            store = default_settings_store()
        if store.contains(None, ROI_B_KEY_CLEARED_KEY):
            return False
        wrote = False
        for key in (ROI_TOGGLE_KEY, ROI_TOOL_KEY):
            if not store.contains(None, key):
                continue
            stored = store.value(None, key, str)
            if isinstance(stored, str) and stored.strip().upper() == "B":
                store.set_value(None, key, "")
                wrote = True
        store.set_value(None, ROI_B_KEY_CLEARED_KEY, True)
        return wrote
    except Exception:
        return False


def free_map_key(keys) -> None:
    """Take M off the vesicle map if another of `keys` has it, or a chord that
    starts with it: Qt would fire neither. Call before the shortcuts are built."""
    store, own = default_settings_store(), "vesiclemap_act"
    hidden = () if roi_mode_enabled() else (ROI_TOGGLE_KEY, ROI_TOOL_KEY)  # no command has their key
    others = [store.value(None, k, str) or "" for k in keys if k.endswith("_act") and k not in (own, *hidden)]
    if "M" in [key.split(",")[0].strip().upper() for key in others] and store.value(None, own, str) in ("M", "", None):
        store.set_value(None, own, "")
