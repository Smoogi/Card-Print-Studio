# Card Print Studio - User Guide

## 1. Basics
* **Project** = one `.cpsproj` file (a zip: `project.json` + content-addressed assets). Original artwork is stored byte-for-byte and never modified; edits (crop, fit, zoom) are non-destructive layer properties.
* Saves are atomic (temp file, verified, `.bak` kept). Autosave runs every 60 s while there are unsaved changes; after a crash the app offers to recover.
* Everything is in **millimetres**. Ctrl+1..6 switch screens in the order shown (Designer, Decks, Print & Cut, Rulebook, Inserts, Profiles), Ctrl+T toggles dark/light theme.
* **File > Open sample project** builds the Love Letter-style sample (original generated placeholder art).

## 2. Deck Manager
* **Import > Images… / Folder of images…**: one card per image, natural sort order, size preset (Poker, Standard TCG, Bridge, mini sizes, Tarot, custom), quantity and group.
* Edit name, value, role, quantity, group etc. directly in the table or in the side panel. Multi-select + *Set qty / Set group* for bulk edits. Drag files onto the window to import.
* **Variants** (side tab): several fronts of the same logical card with separate quantities (e.g. 5 different Guards). **Back** tab: inherit global / group back, own back, blank or none (single-sided).
* **CSV** export/import round-trips all metadata; import can update existing cards by id/name.
* Right-click: edit front/back, duplicate (independent design copies), print only selected, compare with last print, save as template.

## 3. Card Designer
* Tools: Select (V), Text (T), Rectangle (R), Ellipse (E), Line (L); image, SVG, font import in the toolbar. Drag from the rulers for guides. Space/middle mouse pans, wheel zooms, Ctrl+0 fits, Ctrl+Shift+0 shows physical size.
* Red line = cut contour, blue dashed = bleed, green dashed = safe margin. Handles resize/rotate (Shift = constrain/15° steps); arrow keys nudge (Shift = 1 mm).
* **Layers**: drag to reorder/regroup, eye/lock columns, group, ungroup, *Mask group* (bottom child is the alpha mask for the rest).
* **Text**: any installed or embedded font, Unicode and vertical text, outline, shadow, curved text, shrink-to-fit, and **metadata binding** (name, value, role, effect...). Warnings appear for missing glyphs/fonts, overflow and tiny text.
* **Finishing mask layers** (role *finish*): never printed; used to produce lamination/foil/varnish masks. *Follow layer silhouette* copies another layer's shape.
* **Card tab**: size, radius, safe margin, background (or transparent), cut contour `rect` or `alpha` (traces transparency of the artwork).
* **Templates**: save a design or selected layers; apply to a card (asks before overwriting; artwork is kept), insert layers, create cards from a template + artwork, export/import `.cpstpl`.

## 4. Print & Cut Studio
1. Choose sheet, margin, gutter (1.25 mm default), bleed and bleed source (*included in art*, *mirror*, *replicate edge*).
2. Pick printer, material and plotter profiles. Registration marks (Cameo 5 Alpha: four L-marks) are placed outside the card area; arms shorten automatically if space is tight.
3. **Duplex**: *manual* or *auto*, flip long/short edge. The preview has *Back*, *Side by side*, *See-through* (front overlaid on the back) and an animated *Flip sheet*. Back artwork is never mirrored unless you tick the explicit option.
4. Preflight lists problems (low dpi, missing assets, unverified profiles, coated-side warnings...). Cards can be dragged for manual offsets (stored with the project).
5. **More > Export job package** writes Fronts/Backs/Duplex PDFs, previews, SVG+DXF cut files per sheet, finishing masks (PNG/PDF/SVG, expand/contract), lamination-exclusion guides, alignment test, `INSTRUCTIONS.txt` and `job_manifest.json`.
6. **Print history** stores which version of each card was printed; *Reprint changed* prints only cards whose design/metadata changed.

