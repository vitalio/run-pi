import unittest

import helpers  # noqa: F401
import textdoc
from textdoc import doc_heading, doc_row, doc_text, plain_text, styled_text
import ctl
from config import defaults

DOC = [doc_heading("Title"), doc_text("Intro line."), doc_row("  p pause the step", "p"),
       doc_row("  Ctrl+F6 open the menu", "Ctrl+F6"), doc_text(),
       doc_row("averyveryverylongkeyname value", "averyveryverylongkeyname")]


def words(text):
    return text.split()


class PlainTextTest(unittest.TestCase):
    def test_plain_text_keeps_every_line(self):
        self.assertEqual(plain_text(DOC), "Title\nIntro line.\n  p pause the step\n"
                         "  Ctrl+F6 open the menu\n\naveryveryverylongkeyname value\n")
        self.assertEqual(plain_text([]), "")

    def test_row_must_start_with_its_key(self):
        for line, key in (("  p pause", "x"), ("  p pause", ""), ("x  p", "p")):
            with self.subTest(line=line, key=key):
                with self.assertRaises(ValueError):
                    doc_row(line, key)


class StyledTextTest(unittest.TestCase):
    def test_margins_on_every_side_and_width(self):
        doc = ctl.ctl_help_doc(defaults())
        for width in (40, 90):
            with self.subTest(width=width):
                lines = styled_text(doc, width).split("\n")
                self.assertEqual((lines[0], lines[-2], lines[-1]), ("", "", ""))
                for line in lines:
                    if line:
                        self.assertTrue(line.startswith(" " * textdoc.DOC_MARGIN_X))
                        self.assertLessEqual(len(line), width - textdoc.DOC_MARGIN_X)
                self.assertEqual(words(styled_text(doc, width)), words(plain_text(doc)))

    def test_rows_align_descriptions_per_run(self):
        lines = styled_text(DOC, 80).split("\n")
        (pause,) = [line for line in lines if "pause the step" in line]
        (menu,) = [line for line in lines if "open the menu" in line]
        self.assertEqual(pause.index("pause"), menu.index("open"))
        self.assertEqual(menu.index("open"), menu.index("Ctrl+F6") + len("Ctrl+F6")
                         + textdoc.DOC_ROW_GAP)

    def test_wide_key_puts_description_below(self):
        lines = styled_text(DOC, 30).split("\n")
        at = lines.index("  averyveryverylongkeyname")
        self.assertEqual(lines[at + 1].split(), ["value"])

    def test_styles_wrap_headings_and_keys_only(self):
        text = styled_text(DOC, 80, "<H>", "<K>", "</>")
        self.assertEqual(text.count("<H>Title</>"), 1)
        self.assertEqual(text.count("<K>p</>"), 1)
        self.assertEqual(text.count("<K>Ctrl+F6</>"), 1)
        self.assertEqual(text.count("<H>"), 1)
        self.assertEqual(text.count("</>"), 4)

    def test_tiny_width_still_lays_out(self):
        self.assertEqual(words(styled_text(DOC, 1)), words(plain_text(DOC)))


class MarkdownDocTest(unittest.TestCase):
    def test_headings_and_paragraphs(self):
        doc = textdoc.markdown_doc("# Wrapper\n## Keys ##\n#tag\n\n  - item  \n# \n")
        self.assertEqual(doc, [textdoc.doc_heading("Wrapper"), textdoc.doc_heading("Keys"),
                               textdoc.doc_text("#tag"), textdoc.doc_text(),
                               textdoc.doc_text("  - item"), textdoc.doc_text("#")])

    def test_control_characters_are_replaced(self):
        ((_, line, _),) = textdoc.markdown_doc("\x1b[31mred\tx\x07")
        self.assertEqual(line, "\ufffd[31mred    x\ufffd")

    def test_empty_text_is_empty(self):
        self.assertEqual(textdoc.markdown_doc(""), [])


if __name__ == "__main__":
    unittest.main()
