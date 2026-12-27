import os
import json
import shutil
import itertools
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field

from PyReconstruct.modules.datatypes import (
    Series,
    Section,
    Contour,
    Ztrace,
    Trace
)
from PyReconstruct.modules.datatypes.section import sameBCValue
from PyReconstruct.modules.datatypes.trace import copyObjDefaults
from PyReconstruct.modules.datatypes.host_tree import HostTree

from PyReconstruct.modules.constants import keyed_trace_row_to_positional

# Undo and redo order comes from comparing these stamps (see favor3D), so they
# come from one counter shared by field and series states. A wall clock in
# tenths of a second gave two undos inside the same tenth equal stamps (a held
# Cmd+Z repeats faster than that), and a clock set back made a newer step look
# older; either way redo could replay a series step and a section step in the
# wrong order.
_stamps = itertools.count(1)

def nextStamp() -> int:
    """Return a stamp greater than every stamp handed out before it."""
    return next(_stamps)

class FieldState():

    def __init__(
            self, 
            contours : dict, 
            ztraces : dict, 
            tforms : dict, 
            flags : list,
            contours_fp : str = None,
            updated_contours=None,
            updated_ztraces=None,
            src_fp : str = None,
            *,
            tform_changed : dict,
        ):
        """Create a field state with traces and the transform.

            Params:
                contours (dict): all the contours on a section
                tforms (dict): the tforms for the section state
                flags (list): the flags for the section state
                contours_fp (str): the filepath to store the contours
                updated_contours: the names of the modified contours
                updated_ztraces: the names of the modified ztraces
                src_fp (str): if given, the section's on-disk file, whose
                    bytes are copied to contours_fp as the baseline instead of
                    re-serializing the contours. Only valid when that file
                    still equals the in-memory contours (see initialize).
                tform_changed (dict): the section's transform change times
                    (`Section.tform_changed`). Required, so no new place that
                    makes a state can forget them: an undo that put back the
                    transforms and not their times would show a change time
                    for a transform that was undone.
        """
        self.contours = {}
        self.contours_fp = contours_fp
        # object attributes and groups to restore on redo (objectSnapshot)
        self.obj_snapshot = {}
        # name -> object id, for each contour held here that has traces
        # (captureObjectIds); undo and redo put these back
        self.oids = {}
        # name -> the ids the host tree kept for the name while it had no
        # traces (HostTree.keptIds), for each contour the action changed,
        # before the action: its undo puts them back
        self.kept_before = {}
        # name -> the traces it had before the action, for each contour the
        # action changed (Section.tracesBefore, SectionStates._sameBefore)
        self.traces_before = {}
        # for a step of two merged parts, the attributes and groups the undo
        # restores: obj_snapshot is from the last part, for the redo
        self.undo_snapshot = None
        # and the contours only its earlier part changed
        self.earlier_part = set()
        # kept_before after the action, for a section of a series action: the
        # record its sections share (SeriesState.kept_after), read for this
        # section's contours and the ends of the links it made here when its
        # redo runs. None for a field action,
        # whose redo keeps nothing by itself.
        self.kept_after = None
        # True if the action kept the objects it emptied, as an import does
        # (SeriesData.supress_logging): its redo keeps them too, with their
        # attributes and groups (SeriesStates.addSectionUndo)
        self.keeps_emptied = False
        # (traveler id, host id) for each link the series action made for a
        # contour it changed here (a rename copies its links to the new
        # name): the redo of this section alone makes them again
        self.links_made = set()
        # what a copy or a split did to the host links, shared with the
        # other sections of the action (HostLinkRecord): a section undo or
        # redo of this state changes the links as the record says. None for
        # any other action.
        self.host_links = None
        if updated_contours is None:
            if contours is None:
                updated_contours = []
            else:
                updated_contours = contours.keys()

        # store contours in memory if no fp provided
        if not self.contours_fp:  
            for contour_name in updated_contours:
                if contour_name in contours:
                    self.contours[contour_name] = contours[contour_name].copy()
                else:  # empty Contour
                    self.contours[contour_name] = Contour(contour_name)
        # store contours in json
        elif contours is None:  # assume stored in JSON already
            self.contours = None
        else:
            baseline_preexisted = os.path.isfile(self.contours_fp)
            try:
                if src_fp is not None:  # copy the section's on-disk file as baseline
                    # The section is unmodified since it was loaded, so its on-disk
                    # file already equals this baseline. Copy the bytes rather than
                    # re-serializing every contour (the dominant cost of the first
                    # edit to an object's sections on large series). getContours reads
                    # this section-file layout back.
                    shutil.copyfile(src_fp, self.contours_fp)
                else:  # store contours if provided with both fp and contours
                    json_contours = {}
                    for contour_name in updated_contours:
                        json_contours[contour_name] = [trace.getList() for trace in contours[contour_name]]
                    with open(self.contours_fp, "w", encoding="utf-8") as f:
                        json.dump(json_contours, f)
                self.contours = None
            except OSError:
                # the baseline could not be written (e.g. a read-only install
                # dir): clean up and keep the state in memory instead. Only
                # remove a file this call created -- a pre-existing file is
                # someone else's (the bundled welcome.0.s0 was being deleted
                # outright when the install's files were read-only but its
                # directory was not), and we never wrote a byte of it.
                try:
                    if not baseline_preexisted and os.path.isfile(self.contours_fp):
                        os.remove(self.contours_fp)
                except OSError:
                    pass
                self.contours_fp = None
                self.contours = {}
                for contour_name in updated_contours:
                    if contour_name in contours:
                        self.contours[contour_name] = contours[contour_name].copy()
                    else:  # empty Contour
                        self.contours[contour_name] = Contour(contour_name)
        
        self.ztraces = {}
        self.ztraces_before = {}
        # first state made for a section (or copy)
        if updated_ztraces is None:
            for ztrace_name in ztraces:
                self.ztraces[ztrace_name] = ztraces[ztrace_name].copy()
        # added another state
        else:
            for ztrace_name in updated_ztraces:
                self.ztraces[ztrace_name] = ztraces[ztrace_name].copy()
        
        # save tforms
        self.tforms = {}
        for alignment_name in tforms:
            self.tforms[alignment_name] = tforms[alignment_name].copy()
        
        self.tform_changed = dict(tform_changed or {})

        # save flags
        self.flags = []
        for flag in flags:
            self.flags.append(flag.copy())

        # Every state carries a time from birth, so reading it is always safe.
        # `favor3D` compares the newest 2D and 3D states to decide which undo
        # Ctrl+Z should take, and it read this attribute off states that had
        # never been through `SectionStates.addState`, which was the only place
        # that set it. Two routes produce such a state: an undo pushes
        # `current_state` straight onto `redo_states`, and the state it pops
        # back is a `copy()`, which rebuilds through this constructor. Either
        # leaves a state on a stack with no `time` at all, so a later Ctrl+Z
        # raised AttributeError instead of undoing anything (reported against
        # v1.21.2). `updateTime` still restamps a state as it goes onto a
        # stack; this is the floor under that, not a replacement for it.
        self.time = nextStamp()

        # group -> visibility, for each group the undo of this state emptied
        # (see dropEmptiedGroups); the redo of this state reads it first
        self.group_viz = {}
        # the same, for each group this state's action or its redo emptied
        # (deleting an object's last trace); the undo of this state reads it
        self.undo_group_viz = {}

    def copy(self):
        c = FieldState(
            self.contours, self.ztraces, self.tforms, self.flags,
            self.contours_fp, tform_changed=self.tform_changed,
        )
        c.ztraces_before = {n: z.copy() for n, z in self.ztraces_before.items()}
        c.obj_snapshot = deepcopy(self.obj_snapshot)
        c.oids = dict(self.oids)
        c.kept_before = {n: list(v) for n, v in self.kept_before.items()}
        c.traces_before = dict(self.traces_before)
        c.undo_snapshot = deepcopy(self.undo_snapshot)
        c.earlier_part = set(self.earlier_part)
        # shared with the other sections of the series action, not copied
        c.kept_after = self.kept_after
        c.keeps_emptied = self.keeps_emptied
        c.links_made = set(self.links_made)
        # shared with the other sections of the action, not copied
        c.host_links = self.host_links
        c.group_viz = dict(self.group_viz)
        c.undo_group_viz = dict(self.undo_group_viz)
        return c
    
    def getContours(self):
        contours = {}
        if self.contours_fp:
            with open(self.contours_fp, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data.get("contours"), dict):
                # baseline copied from the on-disk section file: parse its
                # contours exactly as Section.__init__ does (screening out
                # defective traces) so the restored state matches a fresh load
                for cname, trace_list in data["contours"].items():
                    traces = []
                    for trace_data in trace_list:
                        # A KEYED ROW MUST BE DECODED BEFORE fromList SEES IT,
                        # and this is the one place in the read path where
                        # skipping it does not raise. `Trace.fromList` handed a
                        # dict does not fail: `len(dict)` is the key count and
                        # iterating a dict yields its keys, so an 8-key row
                        # unpacks the eight KEY STRINGS into the eight fields
                        # and a 9-key row additionally takes the first key as
                        # the name. The undo baseline silently became a `Trace`
                        # named 'x' whose points were pairs of key names, and
                        # the first undo restored that over the user's real
                        # traces.
                        #
                        # This path reads the section file verbatim
                        # (`shutil.copyfile` above), so it never sees
                        # `Section.updateJSON` and has to know the shape itself.
                        # The row's `id` is deliberately ignored: the baseline
                        # restores the object model, and a trace's id lives in
                        # the columnar store rather than on the `Trace`.
                        if type(trace_data) is dict:
                            trace_data = keyed_trace_row_to_positional(trace_data)
                        trace = Trace.fromList(trace_data, cname)
                        l = len(trace.points)
                        if l == 2:
                            trace.closed = False
                        if l > 1:
                            traces.append(trace)
                    contours[cname] = Contour(cname, traces)
            else:
                # baseline serialized as a contours-only dict (dirty-section
                # fallback and pre-existing .s0 files)
                for cname, contour in data.items():
                    contours[cname] = Contour(cname, [Trace.fromList(trace) for trace in contour])
            return contours
        else:
            for cname in self.contours:
                contours[cname] = self.contours[cname].copy()
            return contours
    
    def getZtraces(self):
        ztraces = {}
        for zname in self.ztraces:
            ztraces[zname] = self.ztraces[zname].copy()
        return ztraces
    
    def getModifiedContours(self):
        if self.contours_fp:
            with open(self.contours_fp, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data.get("contours"), dict):
                return set(data["contours"].keys())
            return set(data.keys())
        else:
            return set(self.contours.keys())
    
    def getModifiedZtraces(self):
        return set(self.ztraces.keys())
    
    def getTforms(self):
        return self.tforms.copy()

    def getTformChanged(self):
        return dict(self.tform_changed)

    def getFlags(self):
        return deepcopy(self.flags)
    
    def updateTime(self):
        self.time = nextStamp()  # keep track of when it was added to a state list

