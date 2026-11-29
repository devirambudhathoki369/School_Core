"""Taking text off a page while leaving its pictures and lines where they are."""

import pikepdf

SHOWS = {"Tj", "TJ", "'", '"'}


def strip_text(pdf, page):
    """Remove every letter drawn on a page, also inside the forms it uses."""
    page.contents_coalesce()
    tokens = without_text(page)
    resources = page.obj.get("/Resources")
    page.Contents = pdf.make_stream(pikepdf.unparse_content_stream(tokens))
    if resources is not None:
        page.obj.Resources = strip_forms(pdf, resources, 0)


def without_text(holder):
    out = []
    for op in pikepdf.parse_content_stream(holder):
        name = str(op.operator)
        if name in SHOWS:
            if name in ("'", '"'):
                out.append(pikepdf.ContentStreamInstruction([], pikepdf.Operator("T*")))
            continue
        out.append(op)
    return out


def strip_forms(pdf, resources, depth):
    if depth > 4:
        return resources
    # a copy: a form can be shared with a page that keeps its text
    resources = pikepdf.Dictionary(resources)
    if "/XObject" not in resources:
        return resources
    xobjects = pikepdf.Dictionary(resources.XObject)
    for name, item in list(xobjects.items()):
        if item.get("/Subtype") != pikepdf.Name.Form:
            continue
        made = pdf.make_stream(pikepdf.unparse_content_stream(without_text(item)))
        for key, value in item.items():
            if key not in ("/Length", "/Filter", "/DecodeParms"):
                made[key] = value
        if "/Resources" in made:
            made.Resources = strip_forms(pdf, made.Resources, depth + 1)
        xobjects[name] = pdf.make_indirect(made)
    resources.XObject = xobjects
    return resources
