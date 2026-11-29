# TEWL Tewameter

Tools for the TEWL measurements in the WBGT–TEWL–H₂O₂ thesis (Tewameter TM 300 with the CK-MPA software).

| File | What it does |
|---|---|
| `olah_tewl.py` | Reads the per-run files CK-MPA writes on every Save (`C:\ProgramData\CK electronic\MPA\Data\TM-<PersonalNo>-<yymmdd>-<run>.xls`) and builds one Excel workbook: a `Ringkasan` sheet plus one sheet per subject |
| `build_sop_docx.py` | Builds `SOP Tewameter TM 300.docx`, the printable desk SOP (A4) |

The vault copy of the full SOP is `Projects/Tesis - WBGT TEWL H2O2/SOP Tewameter TM 300.md`.

## Run

```powershell
python "TEWL Tewameter\olah_tewl.py" --map "<list>.xlsx"
```

- `--map`: an .xlsx or .csv file. Column 1 holds the Personal No. and column 2 the subject code or name. Without it, sheets are named by Personal No.
- `--src`: the source folder (default is the CK data folder above). `--out`: the output folder (default `OneDrive\Documents\PPDS Okupasi\Usulan Thesis\Data TEWL`).
- `--from-date 261130`: skips test runs from before that date.
- Each run also copies the raw `.xls` files into `raw-<timestamp>/` next to the workbook.

Outputs contain participant data. They stay in OneDrive and are never committed (this repo is public).

## Analysis rules (decided 2026-11-29)

1. A second with `TEWA` ≤ 0 or blank is treated as an artifact.
2. Among consecutive valid seconds, the script picks the 30-second window with the lowest SD. Seconds outside the window are discarded, whether at the start or the end.
3. TEWL for a run is the mean of the six 5-second block means inside that window.
4. If no 30 valid consecutive seconds exist, the script uses the longest valid stretch and flags the run in yellow (`n<30`).
5. TEWL for a subject is the mean of the runs. Inter-run SD and CV are reported, and anything other than 3 runs is flagged.

Every value in the workbook is an Excel formula that points at the green (used) seconds, so each number can be audited.

## Notes

- CK-MPA writes `.xls` files with an undersized OLE stream header, which stock `xlrd` rejects (`CompDocError`). `olah_tewl.py` patches `xlrd.compdoc` to follow the sector chain instead. Needs `xlrd` and `openpyxl`.
- The `TEMP`/`HUMID` columns are always 0 because no room sensor is attached. Room temperature and RH come from the WBGT device.
- To leave room for discarding unstable early seconds, stop each run at 33–35 s.
