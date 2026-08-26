# Progress Summary

Date: 2026-02-04

## Scope
National survey of forms that give a trusted adult temporary authority over a child’s medical, school, and financial decisions. One row per form. Prioritize non‑court delegation/POA forms, include related court guardianship forms. Include all 50 states, DC, and U.S. territories (PR, USVI, Guam, American Samoa, CNMI).

## Current Status
- CSV created and populated with **all 50 states + DC**.
- CSV expanded to include **5 U.S. territories** (PR, USVI, Guam, American Samoa, CNMI).
- Total rows: **66** (multiple form types in some states/territories).
- File: `forms_index.csv`
- Coverage check: no missing states; territories added.

## Columns in CSV
`State, Jurisdiction, Form Name, Form Type, Court Filing Required (Y/N), PDF URL, Source Org, Help Page URL, Guided Interview URL, Interview Languages, PDF Languages, Portal/Index URL, No State-Specific Form (Y/N), Notes`

## Completed Work
- OCR reviewed `2024_Parental_Delegation_POA_packet.pdf` to confirm it is an ICE “Delegation of Parental Authority Packet,” last updated August 2024. It provides a state index and translations for some states; used only for cross‑checking, not as the primary source of links.
- Created `forms_index.csv` with the schema above.
- Populated 50 states + DC with authoritative sources (courts, legal aid, or trusted nonprofits).
- Added/updated territory rows with authoritative court forms where available:
  - **Guam**: parent and non‑parent juvenile guardianship petitions.
  - **CNMI**: Petition for Appointment of General Guardianship.
  - **Puerto Rico**: OAT‑1433 (tutor especial for a minor).
- Noted guided interviews where found (e.g., Minnesota and Michigan via LawHelp Interactive; Utah lists an online interview on its delegation page).
- Added an authoritative guided interview for **Hawaii** (Legal Navigator Hawaii / LawHelp Interactive) and for **Guam** (Guam Courts Office of the Public Guardian resources).
- Noted translated PDFs when available (e.g., Nebraska, Arizona, Texas, Rhode Island, etc.).
- Added statewide court guardianship petition PDFs for **Utah (1300GU)**, **Wisconsin (JN-1501)**, and **West Virginia (IG-FORM01A)**.
- Filled remaining gaps for **UT/VT/WI/WV/PA** by locating direct statewide delegation/guardianship PDFs (or official statute PDFs where the form is embedded in the code).

## Known Gaps / Follow‑ups
These entries currently lack direct PDF links and are marked `No State-Specific Form (Y/N) = Y` where applicable:
- **U.S. Virgin Islands**: Superior Court forms portal requires JS/DocumentCenter; no direct guardianship PDF links accessible in this tool.
- **American Samoa**: ASBA forms page lists a guardianship form, but the PDF link returned HTTP 401 in this environment.
- **Territories generally**: No minor POA/delegation forms located in this pass; only guardianship petitions were found for Guam/CNMI/PR.

## Next Steps (optional)
1. Deepen territory coverage: locate official minor-POA/delegation and/or minor-guardianship petition packets where still missing.
2. Attempt to locate official statewide PDF links for the remaining “no PDF” states.
3. Audit for additional guided interviews in more states (Docassemble/A2J/Tyler tools).
