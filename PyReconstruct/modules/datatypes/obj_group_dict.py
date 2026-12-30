from .filters import passesFilters

class ObjGroupDict():

    def __init__(self, series, contain_type : str, groups : dict = None):
        """Create a two-way dictionary.
        
        Params:
            series (Series): the series that contains the object group
            contain_type (str): "objects" or "ztraces"
            groups (dict): an existing group dictionary to build from
        """
        self.groups = {}
        self.objects = {}
        self.series = series
        self.contain_type = contain_type
        # group : its members, sorted, kept between saves (getGroupDict)
        self._sorted : dict[str, list[str]] = {}

        # the documented default is "no existing groups"; the empty-group scan
        # below dereferences groups before the "if groups:" guard reaches it
        if groups is None:
            groups = {}

        # scan the dictionary for empty groups
        for group, obj_list in groups.copy().items():
            if not any(obj_list):
                del(groups[group])

        if groups:
            for group, obj_list in groups.items():
                for obj in obj_list:
                    self.add(group, obj)

    def add(self, group : str, obj : str):
        """Add items to the two-way dictionary.
        
            Params:
                group (str): the group
                obj (str): the object to add to the group
        """
        if group not in self.groups:
            self.groups[group] = set()
            # a new group is not the one that was chosen under the same name
            chosen = getattr(self.series, "outside_groups", [])
            if group in chosen and self is self.series.object_groups:
                chosen.remove(group)
        self.groups[group].add(obj)
        if obj not in self.objects:
            self.objects[obj] = set()
        self.objects[obj].add(group)
    
    def remove(self, group : str, obj : str):
        """Remove items from the two-way dictionary.
        
            Params:
                group (str): the group
                obj (str): the object to remove from the group
        """
        if group in self.groups and obj in self.groups[group]:
            self.groups[group].remove(obj)
        else:
            return False
        self.objects[obj].remove(group)

        # check if anything is empty
        if not self.groups[group]:
            del self.groups[group]
        if not self.objects[obj]:
            del self.objects[obj]
        
        return True

    def removeObject(self, obj : str):
        """Remove an object from all its associated groups.
        
            Params:
                obj (str): the name of the object
        """
        for group in self.getObjectGroups(obj).copy():
            self.remove(group, obj)
    
    def removeGroup(self, group : str):
        """Remove a group.
        
            Params:
                groups (str): the group to remove
        """
        for obj in self.getGroupObjects(group).copy():
            self.remove(group, obj)
    
    def renameGroup(self, group : str, new_group : str):
        """Rename a group.
        
            Params:
                group (str): the group to rename
                new_group (str): the new name for the group
        """
        objs = self.getGroupObjects(group).copy()
        self.removeGroup(group)
        for obj in objs:
            self.add(new_group, obj)
    
    def getObjectGroups(self, obj : str = None) -> set:
        """Get the groups for a given object.
        
            Params:
                obj (str): the object to get the groups for
            Returns:
                (set): the groups associated with the obj
        """
        try:
            return self.objects[obj]
        except KeyError:
            return set()
    
    def getGroupObjects(self, group : str) -> set:
        """Get the objects for a given group.
        
            Params:
                group (str): the group to get objects for
            Returns:
                (set): the objects associated with the group
        """
        try:
            return self.groups[group]
        except KeyError:
            return set()

    def getGroupDict(self) -> dict:
        """Get a JSON serializable dictionary.

        Group names and their member lists are both sorted: the members are a set
        in memory, so unsorted output made identical content serialize to
        different bytes across processes (canonical ordering).

        Every save asks for this, and sorting a large group is slow, so each
        group's sorted members are kept and used again while the group holds
        exactly those members. That is checked at every call, so a change made
        directly to ``groups`` is seen too.
        """
        groups = {}
        kept = {}
        for g in sorted(self.groups, key=str):
            members = self.groups[g]
            # only plain strings are kept, the group's name too: equal ones are
            # written the same, and other equal values may not be (1 == True == 1.0)
            if (
                type(g) is str
                and type(members) is set
                and all(type(m) is str for m in members)
            ):
                ordered = self._sorted.get(g)
                if (
                    ordered is None
                    or len(ordered) != len(members)
                    or not members.issuperset(ordered)
                ):
                    ordered = sorted(members)
                kept[g] = ordered
                # a copy, so a caller that changes its list leaves this one alone
                groups[g] = ordered.copy()
            else:
                # sorted even when empty: a bare set reaching the writer raises
                # TypeError in both orjson and the stdlib fallback, so the old
                # empty-set passthrough was a latent save crash
                groups[g] = sorted(members, key=str)
        self._sorted = kept
        return groups
    
    def getGroupList(self) -> list:
        """Get a list of groups."""
        return list(self.groups.keys())
    
    def getObjectList(self) -> list:
        """Get a list of objects."""
        return list(self.objects.keys())
    
    def merge(self, other, regex_filters=[], group_filters=[]):
        """Merge other object group dict into self."""
        
        for obj in other.getObjectList():
            
            if self.contain_type == "objects" and obj not in self.series.data["objects"]:
                continue
            
            elif self.contain_type == "ztraces" and obj not in self.series.ztraces:
                continue
            
            if passesFilters(obj, regex_filters):
                
                for group in other.getObjectGroups(obj):
                    
                    if group_filters and group not in group_filters:
                        continue
                    
                    self.add(group, obj)
    
    def copy(self):
        """Return a copy of the two-way dict."""
        return ObjGroupDict(self.series, self.contain_type, self.groups.copy())
    
