"""Starter material / printer / plotter profiles.

Nothing here is a verified claim about hardware behaviour. Values that come from documentation
or community specifications are marked `verified=False` until the user records real results.
"""
from .model import MaterialProfile, PrinterProfile, PlotterProfile


def starter_materials():
    U = "UNVERIFIED starter value - record your own tested settings."
    L = [
        MaterialProfile(id="m_plain", name="Standard plain paper", paper_size="A4", weight_gsm=80,
                        finish="matte", printer_media="Plain Paper", print_quality="Standard",
                        duplex="auto", drying_time_s=0, cost_per_sheet=0.02, notes=U),
        MaterialProfile(id="m_navigator250", name="Navigator Hard Cover 250 g/m2", manufacturer="Navigator",
                        paper_size="A4", weight_gsm=250, finish="matte", printer_media="Matte / Plain (try Epson Photo Paper Matte)",
                        print_quality="High", duplex="manual", drying_time_s=120, cost_per_sheet=0.15,
                        notes=U + " Heavy stock: expect manual duplex; check the printer's rear-feed rating."),
        MaterialProfile(id="m_obestda160", name="Obestda Waterproof Glossy Photo Paper 160 g/m2",
                        manufacturer="Obestda", paper_size="A4", weight_gsm=160, finish="glossy", coating="single",
                        printer_media="Glossy Photo Paper", print_quality="High", duplex="manual",
                        drying_time_s=300, cost_per_sheet=0.12,
                        notes=U + " Single-sided coating: the back side will not take ink like the front."),
        MaterialProfile(id="m_matte178", name="Double-sided matte photo paper ~178 g/m2", paper_size="A4",
                        weight_gsm=178, finish="matte", coating="double", printer_media="Matte Photo Paper",
                        print_quality="High", duplex="manual", drying_time_s=180, cost_per_sheet=0.14, notes=U),
        MaterialProfile(id="m_matte230", name="Double-sided matte photo paper ~230 g/m2", paper_size="A4",
                        weight_gsm=230, finish="matte", coating="double", printer_media="Matte Photo Paper",
                        print_quality="High", duplex="manual", drying_time_s=180, cost_per_sheet=0.2, notes=U),
        MaterialProfile(id="m_lamcard", name="Laminated cardstock", paper_size="A4", weight_gsm=250,
                        finish="glossy", lamination="glossy pouch", lamination_thickness_mm=0.08,
                        duplex="manual", cost_per_sheet=0.35,
                        notes=U + " Lamination adds thickness per side; record the real value after measuring."),
        MaterialProfile(id="m_holo", name="Holographic laminated cardstock", paper_size="A4", weight_gsm=250,
                        finish="glossy", lamination="holographic film", lamination_thickness_mm=0.1,
                        duplex="manual", cost_per_sheet=0.6,
                        notes=U + " Reflective film can confuse the plotter's optical registration sensor: "
                                  "exclude the registration-mark areas from the film."),
    ]
    return {m.id: m for m in L}


def starter_printers():
    epson = PrinterProfile(
        id="p_epson_l6270", name="Epson EcoTank L6270 (starter profile)",
        paper_sizes=["A4", "A5", "A6", "B5", "US Letter", "10x15 cm", "13x18 cm"],
        margin_top=3.0, margin_bottom=3.0, margin_left=3.0, margin_right=3.0,
        borderless_supported=True, auto_duplex_max_gsm=0.0,
        auto_duplex_sizes=["A4", "US Letter"],
        manual_duplex_notes=("Automatic duplex is documented by Epson for plain paper in specific sizes only; "
                             "the exact supported weight range must be checked in the printer manual. "
                             "Heavy, coated or photo paper should be printed with manual duplex: print the fronts, "
                             "let them dry, reload as described by the job instructions, then print the backs."),
        feed_orientation="Portrait, short edge first, print side up (rear paper feed - verify on your unit)",
        output_orientation="Printed side up in the output tray (verify on your unit)",
        drying_time_s=180,
        recommended_driver=("Select the media type matching the paper (Plain / Matte / Photo Paper Glossy), "
                            "Quality High, disable 'Fit to page', scale 100% / Actual size, "
                            "disable borderless expansion for exact dimensions."),
        verified=False,
        notes=("Starter profile compiled from general documentation of the EcoTank L-series: margins, duplex and "
               "borderless capability are UNVERIFIED for this unit. Edit after test prints."))
    generic = PrinterProfile(id="p_generic", name="Generic printer", notes="Generic profile - edit to match.")
    return {epson.id: epson, generic.id: generic}


def starter_plotters():
    cameo = PlotterProfile(
        id="t_cameo5alpha", name="Silhouette Cameo 5 Alpha (4-mark, unverified)",
        registration="four_L", mark_inset=10.0, mark_length=5.0, mark_thickness=1.0, mark_clearance=2.0,
        min_mark_length=3.0, verified=False,
        notes=("Four L-shaped registration marks (one per corner). Dimensions follow the public Silhouette Card "
               "Maker specification (MIT): 10 mm inset, 5 mm arms, 1 mm line. They have NOT been validated on a "
               "real Cameo 5 Alpha by this application. Check them in Silhouette Studio's Registration Marks "
               "panel, adjust below if your unit/software version differs, and run a test cut."))
    cameo4 = PlotterProfile(
        id="t_three", name="Silhouette 3-mark (older models, unverified)", registration="three_L",
        mark_inset=10.0, mark_length=5.0, mark_thickness=1.0, verified=False,
        notes="Three-mark pattern (two L marks and one filled square) used by other Silhouette machines.")
    none = PlotterProfile(id="t_none", name="No registration marks", registration="none")
    return {p.id: p for p in (cameo, cameo4, none)}