def _objectIds(series : Series):
    """The series' object id registry (datatypes/object_ids.py), or None
    for a stand-in series that has none."""
    return getattr(getattr(series, "data", None), "object_ids", None)

def captureObjectIds(series : Series, section : Section, names, assign=False) -> dict:
    """The object id of each named contour with traces on the section.

        Params:
            series (Series): the series
            section (Section): the section
            names: the contour names to capture
            assign (bool): True to give an id to a contour that has none yet
                (an action just drew it, and the series data has not caught
                up); False to only read the ids
        Returns:
            (dict): name -> object id
    """
    ids = _objectIds(series)
    if ids is None:
        return {}
    oids = {}
    for name in names:
        if not len(section.contours.get(name, ())):
            continue
        oid = ids.ensure(section.n, name) if assign else ids.peek(section.n, name)
        if oid is not None:
            oids[name] = oid
    return oids

def restoreObjectIds(series : Series, section : Section, names, oids : dict):
    """Put back the object id each restored contour had in the state it
    came from. A contour the state holds no id for takes one by the usual
    rule (ObjectIds.ensure); a contour left empty has none.

        Params:
            series (Series): the series
            section (Section): the section just restored
            names: the names of the restored contours
            oids (dict): name -> the id the state recorded
    """
    ids = _objectIds(series)
    if ids is None:
        return
    for name in names:
        if not len(section.contours.get(name, ())):
            ids.drop(section.n, name)
            continue
        oid = oids.get(name)
        if oid is not None and ids.name_of.get(oid) == name:
            ids.place(section.n, name, oid)
        else:
            ids.ensure(section.n, name)

def captureKeptIds(series : Series, names, tree=None) -> dict:
    """The ids the host tree keeps for each named object while it has no
    traces (HostTree.keptIds).

        Params:
            series (Series): the series
            names: the object names to read
            tree (HostTree): the tree to read instead of the series' own: a
                series state's copy, taken before the action
        Returns:
            (dict): name -> the kept ids, sorted, only for names with any
    """
    if tree is None:
        tree = getattr(series, "host_tree", None)
    if tree is None or not hasattr(tree, "keptIds"):
        return {}
    out = {}
    for name in names:
        kept = tree.keptIds(name)
        if kept:
            out[name] = sorted(kept)
    return out


def restoreKeptIds(series : Series, kept : dict) -> None:
    """Put back the ids the host tree kept for the named objects without
    traces, as a state recorded them (captureKeptIds). The tree leaves an
    id that has traces now alone.

        Params:
            series (Series): the series
            kept (dict): name -> the ids to keep
    """
    tree = getattr(series, "host_tree", None)
    if kept and tree is not None and hasattr(tree, "restoreKept"):
        tree.restoreKept(kept)


def restoreKeptLinkEnds(series : Series, kept : dict) -> None:
    """Put back the ids the host tree kept for the ends of the links a
    section redo makes again, unless a later step let them go
    (HostTree.restoreKeptEnds).

        Params:
            series (Series): the series
            kept (dict): name -> the ids to keep
    """
    tree = getattr(series, "host_tree", None)
    if kept and tree is not None and hasattr(tree, "restoreKeptEnds"):
        tree.restoreKeptEnds(kept)


def captureLinksMade(series : Series, names, before) -> set:
    """The links the series' host tree has and the tree before has not,
    with an end under one of the names (HostTree.linksMadeSince)."""
    tree = getattr(series, "host_tree", None)
    if not (hasattr(tree, "linksMadeSince") and hasattr(before, "linksMadeSince")):
        return set()
    return tree.linksMadeSince(before, names)


def captureLinksTaken(series : Series, names, cleared) -> set:
    """The links of cleared the series' host tree has not now, with an end
    under one of the names (HostTree.linksTaken)."""
    tree = getattr(series, "host_tree", None)
    if not cleared or not hasattr(tree, "linksTaken"):
        return set()
    return tree.linksTaken(cleared, names)


def captureLinksTrimmed(series : Series, before, cleared) -> set:
    """The links the tree before has and the series' host tree has not,
    other than those in cleared: the links the tree took off because their
    host became a host of another host (HostTree.checkRedundantHosts)."""
    tree = getattr(series, "host_tree", None)
    if not hasattr(tree, "linksLostSince") or before is None:
        return set()
    return tree.linksLostSince(before) - set(cleared)


class HostLinkRecord():

    def __init__(self, made : dict, taken : dict, trimmed : set):
        """What one copy or split did to the host links, shared by the
        section states of the action (FieldState.host_links).

        A copy or a split gives its new objects hosts after its sections
        are recorded, and clears the hosts of a name that exists first.
        A section undo or redo of the action changes only the links that
        section owns: those with an end under a name the action changed
        there. A link another section of the action needs stays while the
        action stands on that section. A series undo or redo puts back the
        whole tree, so it only marks where the action stands.

            Params:
                made (dict): section number -> the links the action made
                    there (FieldState.links_made)
                taken (dict): section number -> the links its clears took
                    away there and did not make again
                trimmed (set): the links the tree took off during the
                    action because their host became a host of another host
        """
        self.made = made
        self.taken = taken
        self.trimmed = trimmed
        # the section numbers where the action stands: not undone there
        self.in_force = set(made)
        # links a section undo or redo could not make or give back, as they
        # would have made an object a host of itself then: each later
        # section step of the action tries them again
        self.refused = set()

    def _needed(self, links : dict) -> set:
        """The links of the sections where the action stands."""
        return set().union(*(links.get(snum, ()) for snum in self.in_force))

    def _replay(self, series : Series, remove, add, give_back=()):
        """Take away the links in remove, make those in add, then give back
        those in give_back, with the refused links the action still needs
        made or given back tried again (HostTree.replayLinks)."""
        needed = self._needed(self.made)
        unowned = set().union(*self.taken.values()) - self._needed(self.taken)
        retry = self.refused
        self.refused = series.host_tree.replayLinks(
            remove,
            set(add) | (retry & needed),
            set(give_back) | (retry & (unowned | self.trimmed)),
        )

    def redo(self, series : Series, snum : int):
        """The action is redone on a section: take away the links its
        clears took there and make its links there again."""
        self.in_force.add(snum)
        if series.seriesStepRunning():
            return
        self._replay(
            series, self.taken.get(snum, ()), self.made.get(snum, ())
        )

    def undo(self, series : Series, snum : int):
        """The action is undone on a section: take away the links it made
        there, and give back the links its clears took there and the ones
        the tree trimmed, unless a section where it stands needs them."""
        self.in_force.discard(snum)
        if series.seriesStepRunning():
            return
        self._replay(
            series,
            set(self.made.get(snum, ())) - self._needed(self.made),
            (),
            (set(self.taken.get(snum, ())) - self._needed(self.taken))
            | self.trimmed,
        )


def restoreLinksMade(series : Series, links) -> None:
    """Make again the links a section redo's action made
    (FieldState.links_made)."""
    tree = getattr(series, "host_tree", None)
    if links and tree is not None and hasattr(tree, "restoreLinks"):
        tree.restoreLinks(links)


def linkEndNames(series : Series, links) -> set:
    """The names of the objects the links join.

        Params:
            series (Series): the series
            links: (traveler id, host id) pairs
    """
    ids = _objectIds(series)
    if ids is None:
        return set()
    return {
        ids.name_of[oid] for edge in links for oid in edge if oid in ids.name_of
    }


def recordKeptLinkEnds(series : Series, record : dict, links, names) -> None:
    """Bring an action's kept record (SeriesState.kept_after) up to date for
    the other ends of the links it made. A host the action linked with no
    traces of its own (an import's host from another series) is kept only by
    the tree, and a series undo's copy of the tree does not keep it, so a
    section redo that makes the link again keeps the host from this record.

        Params:
            series (Series): the series
            record (dict): name -> kept ids, the action's record
            links: (traveler id, host id) pairs the action made
            names: the names the record already covers
    """
    ends = linkEndNames(series, links) - set(names)
    for name in ends:
        record.pop(name, None)
    record.update(captureKeptIds(series, ends))


def objectSnapshot(series : Series, names, before : dict = None) -> dict:
    """What an undo step must bring back with an object it recreates.

    Undoing an object's last trace deletes the object, and SeriesData then
    clears its attributes and group memberships (removeObjAttrs). The section
    undo states hold only traces, transforms and flags, so a redo used to bring
    the trace back bare: a palette button's groups and custom columns (fork
    #419), set when the trace was drawn, were gone. Each state now keeps a copy
    of those for the objects it touched. Host links need no copy: they join
    object ids, and come back with the id (HostTree). The links a series
    action made are the exception (FieldState.links_made).

    The copy is taken when the action's state is added, before SeriesData
    sees the action, so a state whose action deletes an object still holds
    what the object carried. Undoing that action puts it back. An object list
    action saves each section before its state is added, so it reads
    ``before`` instead (SeriesStates.addSectionUndo).

        Params:
            series (Series): the series
            names (iterable): the object names the state touched
            before (dict): series attributes to read instead of the series
                (SeriesState.getSeriesAttributes)
        Returns:
            (dict): name -> {"attrs": dict, "groups": list}, only for names
                that have either
    """
    if before is None:
        obj_attrs, object_groups = series.obj_attrs, series.object_groups
    else:
        obj_attrs, object_groups = before["obj_attrs"], before["object_groups"]
    out = {}
    for name in names:
        attrs = obj_attrs.get(name)
        groups = object_groups.getObjectGroups(name)
        if attrs or groups:
            out[name] = {
                "attrs": deepcopy(attrs) if attrs else {},
                "groups": sorted(groups),
            }
    return out


def restoreObjectSnapshot(series : Series, snapshot : dict, recreated,
                          state_viz : dict = None) -> None:
    """Put a snapshot back on the objects an undo or redo just recreated.

    Only objects that did not exist before the step are touched, so it never
    overwrites attributes an existing object carries. ``state_viz`` is the
    visibility of each group that the opposite step of this same state
    emptied.
    """
    state_viz = state_viz or {}
    emptied_viz = getattr(series, "emptied_group_viz", {})
    for name in recreated:
        entry = snapshot.get(name)
        if not entry:
            continue
        for attr_name, value in entry["attrs"].items():
            series.setAttr(name, attr_name, deepcopy(value))
        for group in entry["groups"]:
            # an entry still there is left alone. A group an undo or redo
            # emptied lost its entry, so it gets the visibility it had then
            # (see dropEmptiedGroups): the value the opposite step of this
            # state dropped, else the last value any step dropped, else shown.
            if group not in series.groups_visibility:
                if group in state_viz:
                    value = state_viz[group]
                else:
                    value = emptied_viz.get(group, True)
                series.groups_visibility[group] = value
            series.object_groups.add(group=group, obj=name)


