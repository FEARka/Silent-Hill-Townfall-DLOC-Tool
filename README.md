# Silent Hill Townfall DLOC Tool

A small Windows tool for exporting and importing text from Dialoc `.dloc` files.

## Requirements

- Python 3.10 or newer
- .dloc file: pakchunk0-Windows.pak - Townfall\Content\Townfall\Dialoc\Dialoc_Base.dloc

Double-click `SH_Townfall_dloc_tool.pyw` to open the GUI. If `Dialoc_Base.dloc` is in the same folder, it is loaded automatically.

## Export

1. Browse for a DLOC file and click **Load**.
2. Select a language and choose **TSV** or **PO**.
3. Click **Export**.

The exported file includes `ID`, `LocTag`, `Source`, and `Translation`. The language code is added to its filename, for example `Dialoc_Base_en.tsv`.

## Import

1. Select the same DLOC file and language.
2. Click **Import** and select the edited TSV or PO file.

Only the `Translation` column is imported from TSV files. Empty translations are ignored. The original DLOC is never overwritten: the result is saved as `NEW_Dialoc_Base.dloc`.

## Text markers

The tool uses these safe editing markers:

- `<cr>`, `<lf>` — line breaks
- `<tab>` — tab character
- `[spc]` — leading or trailing spaces
- `¤` — double quote (`"`)
