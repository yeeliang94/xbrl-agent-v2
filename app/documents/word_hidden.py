"""Take out of a Word document the text its author marked hidden, which Word does not show.

mammoth keeps such text, so the reading copy would print words no person sees in the file, and an agent would
read them as part of the statements. Text can be hidden on its own, by its character style or by its paragraph
style; a table row can be hidden whole. Hidden by a table's style is not looked for. White or tiny text is left:
Word does show it.
"""
from __future__ import annotations

from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from lxml import etree

# What a field is made of stays, since a reader needs both its ends; none of it is text on the page.
_KEPT = {qn("w:rPr"), qn("w:fldChar"), qn("w:instrText")}


def _said(properties, tag: str) -> bool | None:
    """What a w:rPr or w:trPr says of an on-off property; None when it says nothing."""
    found = None if properties is None else properties.find(qn(tag))
    return None if found is None else found.get(qn("w:val")) not in ("0", "false", "off")


class _Styles:
    def __init__(self, element) -> None:
        self.by_id = {style.get(qn("w:styleId")): style for style in element.iter(qn("w:style"))}
        self.default = next((style.get(qn("w:styleId")) for style in element.iter(qn("w:style"))
                             if style.get(qn("w:type")) == "paragraph" and style.get(qn("w:default")) in ("1", "true")),
                            None)

    def hides(self, style_id: str | None) -> bool:
        """What a style says replaces what it is based on says: Word 16.115 does this, though its documentation can be
        read as the two cancelling out. Only a paragraph's and a character's style cancel out (`_hidden`)."""
        seen = set()
        while style_id in self.by_id and style_id not in seen:       # a style can be based on itself in a bad file
            seen.add(style_id)
            style = self.by_id[style_id]
            if (said := _said(style.find(qn("w:rPr")), "w:vanish")) is not None:
                return said
            based_on = style.find(qn("w:basedOn"))
            style_id = None if based_on is None else based_on.get(qn("w:val"))
        return False


def _hidden(run, styles: _Styles) -> bool:
    properties = run.find(qn("w:rPr"))
    if (said := _said(properties, "w:vanish")) is not None:
        return said
    style = None if properties is None else properties.find(qn("w:rStyle"))
    by_character = styles.hides(None if style is None else style.get(qn("w:val")))
    paragraph = next(run.iterancestors(qn("w:p")), None)
    style = None if paragraph is None else paragraph.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
    by_paragraph = styles.hides(styles.default if style is None else style.get(qn("w:val")))
    return by_character != by_paragraph          # Word's rule: hidden by both shows again


def _clean(root, styles: _Styles) -> bool:
    """Whether anything was taken out."""
    rows = [row for row in root.iter(qn("w:tr")) if _said(row.find(qn("w:trPr")), "w:hidden")]
    for row in rows:
        row.getparent().remove(row)
    parts = [part for run in list(root.iter(qn("w:r"))) if _hidden(run, styles) for part in run
             if part.tag not in _KEPT]
    for part in parts:
        part.getparent().remove(part)
    return bool(rows or parts)


def remove_hidden_text(document) -> bool:
    """Remove it from the document's body, footnotes and endnotes. Whether there was any."""
    styles = _Styles(document.styles.element)
    changed = _clean(document.element.body, styles)
    for relation in document.part.rels.values():
        if relation.reltype in (RELATIONSHIP_TYPE.FOOTNOTES, RELATIONSHIP_TYPE.ENDNOTES):
            notes = relation.target_part
            root = parse_xml(notes.blob)
            if _clean(root, styles):
                notes._blob = etree.tostring(root, encoding="UTF-8", standalone=True)   # noqa: SLF001 - no setter
                changed = True
    return changed