def forgetDormantHostLinks(series : Series) -> None:
    """Drop the host links of objects gone for good. Called when the undo
    history starts over: only an undo can bring a deleted object's id back."""
    tree = getattr(series, "host_tree", None)
    if tree is not None and hasattr(tree, "dropDormant"):
        tree.dropDormant()


def recreatedAlignments(snapshot : dict, recreated) -> dict:
    """The alignment pin of each recreated object that had one.

    SeriesData sets a new object's alignment to the current one when it
    first sees it, so a section undo or redo that brings an object back loses
    the pin it put back. SeriesStates.undoSection puts it back again after
    that update.
    """
    out = {}
    for name in recreated:
        alignment = (snapshot.get(name) or {}).get("attrs", {}).get("alignment")
        if alignment is not None:
            out[name] = alignment
    return out


def dropEmptiedGroups(series : Series, groups_before) -> dict:
    """Drop the visibility entry of each group a section undo or redo emptied.

    A section step that deletes an object's last trace deletes the object,
    and its groups go with it (removeObjAttrs), but nothing dropped their
    visibility entries, and `View` > `Groups` lists groups from those
    entries. So an emptied group kept its row, and a later series undo that
    brought the group back found the stale entry and kept it, even when the
    group had been hidden before. Removing a group's last object from the
    group drops the entry the same way.

    The dropped values are kept in two records. The caller puts them on the
    state whose opposite step brings the groups back, which is the value for
    that step. ``series.emptied_group_viz`` also keeps the latest value per
    group, for a step whose own state has none: a group emptied by two steps
    on two sections is recorded only on the state of the step that emptied
    it last. That record is not saved and starts over with the undo history
    (SeriesStates).

        Params:
            series (Series): the series
            groups_before (iterable): the groups before the step
        Returns:
            (dict): group -> its visibility, for each entry dropped
    """
    emptied = set(groups_before) - set(series.object_groups.getGroupList())
    dropped = {}
    for group in emptied:
        if group in series.groups_visibility:
            dropped[group] = series.groups_visibility.pop(group)
    recordEmptiedGroups(series, dropped)
    return dropped


def recordEmptiedGroups(series : Series, dropped : dict) -> None:
    """Keep the visibility of groups a step emptied (see dropEmptiedGroups)."""
    record = getattr(series, "emptied_group_viz", None)
    if record is None:
        record = series.emptied_group_viz = {}
    record.update(dropped)