### Printing tips
Print the PDF at **100% / Actual size**, no "fit to page", the same media/quality as calibrated. Page 1 of the Duplex PDF is a front, page 2 its back, etc.

### Cutting with a Silhouette Cameo 5 Alpha
Open the SVG (or DXF in the free Silhouette Studio Basic Edition), do **not** rescale, use *Registration Marks* with the sizes shown in the instructions, then *Detect*. The app does **not** write native `.studio3` files and has **not** been tested on real hardware: do a one-sheet test cut and adjust the plotter profile. Alternatives: crop marks / cut lines for a guillotine or trimmer.

## Finding your way around
- **Deck Manager:** **Import** and **Export** menus hold the image, table and workbook commands. Rows are compact; tick **Large pictures** for big thumbnails.
- **Card Designer:** drawing tools are down the left side; undo, duplicate, grouping and layer order are along the top. **Arrange** holds copy/paste, alignment, flipping and font import. **View** holds the grid, snapping and overlay switches.
- **Print & Cut:** everyday settings are at the top of the left panel; the rest is under the collapsed headings below them. **Print**, **Export PDF**, **More** and **Silhouette package** stay at the bottom. **Show** (above the preview) switches the overlays.
- **Rulebook:** above the text are headings, bold, italic and lists; **Insert** holds quotes, page breaks, callouts, columns, cards, tables, separators and cover pages; **File** imports Markdown and shares the rulebook. On the right, **Page and print** is open and theme, styling, text and margins, and sheet output are collapsed. **Export PDF**, **Print** and **Print & cut** stay at the bottom.
- **Inserts:** settings are grouped in sections that fold open and shut.

## 5. Calibration (Print & Cut > Calibration wizard)
1. Export the calibration PDF and print front+back with your real settings. 2. Measure by hand (offset, rotation, span) or scan both sides (300-600 dpi, cropped to paper). 3. Repeat 3+ times; the result tab separates systematic from random error and warns when feed variation dominates. 4. Apply: the correction affects the printed back only, never cut geometry. Verify with the alignment test.

## 6. Profiles
Edit materials (weight, finish, lamination thickness, drying time, blade/force/speed notes, cost per sheet), printers (margins, duplex limits), plotters (mark geometry) and calibrations. Tick *Verified* only after a real successful run. Import/export all profiles as JSON.

