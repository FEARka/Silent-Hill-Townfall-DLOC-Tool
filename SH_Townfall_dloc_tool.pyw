#!/usr/bin/env python3
"""Standalone DLOC export/import tool for Dialoc XML databases.

No third-party modules are required. Double-click this .pyw file on Windows.
"""

from __future__ import annotations

import ast
import argparse
import csv
import io
import re
import sys
import tkinter as tk
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Iterable


LANGUAGE_CODES = {
    "English": "en",
    "Japanese": "ja",
    "French": "fr",
    "German": "de",
    "Russian": "ru",
    "Spanish": "es",
    "Italian": "it",
    "Korean": "ko",
    "Polish": "pl",
    "TraditionalChinese": "zh-Hant",
    "LatinAmericanSpanish": "es-419",
    "SimplifiedChinese": "zh-Hans",
    "BrazilianPortuguese": "pt-BR",
}

TOKEN_REPLACEMENTS = (
    ("\r", "<cr>"),
    ("\n", "<lf>"),
    ("\t", "<tab>"),
    ('"', "¤"),
)


class DlocError(ValueError):
    """Raised when an input file cannot be used as a DLOC translation file."""


@dataclass
class DlocLine:
    line_id: str
    loc_tag: str
    source: str
    translation: str
    element: ET.Element


def text_of(parent: ET.Element | None, name: str) -> str:
    child = parent.find(name) if parent is not None else None
    return child.text if child is not None and child.text is not None else ""


def export_text(value: str) -> str:
    """Make a text safe for one-cell TSV/PO editing while retaining visible tokens."""
    for original, replacement in TOKEN_REPLACEMENTS:
        value = value.replace(original, replacement)
    if value.startswith(" "):
        leading = len(value) - len(value.lstrip(" "))
        value = "[spc]" * leading + value[leading:]
    if value.endswith(" "):
        trailing = len(value) - len(value.rstrip(" "))
        value = value[:-trailing] + "[spc]" * trailing
    return value


def import_text(value: str) -> str:
    """Undo the editor tokens.  <br> is deliberately retained as a game markup tag."""
    # Undo longer tokens first. Literal <br> is already the DLOC's line-break markup.
    for token, original in (("<cr>", "\r"), ("<lf>", "\n"), ("<tab>", "\t"), ("¤", '"')):
        value = value.replace(token, original)
    return value


def restore_spaces(value: str) -> str:
    """Convert only start/end [spc] markers back to literal spaces."""
    while value.startswith("[spc]"):
        value = " " + value[5:]
    while value.endswith("[spc]"):
        value = value[:-5] + " "
    return value


def language_code(language: str) -> str:
    if language in LANGUAGE_CODES:
        return LANGUAGE_CODES[language]
    compact = re.sub(r"[^A-Za-z0-9]+", "-", language).strip("-")
    return compact.lower() or "unknown"


class DlocDatabase:
    def __init__(self, path: Path):
        self.path = Path(path)
        try:
            self.tree = ET.parse(self.path)
        except (ET.ParseError, OSError) as exc:
            raise DlocError(f"Unable to read DLOC file: {exc}") from exc
        self.root = self.tree.getroot()
        if self.root.tag != "dloc_database":
            raise DlocError("This is not a Dialoc DLOC file (missing dloc_database root element).")

    def source_language(self) -> str:
        """Return the DLOC's source-text language (normally English)."""
        return text_of(self.root, "sourceTextLanguage") or "English"

    def languages(self) -> list[str]:
        # The source language is exportable/importable too.  In the supplied
        # database it is declared as English even if its current text was
        # replaced with another language during a modding workflow.
        result: list[str] = [self.source_language()]
        for node in self.root.findall("translatedTextLanguage"):
            if node.text and node.text not in result:
                result.append(node.text)
        if not result:
            raise DlocError("The file contains no selectable translatedTextLanguage entries.")
        return result

    def lines(self, language: str) -> list[DlocLine]:
        result: list[DlocLine] = []
        for element in self.root.iter("line"):
            line_id = text_of(element, "lineID")
            if not line_id:
                continue
            translation_node = (
                element.find("sourceText")
                if language == self.source_language()
                else self._translation_node(element, language)
            )
            result.append(
                DlocLine(
                    line_id=line_id,
                    loc_tag=text_of(element, "locTag"),
                    source=text_of(element.find("sourceText"), "localisedText"),
                    translation=text_of(translation_node, "localisedText"),
                    element=element,
                )
            )
        if not result:
            raise DlocError("No translatable <line> elements with lineID were found.")
        return result

    @staticmethod
    def _translation_node(line: ET.Element, language: str) -> ET.Element | None:
        for node in line.findall("translatedText"):
            if text_of(node, "language") == language:
                return node
        return None

    def apply_translations(self, language: str, translations: dict[str, str]) -> int:
        ids = {line.line_id: line.element for line in self.lines(language)}
        changed = 0
        for line_id, translation in translations.items():
            line = ids.get(line_id)
            if line is None:
                continue
            if language == self.source_language():
                node = line.find("sourceText")
                if node is None:
                    node = ET.SubElement(line, "sourceText")
            else:
                node = self._translation_node(line, language)
            if node is None:
                node = ET.SubElement(line, "translatedText")
                ET.SubElement(node, "language").text = language
                ET.SubElement(node, "localisedText")
                ET.SubElement(node, "revisionNumber").text = "0"
                ET.SubElement(node, "fromSourceRevision").text = "-1"
            localised = node.find("localisedText")
            if localised is None:
                localised = ET.SubElement(node, "localisedText")
            localised.text = translation
            changed += 1
        return changed

    def save_new(self) -> Path:
        output = self.path.with_name(f"NEW_{self.path.name}")
        # ElementTree preserves the XML data; the UTF-8 BOM mirrors the original DLOC.
        payload = ET.tostring(self.root, encoding="utf-8", xml_declaration=True)
        output.write_bytes(b"\xef\xbb\xbf" + payload)
        return output