class SectionStates():

    def __init__(self, section : Section = None, series : Series = None):
        """Create the section state manager.
        
            Params:
                section (Section): the section object to store states for
                series (Series): the series that contains the sections
        """
        self.initialized = False
        self.current_state = None
        self.undo_states = []
        self.redo_states = []
        # name -> alignment pin, for each object the last undo or redo
        # recreated (see recreatedAlignments)
        self.restored_alignments = {}
        # True once an undo or redo of a later step met traces no step had
        # put there: the undo of the first step then restores every contour
        self.unsure = False
        if section and series:
            self.initialize(section, series)
    
    def initialize(self, section : Section, series : Series):
        """Create the section state manager.
        
            Params:
                section (Section): the section object to store states for
                series (Series): the series that contains the sections
        """
        # The welcome series' "hidden dir" is the bundled assets directory, not a
        # working copy: the app opens it in place from the install tree. Writing
        # an undo baseline there writes into the installation itself, which in a
        # source checkout modifies a tracked file (welcome.0.s0 goes from "{}" to
        # a copy of welcome.0) and on a read-only install either fails or, worse,
        # trips the OSError cleanup below into deleting the bundled file. Nothing
        # about the welcome series is meant to persist -- Series.save,
        # Section.save and Series.setOption all no-op for it, and Save/Save As
        # are disabled in the menus -- so keep its baseline in memory. It holds a
        # single section with no contours, so there is nothing to gain from the
        # file path anyway.
        if series.isWelcomeSeries():
            contours_fp = None
        else:
            contours_fp = os.path.join(series.hidden_dir, f"{series.sections[section.n]}.s0")
        # When the section is unmodified since it was loaded from disk (the
        # case for every initialize() on the hot paths: series-wide object
        # operations and section navigation both load a section and initialize
        # it immediately), its on-disk file equals this baseline, so copy the
        # file instead of re-serializing all contours. Fall back to serializing
        # the in-memory contours when the section is dirty (rare, e.g. a
        # b-section with unsaved edits re-initialized on save-as).
        section_clean = not section.isModified()
        self.current_state = FieldState(
            section.contours,
            series.ztraces,
            section.tforms,
            section.flags,
            contours_fp,
            src_fp=(section.filepath if section_clean else None),
            tform_changed=section.tform_changed,
        )
        self.current_state.oids = captureObjectIds(
            series, section, section.contours
        )
        self.initialized = True
    
    def addState(self, section : Section, series : Series, merge=False):
        """Add a new undo state (called when an action is performed).

            Params:
                section (Section): the section object
                merge (bool): True to fold the action into the last undo step
                    (SeriesStates.commitSection)
        """
        # clear redo states
        self.redo_states = []
        # push current state to undo states. A merged action leaves the stack
        # as it is, so the next undo lands on the state before the first part
        if not merge:
            self.current_state.updateTime()  # keep track of when added to undos
            self.undo_states.append(self.current_state)
        # get the names of the updated contours
        updated_contours = section.getAllModifiedNames()
        # get the updated ztraces
        updated_ztraces = series.modified_ztraces.copy()
        # one step for both parts of a merge, so it names what either changed
        part = self.current_state if merge else None
        earlier_part = set()
        if part:
            earlier_part = part.getModifiedContours() - updated_contours
            updated_contours |= part.getModifiedContours()
            updated_ztraces |= part.getModifiedZtraces()
        # set the new current state
        self.current_state = FieldState(
            section.contours,
            series.ztraces,
            section.tforms,
            section.flags,
            None,
            updated_contours,
            updated_ztraces,
            tform_changed=section.tform_changed,
        )
        self.current_state.ztraces_before = {
            n: z.copy() for n, z in section.ztraces_before.items()
        }
        self.current_state.obj_snapshot = objectSnapshot(series, updated_contours)
        self.current_state.traces_before = section.tracesBefore(
            self.current_state.contours
        )
        # the ids the tree keeps for these names, before the action: the
        # capture below gives a drawn name its id, and may take a kept one
        # (ObjectIds.ensure)
        self.current_state.kept_before = captureKeptIds(series, updated_contours)
        self.current_state.oids = captureObjectIds(
            series, section, updated_contours, assign=True
        )
        if part:  # what was there before the step is what the first part met
            state, names = self.current_state, part.getModifiedContours()
            state.earlier_part = earlier_part

            def earliest(new, old):
                return {**{n: v for n, v in new.items() if n not in names}, **old}

            state.traces_before = earliest(state.traces_before, part.traces_before)
            state.kept_before = earliest(state.kept_before, part.kept_before)
            state.undo_snapshot = earliest(
                state.obj_snapshot,
                part.obj_snapshot if part.undo_snapshot is None else part.undo_snapshot,
            )
            state.ztraces_before.update(part.ztraces_before)
            state.undo_group_viz = part.undo_group_viz

    def undoState(self, section : Section, series : Series) -> set:
        """Restore an undo state on the section.
        
            Params:
                section (Section): the section to restore
                series (Series): the series with ztraces to restore
            Returns:
                (set): the names of modified contours
        """
        return self._restoreState(section, series, redo=False)

    def redoState(self, section : Section, series : Series) -> set:
        """Restore a redo state on the section.
        
            Params:
                section (Section): the section to restore
            Returns:
                (set): the names of modified contours
        """
        return self._restoreState(section, series, redo=True)

    def _restoreState(self, section : Section, series : Series, redo : bool):
        """Move the section one step back (undo) or forward (redo).

        Undo and redo differ only in where the traces and z-traces come from
        (`_restoreUndoTraces`, `_restoreRedoTraces`) and in which way the
        stacks turn. Everything else is this one routine, so a fix to the
        logging, transforms, flags or modified names reaches both directions
        at once.

            Params:
                section (Section): the section to restore
                series (Series): the series with ztraces to restore
                redo (bool): True to redo, False to undo
        """
        if redo:
            source, destination = self.redo_states, self.undo_states
        else:
            source, destination = self.undo_states, self.redo_states
        if len(source) == 0:
            return
        # the state being returned to: its transforms and flags are restored
        # whole, whichever branch restored the traces
        target_state = source[-1]

        if redo:
            modified_contours, modified_ztraces = self._restoreRedoTraces(
                target_state, section, series
            )
        else:
            modified_contours, modified_ztraces = self._restoreUndoTraces(
                section, series
            )

        # update the series log
        for cname in modified_contours:
            series.addLog(cname, section.n, "Modify trace(s)")
        for zname in modified_ztraces:
            series.addLog(zname, section.n, "Modify ztrace")

        # restore the transforms and the times they changed, as they were in
        # that state; the times are put back, not stamped anew, so an undo
        # shows the time of the change it returns to
        before = section.tforms
        section.restoreTransforms(
            target_state.getTforms(), target_state.getTformChanged()
        )
        for alignment, tform in section.tforms.items():
            old = before.get(alignment)
            if old is not None and not old.equals(tform):
                series.logTransformChange(section.n, alignment)

        # restore the flags
        restored_flags = target_state.getFlags()
        # check if flag changes should be logged
        flist_1 = [len(f.comments) for f in section.flags]
        flist_2 = [len(f.comments) for f in restored_flags]
        if flist_1 != flist_2:
            series.addLog(None, section.n, "Modify flag(s)")
        section.flags = restored_flags

        # edit the undo/redo stacks and the current state
        # stamped as it goes onto the stack, the same way addState stamps the
        # state it pushes: favor3D compares these times to pick which undo a
        # Ctrl+Z takes, so a state arriving on a stack unstamped would be
        # compared on a birth time that has nothing to do with this undo
        self.current_state.updateTime()
        destination.append(self.current_state)
        # undo makes a copy of the state it lands on; redo uses the state itself
        popped = source.pop()
        self.current_state = popped if redo else popped.copy()

        # add the modified contours to the section object
        section.modified_contours = section.modified_contours.union(modified_contours)
        # add modified ztrace names to the series object
        series.modified_ztraces = series.modified_ztraces.union(modified_ztraces)

    def _restoreUndoTraces(self, section : Section, series : Series):
        """Put back the traces and z-traces the current state changed.

            Params:
                section (Section): the section to restore
                series (Series): the series with ztraces to restore
            Returns:
                (set, set): the names of the modified contours and ztraces
        """
        ztraces_before = self.current_state.ztraces_before
        for zname, before in ztraces_before.items():
            series.ztraces[zname] = restoreZtraceOnSection(
                series.ztraces[zname], before, section.n
            )

        # each contour and z-trace the step changed comes from the newest state
        # before it that has the name. The rest of the section stays, so a
        # change with no undo step, such as a script's, stays too, unless the
        # undo of the first step has to restore every contour (_needsWhole).
        # The z-traces of the first state can lack a name (series-level
        # creation never calls addState), which then keeps its points.
        modified_contours = self.current_state.getModifiedContours()
        modified_ztraces = self.current_state.getModifiedZtraces()
        # objects this undo brings back from nothing get what they carried
        # when the action deleted them (see objectSnapshot). An object that
        # is in the series data, or still has a trace here, is left alone.
        existed = {
            n for n in modified_contours
            if n in series.data["objects"] or len(section.contours.get(n, []))
        }
        first = None
        if len(self.undo_states) == 1:
            first = self.undo_states[0].getContours()
        contours_left = modified_contours.copy()
        ztraces_left = modified_ztraces - ztraces_before.keys()
        restored_contours = {}
        # each contour's id comes from the state its traces come from
        restored_oids = {}
        for state in reversed(self.undo_states):
            state_contours = state.getContours() if first is None else first
            state_ztraces = state.getZtraces()
            for contour in contours_left & state_contours.keys():
                restored_contours[contour] = state_contours[contour]
                state_oids = getattr(state, "oids", {})
                if contour in state_oids:
                    restored_oids[contour] = state_oids[contour]
                contours_left.remove(contour)
            for ztrace in ztraces_left & state_ztraces.keys():
                series.ztraces[ztrace] = restoreZtraceOnSection(
                    series.ztraces[ztrace],
                    state_ztraces[ztrace],
                    section.n
                )
                ztraces_left.remove(ztrace)
            if not contours_left and not ztraces_left:
                break
        # a contour in no state was created by the step
        for contour in contours_left:
            restored_contours[contour] = Contour(contour)

        differ, shown, rebase = set(), set(), False
        if first is not None:  # the contours no step changed that differ now
            others = (first.keys() | section.contours.keys()) - modified_contours
            differ = {
                n for n in others
                if not sameTraces(section.contours.get(n, ()), first.get(n, ()))
            }
        if first is None:
            if not (self._asLeft(section) and self._sameBefore(restored_contours)):
                # the contours of a merged step's earlier part stay then: a
                # trace a script put there or took out could be lost or doubled
                self.unsure = True
                for name in self.current_state.earlier_part:
                    del restored_contours[name]
                    modified_contours.discard(name)
            section.replaceContours(restored_contours)
        elif self._needsWhole(section, first, modified_contours, differ):
            section.replaceContours(first, whole=True)
            # the series data is measured again for each name that changed
            modified_contours |= differ
            shown = others - differ
            restored_oids = getattr(self.undo_states[0], "oids", {})
            self.unsure = False
        else:
            # the names in the first state's order, and no empty contour for
            # a name made since
            now = {**section.contours, **restored_contours}
            section.replaceContours({
                name: now[name] for name in [*first, *now]
                if name in now and (name in first or len(now[name]))
            }, whole=True)
            shown = restoreHidden(section, first, modified_contours)
            rebase = bool(differ)
            if differ and not self._sameBefore(first):
                # the redo of this step starts from what this undo puts there
                self.current_state.traces_before = {
                    n: list(first.get(n, Contour(n)).copy())
                    for n in self.current_state.traces_before
                }

        # measured again too, but no edit to log: only `hidden` was off
        section.modified_contours |= {
            n for n in shown if not listsHidden(series, section, n)
        }

        restoreObjectIds(series, section, modified_contours, restored_oids)
        if rebase:
            # later steps go back to the contours that stayed, not to the ones
            # before them: _restoreState copies this state as the current one
            state = self.undo_states[0]
            state.contours, state.contours_fp = section.contours, None
            state.oids = captureObjectIds(series, section, section.contours)
        restoreKeptIds(series, getattr(self.current_state, "kept_before", {}))
        record = getattr(self.current_state, "host_links", None)
        if record is not None:
            record.undo(series, section.n)

        recreated = [
            n for n in modified_contours
            if n not in existed and len(section.contours.get(n, []))
        ]
        snapshot = getattr(self.current_state, "undo_snapshot", None)
        if snapshot is None:
            snapshot = getattr(self.current_state, "obj_snapshot", {})
        restoreObjectSnapshot(
            series, snapshot, recreated,
            getattr(self.current_state, "undo_group_viz", None),
        )
        self.restored_alignments = recreatedAlignments(snapshot, recreated)

        return modified_contours, modified_ztraces

    def _asLeft(self, section : Section) -> bool:
        """True if the contours of the current step hold what the step left
        there. False if a script has put traces in or taken some out since."""
        step, now = self.current_state, section.contours
        after = step.getContours() if step.contours is None else step.contours
        return all(
            sameTraces(now.get(name, ()), contour)
            for name, contour in after.items()
        )

    def _sameBefore(self, restored : dict) -> bool:
        """True if the contours of the current step held, before the step, the
        traces its undo puts there (name -> contour)."""
        return all(
            sameRows(before, restored.get(name, ()))
            for name, before in self.current_state.traces_before.items()
        )

    def _needsWhole(self, section : Section, first : dict, changed : set, others : set) -> bool:
        """True if the undo of the first step has to restore every contour of
        the first state, as it could lose or double a trace if the contours no
        step changed stayed as they are: when a script moved traces into or
        out of the step's contours, or a trace is gone from the others.

            Params:
                section (Section): the section, before the undo
                first (dict): name -> contour, in the first state
                changed (set): the names of the contours the step changed
                others (set): the names of the other contours that differ now
        """
        now = section.contours
        differ = [(first.get(n, ()), now.get(n, ())) for n in others]
        was = traceRows(t for before, _ in differ for t in before)
        has = traceRows(t for _, after in differ for t in after)
        gone, new = was - has, has - was
        if not gone and not new:
            # the others have each of their traces once, perhaps under other
            # names, so none came from the step's contours or went there
            return False
        if (
            sum(gone.values()) > sum(new.values())
            or self.unsure or not self._asLeft(section)
        ):
            return True
        if not self._sameBefore(first):
            # a trace already gone from the step's contours before the step,
            # as after a Delete that failed once the file was replaced, comes
            # back, unless the others may have it now
            if any(
                traceRows(before) - traceRows(first.get(name, ()))
                for name, before in self.current_state.traces_before.items()
            ) or looks(was) != looks(has):
                return True
        for before, after in differ:
            if not gone.keys() & traceRows(before).keys():
                continue
            # a trace edited in place keeps its outline or its look
            kept = [
                not Counter(map(part, before)) - Counter(map(part, after))
                for part in (outline, look)
            ]
            if not any(kept):
                return True
        # the others have a trace of the step's contours too
        return bool(new.keys() & traceRows(
            t for n in changed for t in first.get(n, ())
        ).keys())

    def _restoreRedoTraces(self, redo_state : FieldState, section : Section, series : Series):
        """Put back the traces and z-traces a redo state holds.

            Params:
                redo_state (FieldState): the state being redone
                section (Section): the section to restore
                series (Series): the series with ztraces to restore
            Returns:
                (set, set): the names of the modified contours and ztraces
        """
        # restore the contours on the section
        state_contours = redo_state.getContours()
        modified_contours = redo_state.getModifiedContours()
        existed = {n for n in state_contours if n in series.data["objects"]}
        if any(
            not sameRows(before, section.contours.get(name, ()))
            for name, before in redo_state.traces_before.items()
        ):  # as in the undo
            self.unsure = True
            for name in redo_state.earlier_part:
                del state_contours[name]
                modified_contours.discard(name)
        section.replaceContours(state_contours)
        restoreObjectIds(
            series, section, state_contours, getattr(redo_state, "oids", {})
        )
        # what the action kept for its contours here, and for the hosts and
        # travelers of the links it made here (recordKeptLinkEnds)
        links = getattr(redo_state, "links_made", ())
        kept_after = getattr(redo_state, "kept_after", None) or {}
        restoreKeptIds(series, {
            n: kept_after[n] for n in modified_contours if n in kept_after
        })
        restoreKeptLinkEnds(series, {
            n: kept_after[n]
            for n in linkEndNames(series, links) - set(modified_contours)
            if n in kept_after
        })
        record = getattr(redo_state, "host_links", None)
        if record is None:
            restoreLinksMade(series, links)
        else:
            record.redo(series, section.n)
        # objects this redo brings back from nothing get their attributes and
        # groups back too (see objectSnapshot)
        recreated = [
            n for n in state_contours
            if n not in existed and len(state_contours[n])
        ]
        snapshot = getattr(redo_state, "obj_snapshot", {})
        restoreObjectSnapshot(
            series, snapshot, recreated,
            getattr(redo_state, "group_viz", None),
        )
        self.restored_alignments = recreatedAlignments(snapshot, recreated)
        # restore the ztraces
        state_ztraces = redo_state.getZtraces()
        modified_ztraces = redo_state.getModifiedZtraces()
        for zname in state_ztraces:
            series.ztraces[zname] = restoreZtraceOnSection(
                series.ztraces[zname],
                state_ztraces[zname],
                section.n
            )

        return modified_contours, modified_ztraces

def look(trace : Trace) -> tuple:
    """What a trace looks like apart from its outline and its flags."""
    return tuple(trace.color), tuple(trace.fill_mode), frozenset(trace.tags)

def looks(rows : Counter) -> Counter:
    """How many of the rows have each look."""
    counts = Counter()
    for row, n in rows.items():
        counts[row[-1]] += n
    return counts

def outline(trace : Trace) -> tuple:
    """The trace's points as a section file has them."""
    return tuple(map(tuple, trace._roundedPoints()))

def traceRow(trace : Trace) -> tuple:
    """The trace as a section file has it, apart from its name and `hidden`."""
    return outline(trace), trace.closed, trace.negative, look(trace)

def traceRows(traces) -> Counter:
    """The row of each trace, with how many have it."""
    return Counter(map(traceRow, traces))

def sameTraces(traces, others) -> bool:
    """True if a section file has the same for both, apart from `hidden`."""
    return len(traces) == len(others) and all(
        (a.closed, a.negative, look(a)) == (b.closed, b.negative, look(b))
        and (a.points == b.points or outline(a) == outline(b))
        for a, b in zip(traces, others)
    )

