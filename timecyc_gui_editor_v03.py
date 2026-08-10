#!/usr/bin/env python3
"""
GTA San Andreas timecyc.dat GUI editor v0.3
Pure Python / stdlib only. Uses tkinter, which ships with normal CPython builds.

Run:
    python timecyc_gui_editor_v03.py
    python timecyc_gui_editor_v03.py path\to\timecyc.dat

CLI conversion shortcuts:
    python timecyc_gui_editor_v03.py --to-24 input.dat timecyc_24h.dat
    python timecyc_gui_editor_v03.py --to-8  input_24h.dat timecyc.dat

v0.3:
- Opens/edits vanilla 8-slot SA timecyc rows with 51 values.
- Opens/edits 24h rows with 52 values, including DirMult.
- Export current file 8-slot -> 24h.
- Export current file 24h -> 8-slot.
- Keeps normal edit/save path comment-preserving.
- Conversion exports rebuild clean formatted files, because row counts/headers change.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk


APP_TITLE = "SA timecyc.dat Editor v0.3"
LEGACY_TOKEN_COUNT = 51
H24_TOKEN_COUNT = 52
KNOWN_TOKEN_COUNTS = {LEGACY_TOKEN_COUNT, H24_TOKEN_COUNT}
DEFAULT_8H_OUTPUT = "timecyc.dat"
DEFAULT_24H_OUTPUT = "timecyc_24h.dat"

TIME_ORDER_8 = ["Midnight", "5AM", "6AM", "7AM", "Midday", "7PM", "8PM", "10PM"]
TIME_ORDER_24 = [
    "Midnight", "1AM", "2AM", "3AM", "4AM", "5AM", "6AM", "7AM",
    "8AM", "9AM", "10AM", "11AM", "Midday", "1PM", "2PM", "3PM",
    "4PM", "5PM", "6PM", "7PM", "8PM", "9PM", "10PM", "11PM",
]
KNOWN_TIME_LABELS = set(TIME_ORDER_8) | set(TIME_ORDER_24)
SECTION_RE = re.compile(r"^/{8,}\s*(.*?)\s*$")


@dataclass
class GroupDef:
    name: str
    start: int
    count: int
    components: Tuple[str, ...]
    desc: str = ""
    color_offsets: Optional[Tuple[int, int, int]] = None


# 24h field definition. The first 51 values are the normal SA layout;
# the 52nd value is the DirMult extension.
FIELDDEF_52: List[Tuple[str, str]] = [
    ("Amb", "RGB"),
    ("Amb_Obj", "RGB"),
    ("Dir", "RGB"),
    ("Sky top", "RGB"),
    ("Sky bot", "RGB"),
    ("SunCore", "RGB"),
    ("SunCorona", "RGB"),
    ("SunSz", "float"),
    ("SprSz", "float"),
    ("SprBght", "float"),
    ("Shdw", "int"),
    ("LightShd", "int"),
    ("PoleShd", "int"),
    ("FarClp", "float"),
    ("FogSt", "float"),
    ("LightOnGround", "float"),
    ("LowCloudsRGB", "RGB"),
    ("BottomCloudRGB", "RGB"),
    ("WaterRGBA", "RGBA"),
    ("Alpha1", "int"),
    ("RGB1", "RGB"),
    ("Alpha2", "int"),
    ("RGB2", "RGB"),
    ("CloudAlpha", "int"),
    ("IntensityLimit", "int"),
    ("WaterFogAlpha", "int"),
    ("DirMult", "float"),
]
FIELD_NAMES_52 = [name for name, _kind in FIELDDEF_52]
FIELDDEF_51 = FIELDDEF_52[:-1]
FIELD_NAMES_51 = FIELD_NAMES_52[:-1]
FIELD_COUNTS_52 = [3 if kind == "RGB" else 4 if kind == "RGBA" else 1 for _name, kind in FIELDDEF_52]
FIELD_COUNTS_51 = FIELD_COUNTS_52[:-1]

FIELD_STARTS_52: Dict[str, int] = {}
_pos = 0
for _name, _kind in FIELDDEF_52:
    FIELD_STARTS_52[_name] = _pos
    _pos += 3 if _kind == "RGB" else 4 if _kind == "RGBA" else 1

SA51_GROUPS: List[GroupDef] = [
    GroupDef("Amb", 0, 3, ("R", "G", "B"), "Ambient color on static map/world geometry.", (0, 1, 2)),
    GroupDef("Amb_Obj", 3, 3, ("R", "G", "B"), "Ambient light on dynamic objects: peds, vehicles, props.", (0, 1, 2)),
    GroupDef("Dir", 6, 3, ("R", "G", "B"), "Direct light color.", (0, 1, 2)),
    GroupDef("Sky top", 9, 3, ("R", "G", "B"), "Top sky gradient color.", (0, 1, 2)),
    GroupDef("Sky bot", 12, 3, ("R", "G", "B"), "Bottom sky gradient / fog-related color.", (0, 1, 2)),
    GroupDef("SunCore", 15, 3, ("R", "G", "B"), "Sun core sprite color.", (0, 1, 2)),
    GroupDef("SunCorona", 18, 3, ("R", "G", "B"), "Sun corona sprite color.", (0, 1, 2)),
    GroupDef("SunSz", 21, 1, ("value",), "Sun corona size scalar."),
    GroupDef("SprSz", 22, 1, ("value",), "Sun core sprite size scalar."),
    GroupDef("SprBght", 23, 1, ("value",), "Sprite brightness scalar."),
    GroupDef("Shdw", 24, 1, ("alpha",), "Ped / vehicle / lamp shadow intensity."),
    GroupDef("LightShd", 25, 1, ("alpha",), "Traffic signal / lamp post cast-light alpha."),
    GroupDef("PoleShd", 26, 1, ("alpha",), "Lamppost shadow alpha."),
    GroupDef("FarClp", 27, 1, ("distance",), "Far clipping distance / visibility range."),
    GroupDef("FogSt", 28, 1, ("distance",), "Fog start distance."),
    GroupDef("LightOnGround", 29, 1, ("value",), "Light-on-ground scalar."),
    GroupDef("LowCloudsRGB", 30, 3, ("R", "G", "B"), "Low thin cloud color.", (0, 1, 2)),
    GroupDef("BottomCloudRGB", 33, 3, ("R", "G", "B"), "Underside color for larger clouds.", (0, 1, 2)),
    GroupDef("WaterRGBA", 36, 4, ("R", "G", "B", "A"), "Water color multiplier and alpha.", (0, 1, 2)),
    GroupDef("Alpha1", 40, 1, ("A",), "Color correction / post-FX alpha 1."),
    GroupDef("RGB1", 41, 3, ("R", "G", "B"), "Color correction / post-FX color 1.", (0, 1, 2)),
    GroupDef("Alpha2", 44, 1, ("A",), "Color correction / post-FX alpha 2."),
    GroupDef("RGB2", 45, 3, ("R", "G", "B"), "Color correction / post-FX color 2.", (0, 1, 2)),
    GroupDef("CloudAlpha", 48, 1, ("A",), "Cloud alpha."),
    GroupDef("IntensityLimit", 49, 1, ("value",), "Brightness/intensity clamp."),
    GroupDef("WaterFogAlpha", 50, 1, ("A",), "Water fog alpha."),
]
SA52_GROUPS = SA51_GROUPS + [
    GroupDef("DirMult", 51, 1, ("value",), "DirMult extension value used by 24h timecyc builds."),
]

DEFAULT_BY_FIELD: Dict[str, object] = {
    "RGB": [0, 0, 0],
    "RGBA": [0, 0, 0, 255],
    "int": 0,
    "float": 1.0,
}
FIELD_DEFAULTS: Dict[str, object] = {name: DEFAULT_BY_FIELD[kind] for name, kind in FIELDDEF_52}
FIELD_DEFAULTS.update({
    "Dir": [255, 255, 255],
    "FarClp": 400.0,
    "FogSt": 100.0,
    "WaterRGBA": [85, 85, 65, 192],
    "Alpha1": 255,
    "Alpha2": 255,
    "DirMult": 1.0,
})


@dataclass
class TimeRow:
    section: str
    time_label: str
    line_index: int
    tokens: List[str]
    original_line: str
    dirty: bool = False

    @property
    def token_count(self) -> int:
        return len(self.tokens)


@dataclass
class Section:
    name: str
    rows: List[TimeRow] = field(default_factory=list)


class TimecycDocument:
    def __init__(self) -> None:
        self.path: Optional[Path] = None
        self.lines: List[str] = []
        self.sections: List[Section] = []
        self.row_by_line: Dict[int, TimeRow] = {}
        self.newline: str = "\n"
        self.had_trailing_newline: bool = False

    def clear(self) -> None:
        self.__init__()

    @staticmethod
    def _is_numeric_line(stripped: str) -> bool:
        if not stripped or stripped.startswith("//"):
            return False
        parts = stripped.split()
        if not parts:
            return False
        try:
            for part in parts:
                float(part)
            return True
        except ValueError:
            return False

    @staticmethod
    def _clean_comment(stripped: str) -> str:
        return stripped.lstrip("/").strip()

    def load(self, path: str | os.PathLike[str]) -> None:
        with Path(path).open("r", encoding="utf-8", errors="replace", newline="") as f:
            raw = f.read()
        self._load_raw(raw, path=Path(path))

    def load_text(self, raw: str, path: Optional[str | os.PathLike[str]] = None) -> None:
        self._load_raw(raw, path=Path(path) if path else None)

    def _load_raw(self, raw: str, path: Optional[Path]) -> None:
        self.clear()
        self.path = path
        self.newline = "\r\n" if "\r\n" in raw else "\n"
        self.had_trailing_newline = raw.endswith(("\n", "\r"))
        self.lines = raw.splitlines()

        current: Optional[Section] = None
        pending_time: Optional[str] = None
        loose_counter = 0

        def ensure_section(name: str) -> Section:
            nonlocal current
            for section in self.sections:
                if section.name == name:
                    current = section
                    return section
            section = Section(name=name)
            self.sections.append(section)
            current = section
            return section

        for i, line in enumerate(self.lines):
            stripped = line.strip()

            if stripped.startswith("//"):
                sec = SECTION_RE.match(stripped)
                if sec:
                    name = sec.group(1).strip() or f"Section {len(self.sections) + 1}"
                    ensure_section(name)
                    pending_time = None
                    continue

                comment = self._clean_comment(stripped)
                if comment in KNOWN_TIME_LABELS:
                    pending_time = comment
                elif comment and not comment.lower().startswith("amb"):
                    # Some custom files can use nonstandard labels. Keep short comments as row labels.
                    if len(comment) <= 32 and "\t" not in comment:
                        pending_time = comment
                continue

            if self._is_numeric_line(stripped):
                if current is None:
                    current = ensure_section("Loose numeric rows")
                tokens = stripped.split()
                loose_counter += 1
                label = pending_time or f"Row {loose_counter}"
                row = TimeRow(
                    section=current.name,
                    time_label=label,
                    line_index=i,
                    tokens=tokens,
                    original_line=line,
                )
                current.rows.append(row)
                self.row_by_line[i] = row
                pending_time = None

        self._normalize_generic_time_labels()

    def _normalize_generic_time_labels(self) -> None:
        for section in self.sections:
            if len(section.rows) == 8:
                order = TIME_ORDER_8
            elif len(section.rows) == 24:
                order = TIME_ORDER_24
            else:
                continue
            for idx, row in enumerate(section.rows):
                if row.time_label.startswith("Row ") or row.time_label not in KNOWN_TIME_LABELS:
                    row.time_label = order[idx]

    def save(self, path: str | os.PathLike[str], make_backup: bool = True) -> None:
        out_path = Path(path)
        if out_path.exists() and make_backup:
            backup = out_path.with_suffix(out_path.suffix + ".bak")
            try:
                shutil.copy2(out_path, backup)
            except OSError as exc:
                raise OSError(f"Could not create backup: {backup}\n{exc}") from exc

        out_lines: List[str] = []
        for i, line in enumerate(self.lines):
            row = self.row_by_line.get(i)
            if row is not None and row.dirty:
                out_lines.append(format_tokens(row.tokens))
            else:
                out_lines.append(line)

        raw = self.newline.join(out_lines)
        if self.had_trailing_newline:
            raw += self.newline
        with out_path.open("w", encoding="utf-8", errors="replace", newline="") as f:
            f.write(raw)
        self.path = out_path

        self.lines = raw.splitlines()
        for line_index, row in self.row_by_line.items():
            if line_index < len(self.lines):
                row.original_line = self.lines[line_index]
            row.dirty = False

    def dirty_rows(self) -> List[TimeRow]:
        return [row for section in self.sections for row in section.rows if row.dirty]

    def all_rows(self) -> List[TimeRow]:
        return [row for section in self.sections for row in section.rows]

    def detected_format(self) -> str:
        row_counts = [len(section.rows) for section in self.sections if section.rows]
        token_counts = [row.token_count for row in self.all_rows()]
        rows8 = sum(1 for count in row_counts if count == 8)
        rows24 = sum(1 for count in row_counts if count == 24)
        tok51 = sum(1 for count in token_counts if count == 51)
        tok52 = sum(1 for count in token_counts if count == 52)
        odd = len(token_counts) - tok51 - tok52
        if rows24 >= rows8 and tok52 >= tok51 and rows24:
            base = "24h"
        elif rows8:
            base = "8-slot"
        else:
            base = "unknown/mixed"
        if odd:
            base += f" ({odd} malformed row(s))"
        return base


def format_tokens(tokens: Sequence[str]) -> str:
    if len(tokens) == LEGACY_TOKEN_COUNT:
        counts = FIELD_COUNTS_51
    elif len(tokens) == H24_TOKEN_COUNT:
        counts = FIELD_COUNTS_52
    else:
        return " ".join(tokens)
    chunks: List[str] = []
    pos = 0
    for size in counts:
        chunks.append(" ".join(tokens[pos : pos + size]))
        pos += size
    return "\t".join(chunks)


def safe_int_token(value: str, fallback: int = 0) -> int:
    try:
        return max(0, min(255, int(round(float(value)))))
    except ValueError:
        return fallback


def groups_for_row(row: TimeRow) -> List[GroupDef]:
    if row.token_count == LEGACY_TOKEN_COUNT:
        return SA51_GROUPS
    if row.token_count == H24_TOKEN_COUNT:
        return SA52_GROUPS
    return [
        GroupDef(
            name=f"Raw column {idx + 1:02d}",
            start=idx,
            count=1,
            components=("value",),
            desc="Raw fallback because this row does not have the normal 51/52 SA values.",
        )
        for idx in range(row.token_count)
    ]


def _default_value_for(name: str) -> object:
    value = FIELD_DEFAULTS.get(name, 0)
    if isinstance(value, list):
        return list(value)
    return value


def row_to_dict(tokens: Sequence[str]) -> Dict[str, object]:
    """Parse a 51/52-ish row to typed fields. Missing values fall back safely."""
    out: Dict[str, object] = {}
    pos = 0
    for name, kind in FIELDDEF_52:
        if kind == "RGB":
            vals: List[int] = []
            for off in range(3):
                try:
                    vals.append(int(float(tokens[pos + off])))
                except (IndexError, ValueError):
                    vals.append(int(_default_value_for(name)[off] if isinstance(_default_value_for(name), list) else 0))
            out[name] = vals
            pos += 3
        elif kind == "RGBA":
            vals = []
            for off in range(4):
                try:
                    vals.append(int(float(tokens[pos + off])))
                except (IndexError, ValueError):
                    default = _default_value_for(name)
                    vals.append(int(default[off] if isinstance(default, list) else 0))
            out[name] = vals
            pos += 4
        elif kind == "int":
            try:
                out[name] = int(float(tokens[pos]))
            except (IndexError, ValueError):
                out[name] = int(_default_value_for(name))
            pos += 1
        elif kind == "float":
            try:
                out[name] = float(tokens[pos])
            except (IndexError, ValueError):
                out[name] = float(_default_value_for(name))
            pos += 1
    return out


def dict_to_tokens(fields: Dict[str, object], token_count: int) -> List[str]:
    fielddef = FIELDDEF_52 if token_count == H24_TOKEN_COUNT else FIELDDEF_51
    out: List[str] = []
    for name, kind in fielddef:
        value = fields.get(name, _default_value_for(name))
        if kind in {"RGB", "RGBA"}:
            assert isinstance(value, list)
            out.extend(str(int(v)) for v in value)
        elif kind == "int":
            out.append(str(int(float(value))))
        else:
            v = float(value)
            # Keep integer-looking floats compact, otherwise use two decimals like the sample converter.
            if abs(v - round(v)) < 0.000001:
                out.append(f"{v:.1f}" if name == "DirMult" else str(int(round(v))))
            else:
                out.append(f"{v:.2f}".rstrip("0").rstrip("."))
    return out


def normalize_tokens(tokens: Sequence[str], target_count: int) -> List[str]:
    if len(tokens) == target_count:
        return list(tokens)
    if target_count == H24_TOKEN_COUNT and len(tokens) == LEGACY_TOKEN_COUNT:
        return list(tokens) + ["1.0"]
    if target_count == LEGACY_TOKEN_COUNT and len(tokens) == H24_TOKEN_COUNT:
        return list(tokens[:LEGACY_TOKEN_COUNT])
    # Best-effort parse/default. This avoids crashing on broken rows, but still reports warnings.
    return dict_to_tokens(row_to_dict(tokens), target_count)


def interpolate_dict(a: Dict[str, object], b: Dict[str, object], factor: float) -> Dict[str, object]:
    out: Dict[str, object] = {}
    for name, kind in FIELDDEF_52:
        av = a.get(name, _default_value_for(name))
        bv = b.get(name, _default_value_for(name))
        if kind in {"RGB", "RGBA"}:
            assert isinstance(av, list) and isinstance(bv, list)
            out[name] = [int((1.0 - factor) * float(x) + factor * float(y)) for x, y in zip(av, bv)]
        elif kind == "int":
            out[name] = int((1.0 - factor) * float(av) + factor * float(bv))
        else:
            out[name] = round((1.0 - factor) * float(av) + factor * float(bv), 2)
    return out


def make_24h_rows(rows8: Sequence[Sequence[str]]) -> List[List[str]]:
    rows = [row_to_dict(normalize_tokens(row, H24_TOKEN_COUNT)) for row in rows8]
    out: List[Dict[str, object]] = []
    out.append(rows[0])
    out += [interpolate_dict(rows[0], rows[1], i / 5.0) for i in range(1, 5)]
    out.append(rows[1])
    out.append(rows[2])
    out.append(rows[3])
    out += [interpolate_dict(rows[3], rows[4], i / 5.0) for i in range(1, 5)]
    out.append(rows[4])
    out += [interpolate_dict(rows[4], rows[5], i / 7.0) for i in range(1, 7)]
    out.append(rows[5])
    out.append(rows[6])
    out.append(interpolate_dict(rows[6], rows[7], 0.5))
    out.append(rows[7])
    out.append(interpolate_dict(rows[7], rows[0], 0.5))
    return [dict_to_tokens(row, H24_TOKEN_COUNT) for row in out]


def make_8h_rows(rows24: Sequence[Sequence[str]]) -> List[List[str]]:
    # Exact canonical slots used by SA's 8-slot file.
    keep = [0, 5, 6, 7, 12, 19, 20, 22]
    return [normalize_tokens(rows24[i], LEGACY_TOKEN_COUNT) for i in keep]


def grouped_fields(tokens: Sequence[str], token_count: int) -> List[str]:
    counts = FIELD_COUNTS_52 if token_count == H24_TOKEN_COUNT else FIELD_COUNTS_51
    fields: List[str] = []
    pos = 0
    for count in counts:
        fields.append(" ".join(tokens[pos : pos + count]))
        pos += count
    return fields


def build_timecyc_text(section_rows: Sequence[Tuple[str, List[List[str]]]], token_count: int, newline: str = "\n") -> str:
    time_order = TIME_ORDER_24 if len(section_rows[0][1]) == 24 else TIME_ORDER_8
    field_names = FIELD_NAMES_52 if token_count == H24_TOKEN_COUNT else FIELD_NAMES_51

    grouped_by_section: List[Tuple[str, List[List[str]]]] = []
    all_grouped_rows: List[List[str]] = []
    for name, rows in section_rows:
        grouped_rows = [grouped_fields(row, token_count) for row in rows]
        grouped_by_section.append((name, grouped_rows))
        all_grouped_rows.extend(grouped_rows)

    widths = [len(name) for name in field_names]
    for grouped in all_grouped_rows:
        for idx, value in enumerate(grouped):
            widths[idx] = max(widths[idx], len(value))

    def header_line() -> str:
        return "// " + "    ".join(name.ljust(widths[idx]) for idx, name in enumerate(field_names))

    def row_line(grouped: List[str]) -> str:
        return "   " + "    ".join(value.rjust(widths[idx]) for idx, value in enumerate(grouped))

    out: List[str] = []
    for section_name, grouped_rows in grouped_by_section:
        out.append("//")
        out.append("/////////////////////////////////////////// " + section_name)
        out.append("//")
        for idx, grouped in enumerate(grouped_rows):
            if idx == 0 or (len(grouped_rows) == 24 and idx == 12):
                out.append(header_line())
            out.append("// " + time_order[idx])
            out.append(row_line(grouped))
    return newline.join(out) + newline


def convert_document(doc: TimecycDocument, target: str) -> Tuple[str, List[str]]:
    if target not in {"24", "8"}:
        raise ValueError("target must be '24' or '8'")
    if not doc.sections:
        raise ValueError("No timecyc sections loaded.")

    warnings: List[str] = []
    converted: List[Tuple[str, List[List[str]]]] = []
    for section in doc.sections:
        rows = section.rows
        bad_rows = [row for row in rows if row.token_count not in KNOWN_TOKEN_COUNTS]
        for row in bad_rows:
            warnings.append(
                f"{section.name} / {row.time_label}: {row.token_count} values; converted with best-effort defaults."
            )

        if target == "24":
            if len(rows) == 8:
                converted_rows = make_24h_rows([row.tokens for row in rows])
            elif len(rows) == 24:
                converted_rows = [normalize_tokens(row.tokens, H24_TOKEN_COUNT) for row in rows]
            else:
                raise ValueError(f"Section {section.name!r} has {len(rows)} rows; expected 8 or 24.")
            converted.append((section.name, converted_rows))
        else:
            if len(rows) == 24:
                converted_rows = make_8h_rows([row.tokens for row in rows])
            elif len(rows) == 8:
                converted_rows = [normalize_tokens(row.tokens, LEGACY_TOKEN_COUNT) for row in rows]
            else:
                raise ValueError(f"Section {section.name!r} has {len(rows)} rows; expected 8 or 24.")
            converted.append((section.name, converted_rows))

    token_count = H24_TOKEN_COUNT if target == "24" else LEGACY_TOKEN_COUNT
    return build_timecyc_text(converted, token_count, newline=doc.newline), warnings


class TimecycEditor(tk.Tk):
    def __init__(self, initial_path: Optional[str] = None) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1210x780")
        self.minsize(1000, 640)

        self.doc = TimecycDocument()
        self.current_section_index: Optional[int] = None
        self.current_row: Optional[TimeRow] = None
        self.current_group: Optional[GroupDef] = None
        self.clipboard_tokens: Optional[List[str]] = None
        self.value_entries: List[tk.Entry] = []
        self.backup_var = tk.BooleanVar(value=True)
        self._loading_ui = False

        self._build_menu()
        self._build_layout()
        self._bind_shortcuts()

        if initial_path:
            try:
                self.open_file(initial_path)
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror("Open failed", str(exc))
        else:
            self.set_status("Open a timecyc.dat to start.")

    def _build_menu(self) -> None:
        menubar = tk.Menu(self)

        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="Open...", accelerator="Ctrl+O", command=self.ask_open)
        file_menu.add_separator()
        file_menu.add_command(label="Save", accelerator="Ctrl+S", command=self.save_file)
        file_menu.add_command(label="Save As...", accelerator="Ctrl+Shift+S", command=self.save_file_as)
        file_menu.add_checkbutton(label="Create .bak on save", variable=self.backup_var)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.destroy)
        menubar.add_cascade(label="File", menu=file_menu)

        edit_menu = tk.Menu(menubar, tearoff=False)
        edit_menu.add_command(label="Copy current row", accelerator="Ctrl+Shift+C", command=self.copy_current_row)
        edit_menu.add_command(label="Paste row values", accelerator="Ctrl+Shift+V", command=self.paste_current_row)
        edit_menu.add_separator()
        edit_menu.add_command(label="Revert current row", command=self.revert_current_row)
        menubar.add_cascade(label="Edit", menu=edit_menu)

        conv_menu = tk.Menu(menubar, tearoff=False)
        conv_menu.add_command(label="Export to 24h...", command=lambda: self.export_conversion("24"))
        conv_menu.add_command(label="Export to 8-slot...", command=lambda: self.export_conversion("8"))
        conv_menu.add_separator()
        conv_menu.add_command(label="Auto-export opposite format...", command=self.export_opposite_format)
        menubar.add_cascade(label="Conversion", menu=conv_menu)

        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label="About", command=self.show_about)
        menubar.add_cascade(label="Help", menu=help_menu)
        self.config(menu=menubar)

    def _build_layout(self) -> None:
        root = ttk.Frame(self, padding=8)
        root.pack(fill=tk.BOTH, expand=True)

        left = ttk.Frame(root, width=310)
        left.pack(side=tk.LEFT, fill=tk.Y)
        left.pack_propagate(False)

        file_box = ttk.LabelFrame(left, text="File")
        file_box.pack(fill=tk.X, pady=(0, 8))
        self.file_label = ttk.Label(file_box, text="No file loaded", wraplength=275)
        self.file_label.pack(fill=tk.X, padx=8, pady=(8, 4))
        self.format_label = ttk.Label(file_box, text="Format: —")
        self.format_label.pack(fill=tk.X, padx=8, pady=(0, 4))
        btn_row = ttk.Frame(file_box)
        btn_row.pack(fill=tk.X, padx=8, pady=(0, 8))
        ttk.Button(btn_row, text="Open", command=self.ask_open).pack(side=tk.LEFT)
        ttk.Button(btn_row, text="Save", command=self.save_file).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_row, text="Save As", command=self.save_file_as).pack(side=tk.LEFT)

        conv_box = ttk.LabelFrame(left, text="Conversion")
        conv_box.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(conv_box, text="8-slot → 24h", command=lambda: self.export_conversion("24")).pack(fill=tk.X, padx=8, pady=(8, 4))
        ttk.Button(conv_box, text="24h → 8-slot", command=lambda: self.export_conversion("8")).pack(fill=tk.X, padx=8, pady=(0, 8))

        sec_box = ttk.LabelFrame(left, text="Weather / EXTRACOLOUR sections")
        sec_box.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
        self.section_list = tk.Listbox(sec_box, exportselection=False)
        sec_scroll = ttk.Scrollbar(sec_box, orient=tk.VERTICAL, command=self.section_list.yview)
        self.section_list.config(yscrollcommand=sec_scroll.set)
        self.section_list.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0), pady=8)
        sec_scroll.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 8), pady=8)
        self.section_list.bind("<<ListboxSelect>>", self.on_section_select)

        time_box = ttk.LabelFrame(left, text="Time slot")
        time_box.pack(fill=tk.X)
        self.time_list = tk.Listbox(time_box, exportselection=False, height=10)
        self.time_list.pack(fill=tk.X, padx=8, pady=8)
        self.time_list.bind("<<ListboxSelect>>", self.on_time_select)

        right = ttk.Frame(root)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(10, 0))

        topbar = ttk.Frame(right)
        topbar.pack(fill=tk.X, pady=(0, 6))
        self.row_title = ttk.Label(topbar, text="No row selected", font=("Segoe UI", 11, "bold"))
        self.row_title.pack(side=tk.LEFT)
        ttk.Button(topbar, text="← Prev", command=lambda: self.step_time(-1)).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(topbar, text="Next →", command=lambda: self.step_time(1)).pack(side=tk.RIGHT)

        warn_frame = ttk.Frame(right)
        warn_frame.pack(fill=tk.X)
        self.warning_label = ttk.Label(warn_frame, text="", foreground="#9a4d00", wraplength=850)
        self.warning_label.pack(anchor=tk.W)

        columns = ("start", "values", "hex", "desc")
        self.tree = ttk.Treeview(right, columns=columns, show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="Field")
        self.tree.heading("start", text="Col")
        self.tree.heading("values", text="Values")
        self.tree.heading("hex", text="Color")
        self.tree.heading("desc", text="Meaning")
        self.tree.column("#0", width=180, minwidth=130, stretch=False)
        self.tree.column("start", width=58, minwidth=48, stretch=False, anchor=tk.CENTER)
        self.tree.column("values", width=240, minwidth=150, stretch=False)
        self.tree.column("hex", width=90, minwidth=70, stretch=False)
        self.tree.column("desc", width=470, minwidth=220, stretch=True)
        yscroll = ttk.Scrollbar(right, orient=tk.VERTICAL, command=self.tree.yview)
        xscroll = ttk.Scrollbar(right, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self.tree.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        yscroll.place(in_=self.tree, relx=1.0, rely=0, relheight=1.0, anchor="ne")
        xscroll.pack(fill=tk.X)
        self.tree.bind("<<TreeviewSelect>>", self.on_group_select)
        self.tree.bind("<Double-1>", lambda _event: self.focus_first_entry())

        editor = ttk.LabelFrame(right, text="Selected field editor")
        editor.pack(fill=tk.X, pady=(8, 0))
        self.editor_title = ttk.Label(editor, text="Pick a field group above.")
        self.editor_title.pack(anchor=tk.W, padx=8, pady=(8, 4))
        self.entry_frame = ttk.Frame(editor)
        self.entry_frame.pack(fill=tk.X, padx=8, pady=(0, 8))
        editor_buttons = ttk.Frame(editor)
        editor_buttons.pack(fill=tk.X, padx=8, pady=(0, 8))
        self.apply_button = ttk.Button(editor_buttons, text="Apply field", command=self.apply_current_group, state=tk.DISABLED)
        self.apply_button.pack(side=tk.LEFT)
        self.color_button = ttk.Button(editor_buttons, text="Pick color...", command=self.pick_color, state=tk.DISABLED)
        self.color_button.pack(side=tk.LEFT, padx=4)
        ttk.Button(editor_buttons, text="Copy row", command=self.copy_current_row).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(editor_buttons, text="Paste row", command=self.paste_current_row).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(editor_buttons, text="Revert row", command=self.revert_current_row).pack(side=tk.RIGHT)

        status_frame = ttk.Frame(self)
        status_frame.pack(fill=tk.X, side=tk.BOTTOM)
        self.status = ttk.Label(status_frame, text="", anchor=tk.W)
        self.status.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8, pady=4)

    def _bind_shortcuts(self) -> None:
        self.bind_all("<Control-o>", lambda _e: self.ask_open())
        self.bind_all("<Control-s>", lambda _e: self.save_file())
        self.bind_all("<Control-S>", lambda _e: self.save_file_as())
        self.bind_all("<Control-Shift-C>", lambda _e: self.copy_current_row())
        self.bind_all("<Control-Shift-V>", lambda _e: self.paste_current_row())

    def set_status(self, text: str) -> None:
        self.status.config(text=text)

    def ask_open(self) -> None:
        path = filedialog.askopenfilename(
            title="Open timecyc.dat",
            filetypes=[("DAT files", "*.dat"), ("All files", "*.*")],
        )
        if path:
            self.open_file(path)

    def open_file(self, path: str) -> None:
        self.doc.load(path)
        self.file_label.config(text=str(self.doc.path))
        self.format_label.config(text=f"Format: {self.doc.detected_format()}")
        self.populate_sections()
        self.set_status(f"Loaded {self.doc.path.name}: {self._row_count_note()}")

    def _row_count_note(self) -> str:
        rows = self.doc.all_rows()
        odd = [row for row in rows if row.token_count not in KNOWN_TOKEN_COUNTS]
        counts = sorted({len(section.rows) for section in self.doc.sections if section.rows})
        count_desc = "/".join(str(c) for c in counts) + " rows/section" if counts else "no rows"
        if odd:
            return f"{len(rows)} editable rows, {count_desc}, {len(odd)} malformed row(s)"
        return f"{len(rows)} editable rows, {count_desc}"

    def populate_sections(self) -> None:
        self._loading_ui = True
        self.section_list.delete(0, tk.END)
        for section in self.doc.sections:
            odd = sum(1 for row in section.rows if row.token_count not in KNOWN_TOKEN_COUNTS)
            suffix = f"  [{len(section.rows)}]"
            if odd:
                suffix += f"  !{odd}"
            self.section_list.insert(tk.END, section.name + suffix)
        self.time_list.delete(0, tk.END)
        self.clear_tree()
        self.current_section_index = None
        self.current_row = None
        self._loading_ui = False
        if self.doc.sections:
            self.section_list.selection_set(0)
            self.on_section_select()

    def on_section_select(self, _event: Optional[tk.Event] = None) -> None:
        if self._loading_ui:
            return
        selection = self.section_list.curselection()
        if not selection:
            return
        index = int(selection[0])
        self.current_section_index = index
        section = self.doc.sections[index]
        self.time_list.delete(0, tk.END)
        for row in section.rows:
            dirty = " *" if row.dirty else ""
            warn = " !" if row.token_count not in KNOWN_TOKEN_COUNTS else ""
            self.time_list.insert(tk.END, f"{row.time_label}{dirty}{warn}")
        if section.rows:
            self.time_list.selection_set(0)
            self.on_time_select()
        else:
            self.current_row = None
            self.clear_tree()

    def on_time_select(self, _event: Optional[tk.Event] = None) -> None:
        if self.current_section_index is None:
            return
        selection = self.time_list.curselection()
        if not selection:
            return
        section = self.doc.sections[self.current_section_index]
        row = section.rows[int(selection[0])]
        self.load_row(row)

    def load_row(self, row: TimeRow) -> None:
        self.current_row = row
        dirty = "  [modified]" if row.dirty else ""
        kind = "51 8-slot" if row.token_count == 51 else "52 24h" if row.token_count == 52 else f"{row.token_count} raw"
        self.row_title.config(text=f"{row.section} / {row.time_label} — line {row.line_index + 1} — {kind}{dirty}")
        if row.token_count in KNOWN_TOKEN_COUNTS:
            self.warning_label.config(text="")
        else:
            self.warning_label.config(
                text=(
                    f"Nonstandard row: this line has {row.token_count} values, expected 51 or 52. "
                    "Showing raw columns so the editor will not mis-label shifted fields. "
                    "Conversion can still export it with best-effort defaults, but inspect that row manually."
                )
            )
        self.populate_tree(row)

    def clear_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.row_title.config(text="No row selected")
        self.warning_label.config(text="")
        self.clear_entry_editor()

    def populate_tree(self, row: TimeRow) -> None:
        self.tree.delete(*self.tree.get_children())
        for group in groups_for_row(row):
            values = row.tokens[group.start : group.start + group.count]
            hex_text = self.group_hex(group, values)
            col_range = str(group.start + 1) if group.count == 1 else f"{group.start + 1}-{group.start + group.count}"
            self.tree.insert(
                "",
                tk.END,
                iid=str(group.start),
                text=group.name,
                values=(col_range, " ".join(values), hex_text, group.desc),
            )
        children = self.tree.get_children()
        if children:
            self.tree.selection_set(children[0])
            self.tree.focus(children[0])
            self.on_group_select()

    def group_hex(self, group: GroupDef, values: Sequence[str]) -> str:
        if group.color_offsets is None:
            return ""
        try:
            r, g, b = [safe_int_token(values[offset]) for offset in group.color_offsets]
        except IndexError:
            return ""
        return f"#{r:02X}{g:02X}{b:02X}"

    def on_group_select(self, _event: Optional[tk.Event] = None) -> None:
        if self.current_row is None:
            return
        selected = self.tree.selection()
        if not selected:
            return
        start = int(selected[0])
        for group in groups_for_row(self.current_row):
            if group.start == start:
                self.current_group = group
                self.populate_entry_editor(group)
                return

    def clear_entry_editor(self) -> None:
        for child in self.entry_frame.winfo_children():
            child.destroy()
        self.value_entries = []
        self.current_group = None
        self.editor_title.config(text="Pick a field group above.")
        self.apply_button.config(state=tk.DISABLED)
        self.color_button.config(state=tk.DISABLED)

    def populate_entry_editor(self, group: GroupDef) -> None:
        if self.current_row is None:
            return
        for child in self.entry_frame.winfo_children():
            child.destroy()
        self.value_entries = []
        values = self.current_row.tokens[group.start : group.start + group.count]
        self.editor_title.config(text=f"{group.name} — columns {group.start + 1} to {group.start + group.count}")
        for idx, component in enumerate(group.components):
            cell = ttk.Frame(self.entry_frame)
            cell.pack(side=tk.LEFT, padx=(0, 8), pady=2)
            ttk.Label(cell, text=component).pack(anchor=tk.W)
            entry = ttk.Entry(cell, width=11)
            entry.insert(0, values[idx] if idx < len(values) else "")
            entry.pack()
            entry.bind("<Return>", lambda _e: self.apply_current_group())
            self.value_entries.append(entry)
        self.apply_button.config(state=tk.NORMAL)
        self.color_button.config(state=tk.NORMAL if group.color_offsets else tk.DISABLED)

    def focus_first_entry(self) -> None:
        if self.value_entries:
            self.value_entries[0].focus_set()
            self.value_entries[0].selection_range(0, tk.END)

    def apply_current_group(self) -> None:
        if self.current_row is None or self.current_group is None:
            return
        group = self.current_group
        new_values: List[str] = []
        for entry in self.value_entries:
            value = entry.get().strip()
            if not value:
                messagebox.showwarning("Missing value", "Empty values are not valid in timecyc.dat rows.")
                return
            try:
                float(value)
            except ValueError:
                messagebox.showwarning("Invalid value", f"Not numeric: {value}")
                return
            new_values.append(value)

        self.current_row.tokens[group.start : group.start + group.count] = new_values
        self.current_row.dirty = True
        self.refresh_current_row_ui(keep_group_start=group.start)
        self.set_status(f"Edited {self.current_row.section} / {self.current_row.time_label} / {group.name}")

    def refresh_current_row_ui(self, keep_group_start: Optional[int] = None) -> None:
        if self.current_row is None:
            return
        self.populate_tree(self.current_row)
        if keep_group_start is not None and self.tree.exists(str(keep_group_start)):
            self.tree.selection_set(str(keep_group_start))
            self.tree.focus(str(keep_group_start))
            self.on_group_select()
        self.refresh_time_list_labels()
        kind = "51 8-slot" if self.current_row.token_count == 51 else "52 24h" if self.current_row.token_count == 52 else f"{self.current_row.token_count} raw"
        self.row_title.config(
            text=f"{self.current_row.section} / {self.current_row.time_label} — line {self.current_row.line_index + 1} — {kind}"
            + ("  [modified]" if self.current_row.dirty else "")
        )
        self.format_label.config(text=f"Format: {self.doc.detected_format()}")

    def refresh_time_list_labels(self) -> None:
        if self.current_section_index is None:
            return
        current_selection = self.time_list.curselection()
        section = self.doc.sections[self.current_section_index]
        self.time_list.delete(0, tk.END)
        for row in section.rows:
            dirty = " *" if row.dirty else ""
            warn = " !" if row.token_count not in KNOWN_TOKEN_COUNTS else ""
            self.time_list.insert(tk.END, f"{row.time_label}{dirty}{warn}")
        if current_selection:
            self.time_list.selection_set(current_selection[0])

    def pick_color(self) -> None:
        if self.current_row is None or self.current_group is None or self.current_group.color_offsets is None:
            return
        group = self.current_group
        values = self.current_row.tokens[group.start : group.start + group.count]
        r, g, b = [safe_int_token(values[offset]) for offset in group.color_offsets]
        result = colorchooser.askcolor(color=f"#{r:02x}{g:02x}{b:02x}", title=f"Pick {group.name}")
        if not result or result[0] is None:
            return
        rr, gg, bb = [int(round(v)) for v in result[0]]
        for offset, value in zip(group.color_offsets, (rr, gg, bb)):
            if offset < len(self.value_entries):
                self.value_entries[offset].delete(0, tk.END)
                self.value_entries[offset].insert(0, str(value))
        self.apply_current_group()

    def copy_current_row(self) -> None:
        if self.current_row is None:
            return
        self.clipboard_tokens = list(self.current_row.tokens)
        self.set_status(f"Copied row: {self.current_row.section} / {self.current_row.time_label}")

    def paste_current_row(self) -> None:
        if self.current_row is None or self.clipboard_tokens is None:
            return
        if len(self.clipboard_tokens) != len(self.current_row.tokens):
            messagebox.showwarning(
                "Row length mismatch",
                f"Copied row has {len(self.clipboard_tokens)} values, current row has {len(self.current_row.tokens)} values.",
            )
            return
        self.current_row.tokens = list(self.clipboard_tokens)
        self.current_row.dirty = True
        self.refresh_current_row_ui()
        self.set_status(f"Pasted row values into {self.current_row.section} / {self.current_row.time_label}")

    def revert_current_row(self) -> None:
        if self.current_row is None:
            return
        if not self.current_row.dirty:
            self.set_status("Current row is already clean.")
            return
        if not messagebox.askyesno("Revert row", "Revert this row back to the loaded file values?"):
            return
        self.current_row.tokens = self.current_row.original_line.strip().split()
        self.current_row.dirty = False
        self.refresh_current_row_ui()
        self.set_status(f"Reverted {self.current_row.section} / {self.current_row.time_label}")

    def step_time(self, delta: int) -> None:
        if self.current_section_index is None:
            return
        count = self.time_list.size()
        if count == 0:
            return
        selection = self.time_list.curselection()
        index = int(selection[0]) if selection else 0
        index = max(0, min(count - 1, index + delta))
        self.time_list.selection_clear(0, tk.END)
        self.time_list.selection_set(index)
        self.time_list.see(index)
        self.on_time_select()

    def save_file(self) -> None:
        if self.doc.path is None:
            self.save_file_as()
            return
        try:
            self.doc.save(self.doc.path, make_backup=self.backup_var.get())
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Save failed", str(exc))
            return
        self.refresh_time_list_labels()
        if self.current_row:
            self.load_row(self.current_row)
        self.format_label.config(text=f"Format: {self.doc.detected_format()}")
        self.set_status(f"Saved {self.doc.path}")

    def save_file_as(self) -> None:
        initial = str(self.doc.path) if self.doc.path else "timecyc.dat"
        path = filedialog.asksaveasfilename(
            title="Save timecyc.dat as",
            initialfile=os.path.basename(initial),
            filetypes=[("DAT files", "*.dat"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            self.doc.save(path, make_backup=False)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Save failed", str(exc))
            return
        self.file_label.config(text=str(self.doc.path))
        self.format_label.config(text=f"Format: {self.doc.detected_format()}")
        self.refresh_time_list_labels()
        self.set_status(f"Saved {self.doc.path}")

    def export_opposite_format(self) -> None:
        detected = self.doc.detected_format()
        target = "8" if "24h" in detected else "24"
        self.export_conversion(target)

    def export_conversion(self, target: str) -> None:
        if not self.doc.sections:
            messagebox.showwarning("No file", "Open a timecyc.dat first.")
            return
        if self.doc.dirty_rows():
            answer = messagebox.askyesnocancel("Unsaved edits", "Save current edits before exporting the converted copy?")
            if answer is None:
                return
            if answer:
                self.save_file()
                if self.doc.dirty_rows():
                    return

        try:
            raw, warnings = convert_document(self.doc, target)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Conversion failed", str(exc))
            return

        initial_file = DEFAULT_24H_OUTPUT if target == "24" else DEFAULT_8H_OUTPUT
        initial_dir = str(self.doc.path.parent) if self.doc.path else None
        save_kwargs = {
            "title": "Export converted timecyc.dat",
            "initialfile": initial_file,
            "filetypes": [("DAT files", "*.dat"), ("All files", "*.*")],
        }
        if initial_dir:
            save_kwargs["initialdir"] = initial_dir
        path = filedialog.asksaveasfilename(**save_kwargs)
        if not path:
            return
        try:
            Path(path).write_text(raw, encoding="utf-8", newline="")
        except OSError as exc:
            messagebox.showerror("Export failed", str(exc))
            return

        warn_text = ""
        if warnings:
            warn_text = "\n\nWarnings:\n" + "\n".join(warnings[:8])
            if len(warnings) > 8:
                warn_text += f"\n...and {len(warnings) - 8} more."
        load_it = messagebox.askyesno(
            "Export complete",
            f"Wrote converted file:\n{path}{warn_text}\n\nOpen the exported file now?",
        )
        if load_it:
            self.open_file(path)
        else:
            self.set_status(f"Exported {path}" + (f" with {len(warnings)} warning(s)." if warnings else "."))

    def show_about(self) -> None:
        messagebox.showinfo(
            "About",
            (
                f"{APP_TITLE}\n\n"
                "Pure Python/Tkinter editor for GTA San Andreas-style timecyc.dat files.\n\n"
                "v0.3 adds bidirectional conversion between 8-slot rows and 24h rows. "
                "Normal Save preserves the loaded file's comments/structure; Conversion Export rebuilds a clean file."
            ),
        )

    def destroy(self) -> None:  # type: ignore[override]
        if self.doc.dirty_rows():
            answer = messagebox.askyesnocancel("Unsaved edits", "Save changes before exiting?")
            if answer is None:
                return
            if answer:
                self.save_file()
                if self.doc.dirty_rows():
                    return
        super().destroy()


def cli_convert(args: Sequence[str]) -> bool:
    if len(args) in {3, 4} and args[1] in {"--to-24", "--to-8"}:
        target = "24" if args[1] == "--to-24" else "8"
        src = args[2]
        dst = args[3] if len(args) == 4 else (DEFAULT_24H_OUTPUT if target == "24" else DEFAULT_8H_OUTPUT)
        doc = TimecycDocument()
        doc.load(src)
        raw, warnings = convert_document(doc, target)
        Path(dst).write_text(raw, encoding="utf-8", newline="")
        print(f"Wrote {dst}")
        if warnings:
            print("Warnings:")
            for warning in warnings:
                print(" - " + warning)
        return True
    return False


def main() -> None:
    if cli_convert(sys.argv):
        return
    initial = sys.argv[1] if len(sys.argv) > 1 else None
    app = TimecycEditor(initial)
    app.mainloop()


if __name__ == "__main__":
    main()