def po_quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def write_tsv(lines: Iterable[DlocLine], destination: Path) -> None:
    with destination.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["ID", "LocTag", "Source", "Translation"], delimiter="\t")
        writer.writeheader()
        for line in lines:
            writer.writerow({
                "ID": line.line_id,
                "LocTag": line.loc_tag,
                "Source": export_text(line.source),
                "Translation": export_text(line.translation),
            })


def write_po(lines: Iterable[DlocLine], destination: Path, language: str) -> None:
    with destination.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write("# DLOC localization export\n")
        handle.write('msgid ""\nmsgstr ""\n')
        handle.write(po_quote(f"Language: {language_code(language)}\\n") + "\n\n")
        for line in lines:
            if line.loc_tag:
                handle.write(f"#. LocTag: {line.loc_tag}\n")
            handle.write(f"msgctxt {po_quote(line.line_id)}\n")
            handle.write(f"msgid {po_quote(export_text(line.source))}\n")
            handle.write(f"msgstr {po_quote(export_text(line.translation))}\n\n")


def normalise_header(value: str | None) -> str:
    return (value or "").lstrip("\ufeff").strip().lower().replace("_", "").replace(" ", "")


def read_tsv(source: Path) -> dict[str, str]:
    try:
        with source.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            if not reader.fieldnames:
                raise DlocError("The TSV is empty or has no header row.")
            columns = {normalise_header(name): name for name in reader.fieldnames}
            id_column = columns.get("id") or columns.get("lineid")
            translation_column = columns.get("translation")
            if not id_column or not translation_column:
                raise DlocError("The TSV must contain ID (or LineID) and Translation columns.")
            result: dict[str, str] = {}
            for row in reader:
                line_id = (row.get(id_column) or "").strip()
                value = row.get(translation_column)
                # Empty means "do not import". A single space is a valid translation.
                if line_id and value is not None and value != "":
                    result[line_id] = restore_spaces(import_text(value))
            return result
    except (OSError, UnicodeError, csv.Error) as exc:
        raise DlocError(f"Unable to read TSV: {exc}") from exc


_PO_FIELD = re.compile(r"^(msgctxt|msgid|msgstr)\s+(\".*\")\s*$")
_PO_CONTINUATION = re.compile(r"^(\".*\")\s*$")


def po_unquote(value: str) -> str:
    try:
        decoded = ast.literal_eval(value)
    except (SyntaxError, ValueError) as exc:
        raise DlocError(f"Invalid PO quote/escape: {value}") from exc
    if not isinstance(decoded, str):
        raise DlocError("Invalid PO text field.")
    return decoded