def sameRows(traces, others) -> bool:
    """sameTraces, in any order."""
    return sameTraces(traces, others) or (
        len(traces) == len(others) and traceRows(traces) == traceRows(others)
    )

def listsHidden(series : Series, section : Section, name : str) -> bool:
    """True if the series data has `hidden` of the object's traces on the
    section as the section has it."""
    listed = series.data["objects"].get(name)
    listed = listed.traces.get(section.n, ()) if listed else ()
    return [t.hidden for t in listed] == [
        t.hidden for t in section.contours.get(name, ())
    ]

def restoreHidden(section : Section, first : dict, changed) -> set:
    """Hide or show the traces no step changed as the section's first state
    has them. Going to an import-conflict flag hides traces and names none of
    them in a step, so Undo of the only step has to show them again. Equal
    traces are left as they are if there are more or fewer of them now.

        Params:
            section (Section): the section
            first (dict): name -> contour, in the section's first state
            changed: the names of the contours already restored
        Returns:
            (set): the names of the contours with a trace hidden or shown
    """
    restored = set()
    for name in section.contours.keys() - changed:
        was, now = first.get(name, ()), section.contours[name]
        if [t.hidden for t in was] == [t.hidden for t in now]:
            continue
        equal = {}
        for i, traces in enumerate((was, now)):
            for trace in traces:
                equal.setdefault(traceRow(trace), ([], []))[i].append(trace)
        for then, traces in equal.values():
            if len(then) != len(traces):
                continue
            for old, trace in zip(then, traces):
                if old.hidden != trace.hidden:
                    section.setTraceAttribute(
                        trace, "hidden", old.hidden, check=False, mark=False
                    )
                    restored.add(name)
    return restored

def restoreZtraceOnSection(orig_ztrace : Ztrace, new_ztrace : Ztrace, snum : int) -> Ztrace:
    """Restore the ztrace for a specific section.
    
        Params:
            orig_ztrace (Ztrace): the ztrace to be modified
            new_ztrace (Ztrace): the ztrace with data to be imported
            snum (int): the section number
        Returns:
            (Ztrace): the newly formed ztrace
    """
    restored_points = orig_ztrace.points.copy()
    for i, point in enumerate(new_ztrace.points):
        if (
            i < len(restored_points)
            and point[2] == snum
            and restored_points[i][2] == snum
        ):
            restored_points[i] = point
    return Ztrace(
        orig_ztrace.name,
        orig_ztrace.color,
        restored_points
    )

def paletteButton(series : Series, token : str, index : int):
    """The trace at a place in the palette with this token, or None.

    Found by token so a renamed tab still matches and a new palette under the
    old name does not."""
    for name, other in getattr(series, "palette_tokens", {}).items():
        if other == token:
            palette = series.palette_traces.get(name, [])
            return palette[index] if 0 <= index < len(palette) else None
    return None


def applyColumnChange(trace, remove=None, add=None) -> bool:
    """Change one custom column value on a palette button, only if the button
    still holds what the change expects.

        Params:
            trace (Trace): the palette button's trace
            remove (tuple): (column, value) to take off, or None
            add (tuple): (column, value) to put on, or None
        Returns:
            (bool): False, touching nothing, if the button was edited since
    """
    defaults = copyObjDefaults(getattr(trace, "obj_defaults", None)) or {}
    columns = dict(defaults.get("user_columns", {}))
    if remove is not None and columns.get(remove[0]) != remove[1]:
        return False
    if add is not None and add[0] in columns and columns[add[0]] != add[1]:
        return False
    if remove is not None:
        del columns[remove[0]]
    if add is not None:
        columns[add[0]] = add[1]
    defaults["user_columns"] = columns
    trace.obj_defaults = copyObjDefaults(defaults)
    return True


@dataclass
class BCProfilesChange:
    """One section's brightness/contrast profiles on one side of a series step
    (SeriesState.recordBCProfiles).

    Presence is kept apart from the value, so a profile the step added is told
    apart from one whose stored value is null.

        names (list): every profile name on this side, in order. Names only:
            the values of profiles the step did not touch are not kept.
        touched (list): the profiles the step added, removed or changed
        values (dict): profile name : value on this side, for each touched
            profile in names. A touched profile not in names is absent on
            this side.
    """
    names : list
    touched : list = field(default_factory=list)
    values : dict = field(default_factory=dict)