## 7. Troubleshooting
* Cards look soft: check the *dpi* warning; supply higher-resolution art.
* Back misaligned: calibrate, check flip edge and *Back orientation* (`physical_top` keeps the back's top at the same physical card edge).
* Plotter does not find marks: check mark size/inset in the plotter profile, exclude registration areas from lamination, avoid glossy/holographic film over the marks.

## 8. Crash reports
Nothing is ever sent anywhere. If an unexpected error happens, the app keeps running, saves a report and shows a dialog (Open reports folder / Copy report / Continue); save your work with Ctrl+S. If the app dies completely, the next start tells you and saves a report with the Python stack from the moment of the crash, then offers to recover your autosaved work. Reports live in `%LOCALAPPDATA%\CardPrintStudio\crash_reports` (Help > Open crash reports folder). Please attach the newest `crash_*.txt` when reporting a problem.


## Rulebook workspace (Ctrl+4)

Write and print a rulebook inside the project (stored in the `.cpsproj`).

- **Editing:** Markdown (headings, bold/italic, lists, tables, quotes). Toolbar buttons insert the syntax. `\pagebreak` on its own line starts a new page.
- **Card images:** `![](card:CardName|35)` inserts the card front at 35 mm wide; `cardback:Name` inserts its back; `asset:<hash>` is used by the *Image…* button for pictures.
- **Page:** A5, A6, A4, Letter, Half Letter or custom size; margin, font, size, line spacing, heading colour, header text, page numbers.
- **Printing layouts:**
  - *Single pages* - one page per sheet, optionally double-sided (page 2 on the back of page 1).
  - *Booklet* - saddle-stitch imposition (two pages per sheet, padded to a multiple of 4). Print double-sided and fold in half. The sheets are landscape and turn like a book page; drivers define the edge relative to portrait paper, so on many printers (the Epson EcoTank included) this is called *long edge*. If backs come out upside down, switch the flip edge or tick *Rotate backs 180°*. Fold marks optional.
  - *2-up spreads* - consecutive pages side by side in reading order.
  - Sheet: automatic (twice the page width for 2-up) or A4/A3/Letter/custom, pages scaled to fit.
  - Output: both sides alternating, *fronts only*, or *backs only* (manual duplex: print fronts, reload the printed sheets, print backs). *Rotate backs 180°* is for drivers that flip on the long edge.
- **Preview:** *Pages* shows reading order; *Printed sheets* shows exactly what will be sent to the printer.
- **Output:** *Export PDF…* (exact sheet size) or *Print…* (system print dialog).

## Printing directly
File > Print… (Ctrl+P) opens the system print dialog for the card job; *Print fronts only* / *Print backs only* are in Print & Cut Studio. Set the driver's margins to none and scaling to 100%.


## Silhouette Print & Cut workflow (Studio prints the registration marks)

1. Print & Cut Studio > Cutting > **Cut mode: Silhouette Print & Cut (Studio marks)**. Orientation defaults to portrait; bleed defaults to 1 mm (edge replication) when you pick the mode.
2. The preview reserves the registration band (Studio only cuts lines inside the rectangle between its marks, so set Studio Left/Right Inset = 8 mm, Top/Bottom = 15.88 mm, Length 20 mm (the app defaults); changing them is allowed but must match in both), keeps each card's bleed inside the usable area and spaces cards at least twice the bleed apart. Toggles: cut contours, bleed area, printable area, registration zones (guides only - never exported).
3. **Silhouette package…** writes `sheet_NNN_front.png` / `_back.png` (full page, 300/600 dpi, no marks or lines), `sheet_NNN_cut.dxf` / `.svg` (card outlines only) and `silhouette_import_guide.txt` with the exact sizes and positions to type into Studio.
4. Checked in Studio: PNG imports exactly page-sized at 0,0; DXF is rescaled unless Edit > Preferences > Import > DXF > Open is changed from "Fit to Page" to "As-is"; with As-is it opens at the exact size and position. Marks reserve a 15.88 mm top/bottom band plus 35.88 mm corner squares (Studio defaults). Cutting untested.


## Choosing which sheets to print

Print & Cut Studio > **Sheets** (bottom of the left panel): leave empty (or `all`) for every sheet, or type sheet numbers and ranges such as `1-3, 5` (numbers as in the preview, "Sheet 2/4"). **This sheet** fills in the sheet currently shown. It applies to Print… and More > Print fronts only… / Print backs only…, the PDFs and the Silhouette package. Invalid numbers are refused with a message. The choice is not saved with the project, and sheet numbers and sheet labels stay those of the full job.


## Correcting a constant cut offset

If test cuts land the same distance off on every card (for example 0.5 mm too high), enter that distance in **Cut offset X / Y** (Silhouette Print & Cut group; +X = right, +Y = down; "0.5 mm too high" = Y +0.50) and re-export the package. Only the cut lines in the DXF/SVG move, never the artwork, and the import guide lists the shifted positions. An offset that grows or shrinks across the page is scaling or paper-feed error and cannot be fixed this way. Check that you print at 100%.

Measured in Silhouette Studio 4: its registration marks are 0.5 mm lines centred on the inset, with 20 mm arms from the corner; the marks this app prints are drawn the same way (the two agree to better than 0.05 mm).


## Export all decks to a spreadsheet (and back)

Deck Manager > **Export > All decks as workbook…** writes one Excel workbook (`.xlsx`, opens in Excel, LibreOffice and Google Sheets). Every deck is its own sheet, one row per card, with the usual inventory columns, your custom fields (`custom:<name>`), the variants, and one **`layer:<name>`** column for every text layer of the card's front design (bound layers show the card field they are bound to; a second layer with the same name becomes `layer:<name> #2`).

You can hand this file to an AI (or edit it yourself) and upload the result with **Import > Workbook…**, no clean-up needed:

- Each sheet goes to the deck of the same name; a sheet with a new name becomes a new deck.
- Cards match by `id` first, then by name, so renaming a card in the `name` column keeps its design. A row that matches nothing becomes a new card with a generated layout.
- Cells are written as they are: changing a `layer:` cell rewrites that layer's text (or the card field if the layer is bound), and emptying a cell clears the field. A column that is missing is left alone.
- `variants` is `label=quantity;label=quantity`; `quantity` is the total.
- Rows deleted from the sheet do not delete cards. There is no confirmation, so save a copy first if you want to be able to go back. Cards that share one front design share its fixed layer text.


## Advanced rulebooks: themes, callouts, columns, figures

The Rulebook workspace keeps Markdown as the content and moves every visual decision into a **theme**. Rulebooks made before themes existed keep the **Legacy** theme (their exact old look, no new directives); new rulebooks start with **Classic**. Switching theme never touches the Markdown. Toolbar buttons insert everything below, so nothing has to be memorised.

### Themes
Theme section (right panel): pick **Classic**, **Modern**, **Japanese Minimalist**, **Print Friendly** or a theme of your own. *Duplicate* makes an editable copy, *Rename*/*Delete* manage custom themes, *Import…/Export…* read and write standalone `.cpstheme` files (background pictures travel inside the file). The **Styling** section edits typography (title, H1-H3, body, lists, captions, tables, callouts, header, footer, page number, cover), callout boxes, images, tables, page/cover backgrounds, borders, header/footer and numbering. *Edit: this rulebook only* stores your changes as overrides on top of the theme; *the theme itself* changes every rulebook that uses it (a built-in theme is copied first). *↶/↷ Undo style* steps through theme and styling changes; all of it is saved with the project.

### Syntax
| What | Markdown |
|---|---|
| Callout | `:::important Optional title` ... `:::` (kinds: important, note, tip, example, warning, custom). Options: `{notitle accent=#c00 bg=#fee icon=★}` |
| Columns | `::::columns 40:60 gap=6 valign=middle` then one `:::column` ... `:::` per column (2-4), closed by `::::` |
| Figure / card group | `:::figure{align=center gap=3 width=28 border shadow captions=alt} Caption text` with lines of `![](card:Name)` / `![](cardback:Name)` / `![](asset:HASH)`, closed by `:::`. Inside: ` \| ` starts a new group (dashed divider), `->`, `+`, `=` draw a symbol between pictures |
| Fit a row to the page | `:::figure{fit}` keeps the whole row of pictures on one line: if it is wider than the page, every card, gap, arrow and group separator is scaled down by the same factor (nothing wraps; a row that already fits is untouched). `fit=off` overrides. Tick *Fit picture rows to page width* in Styling > Images to make it the theme default; the Figure dialog has a checkbox |
| Pictures on one line | `![](card:A\|30) ![](card:B\|30)` (several on a line become a row that stays together); a caption: `![](card:A\|30 "Caption")` |
| Per-picture options | `![](card:A\|30){border shadow caption}` |
| Styled table | `::table{widths="40 20 40" head_bg=#223 head_color=#fff alt_bg=#eef stripe=off repeat_header=off}` on the line before the table. Column alignment comes from `:--`, `:-:`, `--:` |
| Separator | `---` (theme separator), `::separator{style=ornament}` (line, double, ornament, none), `::spacer{h=8}` |
| Cover | `:::cover` with `#` title, `##` subtitle, pictures, text; styled by the theme's cover settings; always alone on page 1 |
| Page options | `::page{bg=#f4ead5 image=HASH texture=paper opacity=0.5 chrome=off number=off border=off}` applies to the page where the next content starts |
| Page break | `\pagebreak` (unchanged) |

A closing `:::` closes the innermost open block, so boxes nest freely (a callout in a column, columns in a callout). Directives are ignored inside code fences and `code spans`. Unknown or unclosed directives keep their content and show a warning under the preview; nothing is dropped.

### Pagination rules (preview, PDF and booklet use the same code)
Headings stay with the following lines; paragraphs and lists split by line with widow/orphan control; small callouts, columns and tables move to the next page instead of splitting (the limit is *Keep boxes together up to*), larger ones break between their contents; table rows never split and the header row repeats; a figure never splits and is scaled down with a warning if it is taller than a page; backgrounds never influence layout. Header/footer text accepts `{n}`, `{total}` and `{title}`; if it contains `{n}` the separate page number is skipped.

### Safety
Markdown is treated as untrusted: raw HTML is shown as text, pictures may only be `card:`, `cardback:` or `asset:` references (a web or file path is blocked with a warning), and theme files are validated and cannot contain anything executable.

### Limits
Page bleed (`Text and margins > Background bleed`) paints backgrounds past the page edge in single-page mode on a larger sheet only; in booklets and spreads neighbouring pages would overlap, so it is ignored there. Inline pictures inside a text paragraph are supported but are not split across pages. Fonts such as Georgia and Yu Mincho/Yu Gothic are used by the built-in themes when installed; Windows substitutes another font otherwise.

### Importing a Markdown file
**File > Import .md…** loads a `.md`, `.markdown` or `.txt` file (UTF-8, UTF-16 or Windows-1252, up to 5 MB) and asks whether to make a **new rulebook** from it, **replace** the current text, or **insert** it at the cursor. Replace and insert go through the editor, so one Ctrl+Z undoes them. The text is used as it is; anything the engine cannot render shows a warning under the preview.

### Sharing the rulebook with others
**File > Share as…** exports the rulebook exactly as the page preview shows it, in reading order and without booklet imposition, whatever the print layout is set to: **PDF** (one page per rulebook page), **PNG** (one image per page, you choose the folder and resolution) or one **overview PNG** with all pages side by side. **Export PDF…** in Print settings is still the file for printing (booklet, spreads, fold marks).

### Printing cards from more than one deck
Print & Cut Studio > *Cards to print* > **Choose cards from all decks…**: tick single cards or whole decks (search by name, number, group or role). Each card keeps the back of its own deck, and the choice works for preview, printing, job export and the Silhouette package. Disabled cards cannot be ticked. *Print all enabled* returns to the current deck; switching decks also clears the choice.

## Rulebook layout: pagination, figures and booklets
These apply to themed rulebooks (not the Legacy theme).

### Where pages break
- A heading always moves to the next page together with what follows it, including several headings in a row, a separator, or a short introduction line before a table or figure. A paragraph ending in `:` also stays with the list, table or figure after it.
- `\pagebreak` always wins. If it leaves a heading alone at the bottom of a page you get a warning. A page break straight after a cover or a full page does not add a blank page.
- **Keep together:** wrap content in `:::keep` ... `:::` (other blocks can go inside). It moves to the next page as one piece. A block taller than a page is split and you get a warning. Keep these small: large ones leave gaps. (*Page ▾ > Keep selection together*)
- **Chapters:** *Text and margins* has *Start every H1 / H2 on a new page* (off by default). Per heading: `# Scoring {pagebreak}` or `# Scoring {nobreak}`.

### Figures
| Option | Effect |
|---|---|
| `:::figure{fit}` | whole row on one line |
| `:::figure{steps}` | numbers the cards 1, 2, 3; `![](card:Liz){step=A}` sets one label |
| `![](card:Liz){highlight}` | outlines one card (colour in Styling > Images) |
| `:::figure{groups="You take these;The rest stays"}` | a caption under each group separated by ` \| ` |
| `![](card:Liz "before")` | caption under one card |
| `:::figure{fit min=14}` | warn if fitting shrinks cards below 14 mm (theme default 10 mm, `min=0` off) |

### Spacing
*Styling* controls space before/after for each text style (Typography), before/after callout boxes (Callouts), figures, tables and columns (Images & tables), cell and box padding, caption gap and image spacing. Neighbouring spaces are not added together: the larger one is used.

### Booklets and the back cover
The line under the preview shows content pages, booklet pages, folded sheets and which pages are blank. Put a quick reference or scoring summary in `:::backcover` ... `:::` (*Insert > Page and cover > Back cover*): in booklet mode it is printed as the last page, with any blank pages placed before it.

### Finding your way
**Find** (Ctrl+F) searches the rulebook text, ignoring case unless *Match case* is ticked. Enter / ▼ goes to the next match, Shift+Enter / ▲ to the previous, and the preview turns to that page. *Replace* and *Replace all* are on the second line; one Undo (Ctrl+Z) reverses a Replace all. Esc closes the bar.

*Overview (all pages)* in the preview shows thumbnails with why each page starts (your break, section break, automatic) and ⚠ on pages with warnings; click one to open it. Double-click something on a page to jump to its Markdown line.

On small margins a theme's page frame is drawn closer to the edge so it stays clear of the text, and a heading word too long for the page is set slightly smaller instead of breaking.

## Moving several layers together
- **Select all** (Ctrl+A, or **Arrange > Select all**) selects every layer. Drag them, or press the arrow keys (0.1 mm; hold Shift for 1 mm) to move the whole card at once.
- **Group** (Ctrl+G) ties chosen layers into one object you can drag, resize and align as one; **Ungroup** (Ctrl+Shift+G) releases them. Shift-click, or drag a box on the canvas, to choose several layers first.
- Moving everything only helps when there is free space on one side. To make room, tighten the spacing first. The built-in turn order template already has room for the note.

## Built-in templates
*Templates* in the Card Designer also lists ready-made ones. **Turn order reference (built in)** is a 63 x 88 mm reference card: a title bar, five numbered steps (optional steps tinted), a row of mini cards, and a note box. Use *New card from template…* for a new card, or open an existing reference card and press *Apply to current card (layout)* (it asks before replacing). **Final scoring reference (built in)** is the matching scoring card (collection-points tiles, four coloured boxes, a winner banner). To use it as the back of reference cards: Templates tab, select it, press **Add as a back design (for several cards)**; then in the Deck Manager select the cards, open the *Back* tab and press *Choose individual back…*. If you are editing a card's back in the designer, *Apply to current card* gives that one card its own back instead.

Then click any text and edit the wording in the Text box; the step colours are the badge and title layers. Text boxes shrink long wording to fit.

## Divider lines in card text
In a text layer press **Insert divider line** (below the text box). It adds `---` on its own row, which draws as a full-width line between two parts of the text. Any row made only of three or more `-`, `_`, `*` or `=` does the same, so rows of typed underscores become proper lines and no longer wrap. Line thickness and the space above and below are set under *Divider thickness* and *Divider spacing*. The line uses the text colour. Dividers apply to normal text, not vertical or curved text.

## Opening your last project
Card Print Studio starts with the project you last opened or saved. Untick *File > Open my last project at start-up* to start with an empty one. Double-clicking or dragging a `.cpsproj` onto the program still opens that file. If the last project was moved or deleted, the one before it opens.

## Print & cut a rulebook
In the Rulebook workspace press **Print & cut…** (next to Print). Choose:
- **Folded booklet sheets:** two pages side by side, printed both sides. Cut, fold down the middle, nest in order (sheet 1 outermost) and staple.
- **Single pages:** one page per piece, printed both sides, for binding along one edge.

The preview opens on **All sheets**: every sheet with its front and back side by side and the page numbers above it. The other views show one side of one sheet at a time (click a sheet to open it). Folded booklet pages are not in reading order on the sheet; they read 1, 2, 3… after folding and stacking, sheet 1 outside. For pieces in page order choose *Single pages*.

The pieces open in **Print & Cut Studio** and work like cards: same paper, registration marks, cut offset, duplex settings, Print buttons, cut files and *Export job*. Press **Back to cards** when done. Your project's decks are not changed. A booklet page wider than about 90 mm cannot be cut as folded sheets on A4 (A6 spreads are 210 mm wide); use single pages, or a narrower page. If you edit the rulebook afterwards, press *Print & cut…* again.

## Choosing which cards print (Deck Manager)
- **Print: all shown cards** ticks or unticks every listed card. A search or group filter limits it to the matching cards.
- Highlight rows (click, Shift+click, Ctrl+click), then **Tick selected**, **Untick selected**, **Only selected** (unticks everything else in the deck), or press **Space**.
- **Invert** swaps ticked and unticked. **Highlight all** selects every listed row (Ctrl+A).


## Inserts (game boxes)

The **Inserts** workspace (Ctrl+5) designs a box with compartments and exports it for printing and cutting. The settings on the left fold open and shut.

1. **Layout:** choose rows and columns, then pick decks for each compartment. **+ Add deck** stacks another deck underneath. **False bottoms** raises shorter stacks to the height of the tallest.
2. **Cards:** choose your sleeves, or *No sleeves (my cards)* to use the size of your decks. Measure a stack with a ruler and press **Set** to get the thickness of one card.
3. **Material and lid:** card folds with glue tabs, cardboard is half-cut and bent, thick board uses separate walls. Pick a lift-off lid, hinged flap or slide-on sleeve, how far it reaches, and finger notches.
4. **Artwork:** colours, title, a checkerboard and border like your cards, a character from a card on the lid and one for each side, or your own lid picture.
5. **Game info:** players, play time and age in a corner you pick, on the lid or on the bottom.
6. **Bottom of the box:** the game name, a character and your own text. Tick *Look underneath* in the preview to see it.

The **3D preview** shows the filled box (drag to turn, tick *Show the lid*); **Flat pieces** shows what gets printed and cut.

Export: **Template PDF** has instructions and every piece at actual size, split over pages when a piece is larger than the paper. **Print & cut** makes a PDF with registration marks and a DXF for each page. **Cut files** writes plain DXF and SVG.

The cut settings for 250 g paper are not set by the app. Cut a small test piece first. This feature has not been tested on a Cameo 5 Alpha.

### Lidded box

Switch **Design** at the top of the Inserts panel to *Lidded box*. The box is a base tray plus a lid that slides over it like a shoe box. Press **Fit to my tray** to size it around the tray you designed (a little free space per side and above), or type the size of anything else you want to store. Settings: free space around and above the contents, lid skirt depth (20 mm by default, overlapping the base by about the same) and lid play per side (0.5 mm). The report warns if the lid is deeper than the base or overlaps too little. The base and lid are cut from two sheets of A4; both are built like the tray (fold the walls up, glue the corner tabs inside the short end walls). Dry-fit the lid before gluing it: if it is too tight or loose, change the lid play and cut a new lid. Exports are the same as for the tray (DXF, SVG, PDF, instructions).

### Renaming cards
The rulebook refers to cards by name (`![](card:Name|35)`). Renaming a card, in the Deck Manager or by importing a spreadsheet, updates those references in every rulebook. If a rulebook mentions a name no card has, **Fix missing cards…** appears under the page preview: pick the right card for each name. A reference is left alone while another card still has the old name or number.

### Deleting several cards
Ticking and highlighting are different. A tick means "print this card"; a highlight (click, Shift+click, Ctrl+click, Ctrl+A) is what **Delete**, **Duplicate** and **Set qty** act on. To delete many cards, either highlight them and press **Delete** (button or key), or tick them and press **Delete ticked…**, which removes the ticked cards currently shown (search and group filter apply). Both ask first, and there is no undo; closing the project without saving brings the cards back.