def read_po(source: Path) -> dict[str, str]:
    try:
        content = source.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise DlocError(f"Unable to read PO: {exc}") from exc

    entries: list[dict[str, str]] = []
    current: dict[str, str] = {}
    active: str | None = None

    def finish() -> None:
        nonlocal current, active
        if current:
            entries.append(current)
        current = {}
        active = None

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            finish()
            continue
        if line.startswith("#"):
            continue
        match = _PO_FIELD.match(line)
        if match:
            field, quoted = match.groups()
            current[field] = po_unquote(quoted)
            active = field
            continue
        continuation = _PO_CONTINUATION.match(line)
        if continuation and active:
            current[active] = current.get(active, "") + po_unquote(continuation.group(1))
            continue
        raise DlocError(f"Unrecognized PO line: {raw_line}")
    finish()

    result: dict[str, str] = {}
    for entry in entries:
        line_id = entry.get("msgctxt", "").strip()
        value = entry.get("msgstr")
        if line_id and value is not None and value != "":
            result[line_id] = restore_spaces(import_text(value))
    return result


def export_file(dloc_path: Path, language: str, kind: str) -> tuple[Path, int]:
    database = DlocDatabase(dloc_path)
    if language not in database.languages():
        raise DlocError(f"The selected language is not in the DLOC: {language}")
    output = dloc_path.with_name(f"{dloc_path.stem}_{language_code(language)}.{kind}")
    lines = database.lines(language)
    if kind == "tsv":
        write_tsv(lines, output)
    elif kind == "po":
        write_po(lines, output, language)
    else:
        raise DlocError(f"Unsupported export format: {kind}")
    return output, len(lines)


def import_file(dloc_path: Path, language: str, translation_path: Path) -> tuple[Path, int, int]:
    database = DlocDatabase(dloc_path)
    if language not in database.languages():
        raise DlocError(f"The selected language is not in the DLOC: {language}")
    suffix = translation_path.suffix.lower()
    if suffix == ".tsv":
        translations = read_tsv(translation_path)
    elif suffix == ".po":
        translations = read_po(translation_path)
    else:
        raise DlocError("Select a .tsv or .po file to import.")
    changed = database.apply_translations(language, translations)
    return database.save_new(), changed, len(translations) - changed


def resolve_language(dloc_path: Path, requested: str) -> str:
    """Match a command-line language without forcing its exact capitalization."""
    database = DlocDatabase(dloc_path)
    for language in database.languages():
        if language.casefold() == requested.casefold():
            return language
    available = ", ".join(database.languages())
    raise DlocError(f"Language not found: {requested}. Available: {available}")


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="DLOC_Localizer.pyw",
        description="Export/import Dialoc .dloc files in TSV or PO format.",
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    list_languages = commands.add_parser("languages", help="List DLOC languages")
    list_languages.add_argument("dloc", type=Path, help="Path to the .dloc file")

    export = commands.add_parser("export", help="Export TSV or PO")
    export.add_argument("dloc", type=Path, help="Path to the .dloc file")
    export.add_argument("--language", "-l", required=True, help="Language, for example English or French")
    export.add_argument("--format", "-f", required=True, choices=("tsv", "po"), help="Export format")

    import_command = commands.add_parser("import", help="Import TSV or PO")
    import_command.add_argument("dloc", type=Path, help="Path to the original .dloc file")
    import_command.add_argument("translation", type=Path, help="TSV or PO file to import")
    import_command.add_argument("--language", "-l", required=True, help="Target language, for example English or French")
    return parser


def command_line_main(arguments: list[str]) -> int:
    parser = build_argument_parser()
    parsed = parser.parse_args(arguments)
    if not parsed.command:
        parser.print_help()
        return 0
    try:
        if parsed.command == "languages":
            database = DlocDatabase(parsed.dloc)
            for language in database.languages():
                role = " (source)" if language == database.source_language() else ""
                print(f"{language}\t{language_code(language)}{role}")
            return 0

        language = resolve_language(parsed.dloc, parsed.language)
        if parsed.command == "export":
            output, count = export_file(parsed.dloc, language, parsed.format)
            print(f"Export complete: {output} ({count} lines)")
            return 0

        output, changed, skipped = import_file(parsed.dloc, language, parsed.translation)
        print(f"Import complete: {output} ({changed} updated lines)")
        if skipped:
            print(f"IDs not found: {skipped}")
        return 0
    except DlocError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