class SeriesState():

    def __init__(self, breakable=True):
        """Create a single series state."""
        self.time = nextStamp()  # keep track of order
        self.undo_lens = {}  # keep track of individial section undos (these will be populated as the enumerateSections loop progresses)
        self.series_attrs = {}
        self.breakable = breakable
        # section number : BCProfilesChange, the section's profile names in
        # order before this state's action and the values of only the
        # profiles the action added, removed or changed. Populated only by an
        # action that rewrites bc_profiles, which is why it does not live in
        # FieldState alongside tforms and flags: see recordBCProfiles.
        self.bc_profiles = {}
        # section number : (profile name, the section's (brightness, contrast)
        # in that profile before this state's action). Populated by an action
        # that changes the values in one profile and leaves the others alone
        # (the Section list's brightness/contrast actions): see recordBCValues.
        self.bc_values = {}
        # Button values a custom column edit changed (recordPaletteChanges);
        # empty for every other kind of series state.
        self.palette_changes = []
        self.palette_changes_applied = True
        self.palette_untaken = set()  # removals with no value to take
        # section number : the section's mag before this state's action.
        # Populated only by a magnification change (FieldWidget.setMag).
        self.mags = {}
        # name -> the ids the host tree keeps for the name once the action
        # is done with it, for each contour a section of the action changed
        # and each end of a link it made (SeriesStates.addSectionUndo,
        # recordKeptLinkEnds). Every section's state holds this
        # same record, so a section redone alone keeps what the whole action
        # kept, not what was kept when the action passed that section.
        self.kept_after = {}
        # the numbers of the renames this action made (HostTree.renames):
        # from the one after the count when it began, up to the count when
        # the next action began or this one was first undone
        self.renames = [HostTree.renames + 1, None]
        # the kept ids those renames took out of sight, for the redo to
        # keep out (applySeriesAttributes)
        self.renamed_out = set()

    def recordMag(self, snum : int, mag : float):
        """Store a section's mag as it was before the action.

        Kept here and not in FieldState for the reason bc_profiles is: only a
        magnification change rewrites it. The traces, tforms, flags and
        z-traces come back through the section's own states, which
        FieldWidget.setMag records for every section.

            Params:
                snum (int): the section number
                mag (float): the section's mag
        """
        if snum not in self.mags:
            self.mags[snum] = mag

    def swapMag(self, section : Section) -> bool:
        """Exchange a section's mag with the stored one.

        Only the number: the section's own undo or redo puts back the traces,
        tforms and flags from the states it stored. Scaling them back instead
        would not be exact, because the section file rounds every point.

            Params:
                section (Section): the section to restore
            Returns:
                (bool): True if this state had a mag stored for the section
        """
        if section.n not in self.mags:
            return False
        stored = self.mags[section.n]
        self.mags[section.n] = section.mag
        section.mag = stored
        return True

    def recordPaletteChanges(self, changes : list):
        """Keep the button values a custom column edit changed, to reverse on
        undo and reapply on redo. Only those values: palette button edits
        make no undo state of their own, so anything wider would roll back a
        button edit made after this one."""
        self.palette_changes = list(changes)
        self.palette_changes_applied = True
        self.palette_untaken = set()

    def swapPaletteChanges(self, series : Series):
        """Undo or redo the recorded button changes, whichever is due. Each
        change names a button by its place in the palette, looked up now."""
        if not getattr(self, "palette_changes", None):
            return

        if self.palette_changes_applied:
            for change in reversed(self.palette_changes):
                token, index, before, after = change
                trace = paletteButton(series, token, index)
                # only a value this step took off the button goes back on
                if trace is not None and change not in self.palette_untaken:
                    applyColumnChange(trace, remove=after, add=before)
        else:
            self.palette_untaken = set()
            for change in self.palette_changes:
                token, index, before, after = change
                trace = paletteButton(series, token, index)
                if trace is not None:
                    done = applyColumnChange(trace, remove=before, add=after)
                    if after is None and not done:
                        self.palette_untaken.add(change)
        self.palette_changes_applied = not self.palette_changes_applied

    def recordBCProfiles(self, snum : int, before : dict, after : dict):
        """Store the brightness/contrast profiles an action adds, removes or changes on a section.

        Kept on the series state rather than in FieldState, deliberately.
        FieldState is captured for every per-section undo, and
        brightness/contrast is the one piece of section data the app does not
        treat as undoable: FieldWidget.setBrightness and setContrast change it
        without calling saveState(). Storing bc_profiles in FieldState would
        therefore make an unrelated undo (say, of a trace drawn after the
        slider was moved) silently roll the user's brightness back, which is a
        worse bug than the one being fixed. Recording only for the actions that
        actually rewrite the profiles keeps the restore exact and leaves every
        other undo alone.

        For the same reason only the values of the profiles the action touches
        are stored, not the section's whole map: undoing a new profile
        (Optimize's uniform, a Preserve Profile backup) removes that profile,
        and a later slider edit in another profile stays. The order of the
        names is stored too, so undo and redo put every profile back where it
        was in the section file.

        Values are kept as the file had them and never converted, so a
        malformed value in a profile the action leaves alone cannot stop it
        part way through the sections. A section the action does not change
        is not recorded. Called again for a section in the same state, it adds
        only profiles not yet recorded, keeping the values from before the
        first call.

            Params:
                snum (int): the section number
                before (dict): profile name : (brightness, contrast) before the action
                after (dict): profile name : (brightness, contrast) after the action
        """
        touched = [
            name for name in dict.fromkeys([*before, *after])
            if (name in before) != (name in after)
            or (name in before and not sameBCValue(before[name], after[name]))
        ]
        change = self.bc_profiles.get(snum)
        if change is None:
            if not touched and list(before) == list(after):
                return
            change = BCProfilesChange(list(before))
            self.bc_profiles[snum] = change
        for name in touched:
            if name not in change.touched:
                change.touched.append(name)
                if name in before:
                    change.values[name] = deepcopy(before[name])

    def swapBCProfiles(self, section : Section) -> bool:
        """Exchange a section's recorded profiles with the stored ones.

        An exchange rather than a one-way restore, so that undo and redo are the
        same operation, exactly as applySeriesAttributes does for the series
        attributes. A touched profile absent on the stored side is removed and
        one present there gets its stored value. Profiles the action did not
        touch keep their current values. The names go back in the stored
        order, and a profile made since, outside this step, keeps its place
        after them.

            Params:
                section (Section): the section to restore
            Returns:
                (bool): True if this state had profiles stored for the section
        """
        change = self.bc_profiles.get(section.n)
        if change is None:
            return False
        current = section.bc_profiles
        profiles = {}
        for name in change.names:
            if name in change.values:
                profiles[name] = change.values[name]
            elif name in current and name not in change.touched:
                profiles[name] = current[name]
        for name, value in current.items():
            if name not in profiles and name not in change.touched:
                profiles[name] = value
        self.bc_profiles[section.n] = BCProfilesChange(
            list(current),
            list(change.touched),
            {name: current[name] for name in change.touched if name in current},
        )
        section.bc_profiles = profiles
        return True
    
    def recordBCValues(self, snum : int, profile : str, values):
        """Store a section's brightness and contrast in one profile as they were before the action.

        For an action that changes the values in one profile only. Undoing it
        puts back that profile alone, so a later slider edit in another
        profile, which makes no undo state (see recordBCProfiles), stays.

            Params:
                snum (int): the section number
                profile (str): the profile the action changes
                values (tuple): (brightness, contrast) in that profile
        """
        if snum not in self.bc_values:
            self.bc_values[snum] = (profile, tuple(values))

    def swapBCValues(self, section : Section) -> bool:
        """Exchange a section's values in the recorded profile with the stored ones.

            Params:
                section (Section): the section to restore
            Returns:
                (bool): True if this state had values stored for the section
        """
        if section.n not in self.bc_values:
            return False
        profile, stored = self.bc_values[section.n]
        profiles = dict(section.bc_profiles)
        self.bc_values[section.n] = (profile, tuple(profiles[profile]))
        profiles[profile] = stored
        section.bc_profiles = profiles
        return True

    # STATIC METHOD
    def getSeriesAttributes(series : Series):
        """Reset the stored series attributes.
        
            Params:
                series (Series): the series to store attributes for
        """
        obj_attrs = deepcopy(series.obj_attrs)
        ztrace_attrs = deepcopy(series.ztrace_attrs)
        
        object_groups = series.object_groups.copy()
        ztrace_groups = series.ztrace_groups.copy()

        alignment = series.alignment

        # the current brightness/contrast profile, for the same reason the
        # current alignment is stored: Series.modifyBCProfiles can rename or
        # delete the profile the series is displaying, and Section.brightness
        # indexes bc_profiles by this name, so an undo that restored the old
        # profile names without restoring the selected one would leave
        # series.bc_profile pointing at a key that no longer exists
        bc_profile = series.bc_profile

        ztraces = deepcopy(series.ztraces)

        user_columns = deepcopy(series.user_columns)
        # Undo restores shared user columns. A personal view could otherwise
        # be written into the file if the user clears it before undoing.
        object_columns = deepcopy(series.options["object_columns"])

        host_tree = series.host_tree.copy()

        # kept only to give a group the undo brings back the visibility it had:
        # removing the last object from a group deletes its entry, and the
        # Groups menu lists groups from these keys
        groups_visibility = dict(series.groups_visibility)
        
        return {
            "obj_attrs" : obj_attrs,
            "ztrace_attrs" : ztrace_attrs,
            "object_groups" : object_groups,
            "ztrace_groups" : ztrace_groups,
            "alignment" : alignment,
            "bc_profile" : bc_profile,
            "ztraces" : ztraces,
            "user_columns": user_columns,
            "object_columns": object_columns,
            "host_tree": host_tree,
            "groups_visibility": groups_visibility,
        }
    
    def resetSeriesAttributes(self, series : Series):
        """Reset the stored series attributes.
        
            Params:
                series (Series): the series to store attributes for
        """
        self.series_attrs = SeriesState.getSeriesAttributes(series)
    
    def applySeriesAttributes(self, series : Series, pre_series_attrs : dict):
        """Apply the stored series attributes to a series.
        
            Params:
                series (Series): the series to apply attributes to
                pre_series_attrs (dict): the series attributes to keep for the
                    opposite step (getSeriesAttributes), captured before the
                    sections were restored
        """
        self.swapPaletteChanges(series)
        # the ids the opposite step keeps out of sight: those this action's
        # own renames marked, if still marked as it is undone. A tree taken
        # after a rename holds its marks too, and an id a section undo of
        # that rename brought back since stays when a later action is undone
        # or redone
        if self.renames[1] is None:
            self.renames[1] = HostTree.renames
        leaving = pre_series_attrs.get("host_tree")
        renamed_out = set()
        if hasattr(leaving, "renamedIds"):
            renamed_out = leaving.renamedIds(*self.renames)
        for attr, value in self.series_attrs.items():
            if attr == "object_columns":
                continue  # only replace obj columns under specific circumstances (below)
            if attr == "groups_visibility":
                continue  # only fills in missing entries (below)
            if attr == "host_tree" and hasattr(value, "inheritKept"):
                # an object that lost its traces with no undoable step since
                # this copy was taken (a refresh, an unlogged update) stays
                # kept: nothing undoes that. One a section step let go since
                # stays out, unless this action's own rename took it
                value.inheritKept(series.host_tree, self.renamed_out, renamed_out)
            setattr(series, attr, value)

        # a group the step brings back gets the visibility it had when the
        # state was made, or shown for a group with no entry then. Entries
        # already present are left alone, so a toggle made since stays.
        stored_viz = self.series_attrs["groups_visibility"]
        for group in series.object_groups.getGroupList():
            if group not in series.groups_visibility:
                series.groups_visibility[group] = stored_viz.get(group, True)

        # a group the step removes loses its entry, as removing its last
        # object does, or the Groups menu keeps a row for it. pre_series_attrs
        # still holds the entry, so the opposite step brings the value back.
        removed_groups = (
            set(pre_series_attrs["object_groups"].getGroupList()) -
            set(series.object_groups.getGroupList())
        )
        dropped = {}
        for group in removed_groups:
            if group in series.groups_visibility:
                dropped[group] = series.groups_visibility.pop(group)
        # kept for a later section step that brings the group back
        recordEmptiedGroups(series, dropped)

        # specific case: no sections modified but the series data needs to be refreshed bc preferred alignments changed
        if not self.undo_lens and alignmentPreferencesChanged(pre_series_attrs, self.series_attrs):
            series.data.refresh()
        
        # Only undo the columns added or removed by this step. Keep any
        # series defaults the user chose afterwards, including their order.
        before = pre_series_attrs["user_columns"].keys()
        after = self.series_attrs["user_columns"].keys()
        if before != after:
            series.restoreUserColumnLayout(before, self.series_attrs["object_columns"])

        self.series_attrs = pre_series_attrs
        self.renamed_out = renamed_out

def getAlignment(attrs, name):
    if name in attrs and "alignment" in attrs[name]:
        return attrs[name]["alignment"]
    else:
        return None

def alignmentPreferencesChanged(pre_series_attrs, post_series_attrs):
    """Check if the alignment preferences for objects and ztraces has changed."""
    pre_obj_attrs = pre_series_attrs["obj_attrs"]
    post_obj_attrs = post_series_attrs["obj_attrs"]
    pre_ztrace_attrs = pre_series_attrs["ztrace_attrs"]
    post_ztrace_attrs = post_series_attrs["ztrace_attrs"]

    for pre, post in (
        (pre_obj_attrs, post_obj_attrs),
        (pre_ztrace_attrs, post_ztrace_attrs)
    ):
        for name in set(pre.keys()).union(post.keys()):
            if getAlignment(pre, name) != getAlignment(post, name):
                return True
    
    return False


@dataclass
class SectionStep:
    """What a section edit, undo or redo changed, for the lists and menus
    to show (SeriesStates.commitSection and undoSection).

        objects (set): the object names to refresh
        ztraces (set): the z-trace names to refresh
        groups_changed (bool): True if the set of groups changed
        tform_moved (bool): True if the section's transform moved
    """
    objects : set = field(default_factory=set)
    ztraces : set = field(default_factory=set)
    groups_changed : bool = False
    tform_moved : bool = False


def _predatesPutBack(section : Section) -> bool:
    """True for a copy of a section read before a failed trace import put
    its file back (Section.predatesPutBack). Save does not write it, so
    commitSection and undoSection leave the undo history and the series
    data as they are: an undo step taken from it would bring what the
    import wrote back to the section read again, and the series data the
    next Save writes would keep a change the section never gets (fork
    #1352). False for a stand-in section in a test."""
    predates = getattr(section, "predatesPutBack", None)
    return predates is not None and predates() is True


def _changedObjects(section : Section) -> set:
    """The object names a section's tracking says changed: all of them when
    a transform changed, as SeriesData.updateSection reads it."""
    if section.tformsModified():
        return set(section.contours.keys())
    return set(section.getAllModifiedNames())


