import os

from PyReconstruct.modules.datatypes import Series, Transform
from PyReconstruct.modules.constants import getDateTime


class TransformImportError(Exception):
    """A transforms file that cannot be imported. The message is for the user."""


class AlignmentExistsError(TransformImportError):
    """Importing would replace an existing alignment without permission."""


def transformImportAlignment(series, path, overwrite=False):
    """Name an imported alignment, requiring permission to replace one."""
    fname = os.path.splitext(os.path.basename(path))[0]
    date, _ = getDateTime()
    name = f"{fname}-{date}"
    if name in series.alignments and not overwrite:
        raise AlignmentExistsError(f"Alignment '{name}' already exists.")
    return name


def importTransforms(series : Series, tforms_fp : str, series_states=None, log_event=True, *, overwrite=False):
        """Import transforms from a text file.
        
            Params:
                series (Series): the series to import transforms to
                tforms_fp (str): the file path for the transforms file
                series_states (SereisStates): series states object from GUI
        """
        # read through file
        with open(tforms_fp, "r") as f:
            lines = f.readlines()
        tforms = {}
        for line_num, line in enumerate(lines, start=1):
            nums = line.split()
            if not nums:
                continue  # a blank line, such as an extra newline at the end
            try:
                if len(nums) != 7:
                    raise ValueError
                section_num = int(nums[0])
                tform = [float(n) for n in nums[1:]]
            except ValueError:
                raise TransformImportError(
                    f"Line {line_num} is not a section number followed by "
                    "six transform numbers."
                )
            if section_num not in series.sections:
                raise TransformImportError(
                    f"Line {line_num} is for section {section_num}, "
                    "which is not in this series."
                )
            # Validate in series units before saving any section.
            mag = series.loadSection(section_num).mag
            tform[2] *= mag
            tform[5] *= mag
            transform = Transform(tform)
            if not transform.isInvertible():
                raise TransformImportError(
                    f"Line {line_num} does not contain a finite, invertible transform."
                )
            tforms[section_num] = transform
        if not tforms:
            raise TransformImportError("The file has no transforms.")
        
        # set tforms
        new_alignment_name = transformImportAlignment(series, tforms_fp, overwrite)
        for section_num, section in series.enumerateSections(
            message="Importing transforms...",
            series_states=series_states,
            breakable=False,
            writes_after=True,
        ):
            if section_num in tforms:
                tform = tforms[section_num]
            else:
                tform = section.tform.copy()
            section.setAlignmentTransform(new_alignment_name, tform)
            section.save()
        series.alignment = new_alignment_name
        series.save()
        
        # log event
        if log_event:
             series.addLog(None, None, f"Import transforms to alignment {series.alignment}")