class DlocApp(ttk.Frame):
    def __init__(self, master: tk.Tk) -> None:
        super().__init__(master, padding=16)
        self.master = master
        self.grid(sticky="nsew")
        master.title("SH_Townfall_dloc_Tool v1.00 - FEARka")
        master.minsize(640, 250)
        master.columnconfigure(0, weight=1)
        master.rowconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)

        default = Path.cwd() / "Dialoc_Base.dloc"
        self.dloc_path = tk.StringVar(value=str(default) if default.is_file() else "")
        self.language = tk.StringVar()
        self.format = tk.StringVar(value="tsv")
        self.status = tk.StringVar(value="Select a DLOC file, then click Load.")

        ttk.Label(self, text="DLOC file:").grid(row=0, column=0, sticky="w", pady=(0, 8))
        ttk.Entry(self, textvariable=self.dloc_path).grid(row=0, column=1, sticky="ew", padx=8, pady=(0, 8))
        ttk.Button(self, text="Browse…", command=self.choose_dloc).grid(row=0, column=2, pady=(0, 8))
        ttk.Button(self, text="Load", command=self.load_languages).grid(row=0, column=3, padx=(8, 0), pady=(0, 8))

        ttk.Label(self, text="Language:").grid(row=1, column=0, sticky="w", pady=8)
        self.language_box = ttk.Combobox(self, textvariable=self.language, state="readonly")
        self.language_box.grid(row=1, column=1, sticky="ew", padx=8, pady=8)

        ttk.Label(self, text="Format:").grid(row=2, column=0, sticky="w", pady=8)
        formats = ttk.Frame(self)
        formats.grid(row=2, column=1, sticky="w", padx=8, pady=8)
        ttk.Radiobutton(formats, text="TSV", variable=self.format, value="tsv").grid(row=0, column=0, padx=(0, 16))
        ttk.Radiobutton(formats, text="PO", variable=self.format, value="po").grid(row=0, column=1)

        actions = ttk.Frame(self)
        actions.grid(row=3, column=0, columnspan=4, pady=(16, 8))
        ttk.Button(actions, text="Export", command=self.export).grid(row=0, column=0, padx=4)
        ttk.Button(actions, text="Import", command=self.import_translations).grid(row=0, column=1, padx=4)
        ttk.Label(self, textvariable=self.status, foreground="#305d8c", wraplength=600).grid(
            row=4, column=0, columnspan=4, sticky="w", pady=(8, 0)
        )

        if default.is_file():
            self.load_languages()

    def choose_dloc(self) -> None:
        path = filedialog.askopenfilename(title="Select DLOC file", filetypes=[("DLOC", "*.dloc"), ("All files", "*.*")])
        if path:
            self.dloc_path.set(path)
            self.load_languages()

    def get_path_and_language(self) -> tuple[Path, str] | None:
        path = Path(self.dloc_path.get().strip())
        if not path.is_file():
            messagebox.showerror("DLOC Localizer", "Select an existing .dloc file.")
            return None
        if not self.language.get():
            messagebox.showerror("DLOC Localizer", "Select a language.")
            return None
        return path, self.language.get()

    def load_languages(self) -> None:
        try:
            database = DlocDatabase(Path(self.dloc_path.get().strip()))
            languages = database.languages()
            self.language_box["values"] = languages
            self.language.set(languages[0])
            self.status.set(f"Loaded: {database.path.name} — {len(languages)} languages.")
        except (DlocError, OSError) as exc:
            self.language_box["values"] = ()
            self.language.set("")
            self.status.set(str(exc))

    def export(self) -> None:
        selection = self.get_path_and_language()
        if not selection:
            return
        try:
            output, count = export_file(*selection, self.format.get())
            self.status.set(f"Export complete: {output.name} ({count} lines).")
            messagebox.showinfo("DLOC Localizer", f"Export complete:\n{output}\n\nLines: {count}")
        except DlocError as exc:
            messagebox.showerror("Export error", str(exc))

    def import_translations(self) -> None:
        selection = self.get_path_and_language()
        if not selection:
            return
        path = filedialog.askopenfilename(title="Import translation", filetypes=[("TSV or PO", "*.tsv *.po"), ("TSV", "*.tsv"), ("PO", "*.po")])
        if not path:
            return
        try:
            output, changed, skipped = import_file(*selection, Path(path))
            skipped_message = f"\nIDs not found: {skipped}" if skipped else ""
            self.status.set(f"Import complete: {output.name} ({changed} updated lines).")
            messagebox.showinfo("DLOC Localizer", f"Import complete:\n{output}\n\nUpdated lines: {changed}{skipped_message}")
        except DlocError as exc:
            messagebox.showerror("Import error", str(exc))


def gui_main() -> None:
    root = tk.Tk()
    DlocApp(root)
    root.mainloop()


if __name__ == "__main__":
    # Double-clicking provides no arguments, so it starts the GUI. Arguments
    # passed after `py ...` activate the full command-line mode.
    if len(sys.argv) == 1:
        gui_main()
    else:
        raise SystemExit(command_line_main(sys.argv[1:]))