class SeriesStates():

    def __init__(self, series : Series):
        """Create the object to contain section states and information for series-wide states.
        
            Params:
                section_numbers (list): the list of section numbers in the series
        """
        self.series = series
        self.section_states_dict : dict[int, SectionStates] = {}
        for snum in self.series.sections:
            self.section_states_dict[snum] = SectionStates()
        self.undos : list[SeriesState] = []
        self.redos : list[SeriesState] = []
        # the visibility record of emptied groups belongs to this history
        self.series.emptied_group_viz = {}
        forgetDormantHostLinks(self.series)
    
    def __iter__(self):
        """Return the iterator object for the series states"""
        return self.section_states_dict.__iter__()
    
    def __getitem__(self, index):
        """Allow the user to index the series states."""
        if type(index) is int:
            return self.section_states_dict[index]
        elif type(index) is Section:
            section_states = self.section_states_dict[index.n]
            if not section_states.initialized:
                section_states.initialize(index, self.series)
            return section_states
    
    def __len__(self):
        """Get the length of the series states."""
        return len(self.section_states_dict)

    def addState(self, breakable=True):
        """Create a new series undo state.
        
            Params:
                breakable (bool): True if series state can be broken (aka dissolved and left as individual section events)
        """
        # A new action ends every redo, series and section alike. A series
        # redo left in place replays its whole snapshot of groups, attributes
        # and z-traces over whatever the user did since, and a section redo can
        # name a z-trace this action deletes or renames, which made the redo
        # raise KeyError halfway through.
        self.redos = []
        for states in self.section_states_dict.values():
            states.redo_states = []
        if self.undos and self.undos[-1].renames[1] is None:
            self.undos[-1].renames[1] = HostTree.renames
        new_state = SeriesState(breakable)
        new_state.resetSeriesAttributes(self.series)
        self.undos.append(new_state)

    def keepRedo(self) -> tuple:
        """What the next addState clears, for withdrawState to give back.

            Returns:
                (tuple): the number of series undos, the series redos, each
                    section's redo states, and the end of the newest undo's
                    renames
        """
        return (
            len(self.undos),
            self.redos,
            {snum: states.redo_states for snum, states in self.section_states_dict.items()},
            self.undos[-1].renames[1] if self.undos else None,
        )

    def withdrawState(self, kept : tuple) -> bool:
        """Take back the series state added since keepRedo if it holds no change.

        For an action that stopped before it changed any section: its undo
        would change nothing, and the redo its addState cleared still applies,
        so that redo comes back as it was.

            Params:
                kept (tuple): from keepRedo, called before the action's addState
            Returns:
                (bool): True if the state was taken back
        """
        count, redos, section_redos, renames_end = kept
        if len(self.undos) != count + 1:
            return False
        state = self.undos[-1]
        if (
            state.undo_lens or state.bc_profiles or state.bc_values
            or state.mags or state.palette_changes
        ):
            return False
        self.undos.pop()
        if self.undos:
            self.undos[-1].renames[1] = renames_end
        self.redos = redos
        for snum, redo_states in section_redos.items():
            if snum in self.section_states_dict:
                self.section_states_dict[snum].redo_states = redo_states
        return True

    def recordBCProfiles(self, snum : int, before : dict, after : dict):
        """Store the profiles an action changes on a section, on the newest series state (SeriesState.recordBCProfiles).

        Called by the series-wide operations that rewrite bc_profiles, from
        inside their enumerateSections loop, with the section's profiles
        before and after the change.
        Rewriting bc_profiles trips none of the trackers SeriesIterator checks
        (getAllModifiedNames, tformsModified, flags_modified), so such a section
        never gets a per-section undo state and the profiles have to be carried
        by the series state itself.

            Params:
                snum (int): the section number
                before (dict): profile name : (brightness, contrast) before the change
                after (dict): profile name : (brightness, contrast) after the change
        """
        if self.undos:
            self.undos[-1].recordBCProfiles(snum, before, after)

    def recordBCValues(self, snum : int, profile : str, values):
        """Store a section's values in one profile on the newest series state (SeriesState.recordBCValues).

        Called by the Section list's brightness/contrast actions, from inside
        their enumerateSections loop, before the section is modified.

            Params:
                snum (int): the section number
                profile (str): the profile the action changes
                values (tuple): (brightness, contrast) in that profile
        """
        if self.undos:
            self.undos[-1].recordBCValues(snum, profile, values)

    def recordMag(self, snum : int, mag : float):
        """Store a section's mag on the newest series state (SeriesState.recordMag).

            Params:
                snum (int): the section number
                mag (float): the section's mag before the change
        """
        if self.undos:
            self.undos[-1].recordMag(snum, mag)

    def recordPaletteChanges(self, changes : list):
        """Attach the button values a custom column edit changed to the
        newest series state. Called right after the edit."""
        if self.undos and changes:
            self.undos[-1].recordPaletteChanges(changes)

    def movePaletteButtons(self, moved : dict):
        """Follow buttons the palette editor moved, so an undo or redo still
        changes the button it was recorded for, and the copies of it. A
        removed button's changes are dropped.

            Params:
                moved (dict): palette token -> {old place: [(palette token,
                    new place, True if a copy of the button is there)]}
        """
        for state in self.undos + self.redos:
            changes, untaken = [], set()
            for change in state.palette_changes:
                token, place, before, after = change
                places = [(token, place, False)]
                if token in moved:
                    places = moved[token].get(place, [])
                for *button, copied in places:
                    changes.append((*button, before, after))
                    # a value removed before the copy was made was never its own
                    if change in state.palette_untaken or (copied and after is None):
                        untaken.add(changes[-1])
            state.palette_changes, state.palette_untaken = changes, untaken

    def addSectionUndo(self, snum : int):
        """Flag the section's latest undo state as part of the most recent series undo.
        
            Params:
                snum (int): the section number
        """
        self.undos[-1].undo_lens[snum] = len(self[snum].undo_states)

        # the action saved the section before its state was added, so an
        # object the save deleted had already lost its attributes and groups.
        # So each object the action took off this section gets its copy
        # from the series state, taken before the action. Only an undo reads
        # that copy: a redo brings back only objects with traces here.
        state = self[snum].current_state
        objects = self.series.data["objects"]
        names = [
            n for n in state.getModifiedContours()
            if n not in objects or snum not in objects[n].traces
        ]
        if names:
            for name in names:
                state.obj_snapshot.pop(name, None)
            state.obj_snapshot.update(objectSnapshot(
                self.series, names, self.undos[-1].series_attrs
            ))

        # the ids the tree kept for the names the action changed here:
        # before the action, read from the series state's copy of the tree
        # (the action's saves came before this state), and after it. An undo
        # of this section alone puts back the first, a redo the second.
        # After the action is the series state's record, which each section
        # brings up to date for its names. A name on more than one section
        # can still have traces on a section not yet passed, so what is kept
        # now may not be what the action keeps: with H on s1 and s3, an
        # import that empties both keeps H only once it passes s3, and s1,
        # redone alone after an undo there, must keep H too.
        names = state.getModifiedContours()
        state.kept_before = captureKeptIds(
            self.series, names, self.undos[-1].series_attrs.get("host_tree")
        )
        record = self.undos[-1].kept_after
        for name in names:
            record.pop(name, None)
        record.update(captureKeptIds(self.series, names))
        state.kept_after = record

        # the links the action made for those names, so far. A series undo
        # puts back a copy of the tree with none of them, and a redo of this
        # section alone brings the ids back but not the links
        state.links_made = captureLinksMade(
            self.series, names, self.undos[-1].series_attrs.get("host_tree")
        )
        recordKeptLinkEnds(self.series, record, state.links_made, names)

        # an action that saves with object logging off (an import) keeps an
        # object it empties, attributes and all; an object delete does not.
        # The redo of this section alone saves the same way.
        data = getattr(self.series, "data", None)
        state.keeps_emptied = bool(getattr(data, "supress_logging", False))

    def recordLinksMade(self, cleared=None):
        """Bring each section state of the newest series action up to date
        with the links the action made for the names it changed there
        (FieldState.links_made). An import merges the other series' host
        tree after its sections are recorded (Series.importTraces), and a
        copy or a split gives the new objects hosts after (Series.copyObjects,
        splitObject), so addSectionUndo saw none of those links.

            Params:
                cleared: for a copy or a split, (traveler id, host id) for
                    each link it cleared to give the new objects their
                    hosts (Objects.assignCopyAttrs). Its section states
                    then share one record of the action (HostLinkRecord).
        """
        if not self.undos:
            return
        series_state = self.undos[-1]
        before = series_state.series_attrs.get("host_tree")
        made, taken = {}, {}
        for snum in series_state.undo_lens:
            state = self[snum].current_state
            names = state.getModifiedContours()
            state.links_made = captureLinksMade(self.series, names, before)
            recordKeptLinkEnds(
                self.series, series_state.kept_after, state.links_made, names
            )
            made[snum] = state.links_made
            taken[snum] = captureLinksTaken(self.series, names, cleared)
        if cleared is None:
            return
        record = HostLinkRecord(
            made, taken, captureLinksTrimmed(self.series, before, cleared)
        )
        for snum in series_state.undo_lens:
            self[snum].current_state.host_links = record

    def checkpoint(self):
        """What rollBack needs to take back the next series action: taken
        before the action adds its step. For each section, whether its
        states were started, its current state, how many undo steps it had
        and its redo steps."""
        return (
            len(self.undos),
            self.undos[-1].renames[1] if self.undos else None,
            list(self.redos),
            {
                snum: (
                    states.initialized,
                    states.current_state,
                    len(states.undo_states),
                    list(states.redo_states),
                )
                for snum, states in self.section_states_dict.items()
            },
        )

    def rollBack(self, checkpoint):
        """Take back the steps added since the checkpoint, for an action that
        failed and put its sections back as they were (Series.importTraces).

        Every section goes back to the states it had at the checkpoint,
        whether or not the action got as far as naming the section in its
        series step (addSectionUndo): an action stopped inside
        SectionStates.addState has already pushed a step there. The steps
        from before the action stay, and the redo steps the action cleared
        come back: nothing they would redo has changed.

            Params:
                checkpoint: as returned by checkpoint()
        """
        count, renames_end, redos, sections = checkpoint
        del self.undos[count:]
        if self.undos:
            self.undos[-1].renames[1] = renames_end
        self.redos = redos
        for snum, (initialized, current, length, redo_states) in sections.items():
            states = self.section_states_dict.get(snum)
            if states is None:
                continue
            # a section first seen by the action starts again from its file
            # (put back) the next time it is used
            states.initialized = initialized
            states.current_state = current
            del states.undo_states[length:]
            states.redo_states = redo_states

    def clear(self):
        """Clear all state tracking."""
        for snum in self.section_states_dict:
            self.section_states_dict[snum] = SectionStates()
        self.undos = []
        self.redos = []
        self.series.emptied_group_viz = {}
        forgetDormantHostLinks(self.series)
    
    def canUndo(self, current_section : int = None, redo=False):
        """Checks if an undo is possible.
        
            Params:
                current_section (int): the section the user is on
            Returns:
                (3D undo possible, 2D undo possible, 3D and 2D undo are linked)
        """
        if current_section is None:
            current_section = self.series.current_section
        if current_section not in self.section_states_dict:
            return (False, False, False)
        
        series_states = self.redos if redo else self.undos
        cs_undos = self[current_section].undo_states
        cs_redos = self[current_section].redo_states
        # neither section nor series undo is populated
        if not series_states and (
            redo and not cs_redos or
            not redo and not cs_undos
        ):
            return (False, False, False)
        # only section undo populated
        elif not series_states:
            return (False, True, False)
        # series undo is populated
        elif series_states:
            undo_lens = series_states[-1].undo_lens
            # check if state numbers match on all sections
            all_sections_match = True
            for snum, undo_len in undo_lens.items():
                states = self[snum]
                if not states.initialized or len(states.undo_states) != undo_len - (1 if redo else 0):
                    all_sections_match = False
                    break
            # check if state numbers match on the current section
            current_section_match = bool(
                current_section in undo_lens and 
                len(cs_undos) == undo_lens[current_section] - (1 if redo else 0)
            )
            # check if 2D undo is part of any unbreakable set
            is_in_unbreakable = False
            for state in series_states:
                if (
                    not state.breakable and
                    current_section in state.undo_lens and 
                    len(cs_undos) == state.undo_lens[current_section] - (1 if redo else 0)
                ):
                    is_in_unbreakable = True
                    break
            # check if user can perform a 2D undo only
            can_2D = bool(
                not is_in_unbreakable and
                (
                    not redo and cs_undos or
                    redo and cs_redos
                )  # no link to unbreakable set and section has undo states
            )
            return (all_sections_match, can_2D, current_section_match)
    
    def favor3D(self, current_section : int = None, redo=False):
        """If both a 2D and 3D undo are possible and they are not linked, check which one was done more recently.
        Return True if 3D is more recent (and should be favored)."""
        if current_section is None:
            current_section = self.series.current_section
        
        can_3D, can_2D, linked = self.canUndo(current_section, redo)
        if can_3D and can_2D and not linked:
            if redo:
                state_3D = self.redos[-1]
                state_2D = self[current_section].redo_states[-1]
            else:
                state_3D = self.undos[-1]
                state_2D = self[current_section].undo_states[-1]
            if state_3D.time > state_2D.time:
                return True
            else:
                return False
        else:
            return None
    
    def undoState(self, redo=False, replayed=None):
        """Perform a series-wide undo or redo.
        
            Params:
                redo (bool): True if redo should be performed instead of undo
                replayed (callable): called with no arguments once the step
                    has rewritten the sections and the series and moved the
                    history, before the displayed profile is picked again
        """
        can_3D, can_2D, linked = self.canUndo(redo=redo)
        
        if not can_3D:
            return
        
        state = self.redos[-1] if redo else self.undos[-1]

        # what the opposite step puts back, captured before any section is
        # restored: restoring a section can delete an object (undoing a partial
        # rename deletes the new one), and that clears its attributes, groups
        # and hosts, so a snapshot taken afterward would redo without them
        pre_series_attrs = SeriesState.getSeriesAttributes(self.series)
        
        # undo/redo the inidividual sections. A section can be in this set for
        # either of two reasons: it has a per-section undo state belonging to
        # this series state (undo_lens), or the action rewrote its
        # brightness/contrast profiles, which SeriesIterator cannot detect and
        # so records here instead (bc_profiles).
        sections = (
            set(state.undo_lens.keys())
            | set(state.bc_profiles.keys())
            | set(state.bc_values.keys())
        )
        if sections:
            # the series attributes are put back only after this loop, so a
            # .jser save at one of its progress updates would write the
            # restored sections with the attributes from before the step.
            # The series refuses such a save while the loop runs
            with self.series.seriesStep():
                # Saving each restored section measures its traces in the
                # series alignment. Undoing an alignment copy that was made
                # current (Preserve Profile, Yes) takes the copy off the
                # sections before applySeriesAttributes below selects the
                # alignment they still have, and the first save raised
                # KeyError. So that alignment is selected first when every
                # section has it now. When the step brings it back (the redo
                # of a copy), the one selected now stays until then.
                alignment = state.series_attrs["alignment"]
                if not self.series.sectionsWithoutAlignment(alignment):
                    self.series.alignment = alignment
                for snum, section in self.series.enumerateSections(
                    message=("Re" if redo else "Un") + "doing action...",
                    section_numbers=sections,
                ):
                    # the mag only; the section's own step puts back its traces
                    state.swapMag(section)
                    if snum in state.undo_lens:
                        states = self[snum]
                        if redo:
                            states.redoState(section, self.series)
                        else:
                            states.undoState(section, self.series)
                    state.swapBCProfiles(section)
                    state.swapBCValues(section)
                    section.save()
        
        # undo/redo the series attributes
        state.applySeriesAttributes(self.series, pre_series_attrs)

        # move the state accordingly, stamped as it goes onto the other stack
        # the way SectionStates stamps its states: favor3D compares these
        # stamps with the section's, so a series state still carrying the stamp
        # it was first made with would lose to any section step undone before
        # it, and redo would replay the two in the wrong order
        state.time = nextStamp()
        if redo:
            self.undos.append(self.redos.pop())
        else:
            self.redos.append(self.undos.pop())
        # the step is done: told before the profile is picked below, so a
        # failure there cannot let Close skip the prompt to save the step
        if replayed is not None:
            replayed()

        # A section file whose write could not be confirmed may have the
        # profiles written, which the series data does not: read it again
        # before the displayed profile is picked from the series data.
        self.series.recheckBCProfiles()
        # The profile put back was the one displayed when the step was taken,
        # and a profile edit refused part way leaves some sections without
        # it: the status bar offers a written section's new name. Displayed
        # anyway, it raised KeyError on a section the edit did not reach, so
        # the series falls back as it does after that refusal and on open,
        # and to one the displayed section has when the sections share none.
        self.series._repointBCProfile()
        self.series.fitBCProfile()
        
    def commitSection(self, section : Section, merge=False) -> SectionStep:
        """Record an edit made on a section as an undo step, and bring the
        series data up to date with it.

        Does all the data work of an edit: the undo state, the series data,
        the groups the edit emptied, the series steps it overwrote, and the
        Section and Series tracking, which it clears. The lists and menus are
        the caller's. An edit on a copy read before a failed trace import put
        its file back gets no undo step and leaves the series data as it is
        (_predatesPutBack); Save refuses the change.

            Params:
                section (Section): the edited section
                merge (bool): True to fold the edit into the last undo step,
                    so one undo takes back both (a draw and the merge that
                    follows it)
            Returns:
                (SectionStep): what the edit changed
        """
        series = self.series
        if _predatesPutBack(section):
            section.clearTracking()
            series.clearTracking()
            return SectionStep()
        section_states = self[section.n]
        section_states.addState(section, series, merge=merge)

        groups_before = set(series.object_groups.getGroupList())
        step = SectionStep(
            objects=_changedObjects(section),
            ztraces=set(series.modified_ztraces),
            tform_moved=section.tformsModified(),
        )
        series.data.updateSection(
            section, update_traces=True, all_traces=False
        )

        # updateSection deletes an object whose last trace the edit took, and
        # its groups with it; their visibility entries go too, so the Groups
        # menu loses the row. The state keeps each value for its undo.
        dropped = dropEmptiedGroups(series, groups_before)
        # a merged step has those of its first part already
        viz = section_states.current_state.undo_group_viz
        section_states.current_state.undo_group_viz = {**dropped, **viz}
        step.groups_changed = bool(dropped)

        self.checkOverwrite(section.n)

        section.clearTracking()
        series.clearTracking()
        return step

    def undoSection(self, section : Section, redo=False) -> SectionStep:
        """Undo or redo the last step on a section, and bring the series
        data up to date with it.

        Does all the data work of the step: the section's traces, transforms
        and flags, the series data, the host links, the groups it emptied or
        brought back, the alignment pins of the objects it recreated, and
        the Section and Series tracking, which it clears. The lists and menus
        are the caller's. The data is brought up to date even when there is
        no step to take, as an edit in progress may have changed the section.
        On a copy read before a failed trace import put its file back, it
        takes no step and leaves the data as it is (_predatesPutBack): the
        copy is not saved, and the step is there for the copy read again.

            Params:
                section (Section): the section to undo/redo on
                redo (bool): True if redo, False if undo
            Returns:
                (SectionStep): what the step changed
        """
        series = self.series
        if _predatesPutBack(section):
            section.clearTracking()
            series.clearTracking()
            return SectionStep()
        section_states = self[section.n]
        groups_before = set(series.object_groups.getGroupList())
        tform_before = section.tform.copy()
        undos_before = len(section_states.undo_states)
        redos_before = len(section_states.redo_states)
        section_states.restored_alignments = {}

        self._stepSection(section, redo)

        # A redo of an action that kept the objects it emptied (an import)
        # keeps them again, with their attributes, rather than deleting them
        # as an erase would
        redone = redo and len(section_states.undo_states) > undos_before
        keeps_emptied = redone and getattr(
            section_states.current_state, "keeps_emptied", False
        )
        step = SectionStep(
            objects=_changedObjects(section),
            ztraces=set(series.modified_ztraces),
            tform_moved=not section.tform.equals(tform_before),
        )
        series.data.updateSection(
            section,
            update_traces=True,
            all_traces=False,
            log_events=not keeps_emptied,
        )

        # updateSection gave each object the step recreated the current
        # alignment; put back the pin the object had
        for name, alignment in section_states.restored_alignments.items():
            if name in series.data["objects"]:
                series.setAttr(name, "alignment", alignment)
                step.objects.add(name)
        section_states.restored_alignments = {}

        # updateSection deletes an object whose last trace the step took, and
        # its groups with it; their visibility entries go too. The dropped
        # values also go to the state whose opposite step brings the groups
        # back: an undo's to the state it put on the redo stack, a redo's to
        # the state it redid. Replaced every time, even when the step empties
        # nothing: a value left from an earlier step of the same state no
        # longer describes it.
        dropped = dropEmptiedGroups(series, groups_before)
        if not redo and len(section_states.redo_states) > redos_before:
            section_states.redo_states[-1].group_viz = dict(dropped)
        elif redo and len(section_states.undo_states) > undos_before:
            section_states.current_state.undo_group_viz = dict(dropped)

        # A redo can bring back a group that no object held a moment ago
        # (objectSnapshot)
        step.groups_changed = (
            set(series.object_groups.getGroupList()) != groups_before
        )

        section.clearTracking()
        series.clearTracking()
        return step

    def _stepSection(self, section : Section, redo : bool):
        """Move the section's own states one step, breaking the series step
        it belongs to if that one allows it.

            Params:
                section (Section): the section to undo/redo on
                redo (bool): True if redo, False if undo
        """
        can_3D, can_2D, linked = self.canUndo(redo=redo)

        if not can_2D:
            return

        # check if series undo/redo should be broken
        snum = section.n
        if redo: states = self.redos
        else: states = self.undos
        for state in states.copy():
            if (
                section.n in state.undo_lens and (
                    len(self[snum].undo_states) == state.undo_lens[snum] - (1 if redo else 0)
                )
            ):
                if state.breakable:
                    states.remove(state)
                else:
                    return # do not continue if state is unbreakable

        if redo:
            self.section_states_dict[section.n].redoState(section, self.series)
        else:
            self.section_states_dict[section.n].undoState(section, self.series)

    def checkOverwrite(self, snum : int):
        """Check if a series undo/redo should be removed.
        
        (Called after a state has just been written to the given section)
        
            Params:
                snum (int): the section number to check
        """
        # check if a series undo has been overwritten
        if self.undos and snum in self.undos[-1].undo_lens:
            if self.undos[-1].undo_lens[snum] == len(self[snum].undo_states):
                self.undos.pop()
        # a new section action ends every series redo, not only the ones that
        # touched this section: a series redo restores the series attributes
        # whole, so one from before this action would overwrite it. The
        # per-section parts of those redos go with them, so none is left to be
        # redone alone on its section (which an unbreakable set forbids).
        for redo in self.redos:
            for other in redo.undo_lens:
                if other in self.section_states_dict:
                    self.section_states_dict[other].redo_states = []
        self.redos = []

    





