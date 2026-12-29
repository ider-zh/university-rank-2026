import unittest

from backend.agents.profiles.wikitext import (
    extract_infoboxes,
    extract_lead,
    normalize_text,
    quote_grounded,
)

ZH_PAGE = """{{Infobox university
| name = 清华大学
| established = 1911年
| location = [[北京]]，中国
| website = https://www.tsinghua.edu.cn
| campus = {{ubl | [[清华园街道|主校区]] | [[深圳大学城|深圳校区]] }}
}}
<!-- 注释不应进入正文 -->
'''清华大学'''是位于[[北京]]的研究型大学，成立于1911年。<ref>某引用</ref>
它以工程与自然科学著称。

== 历史 ==
前身是清华学堂。
"""


class WikitextTest(unittest.TestCase):
    def test_infobox_nested_templates_and_links(self):
        boxes = extract_infoboxes(ZH_PAGE)
        self.assertEqual(len(boxes), 1)
        b = boxes[0]
        self.assertIn("Infobox", b.template)
        self.assertEqual(b.get("established"), "1911年")
        self.assertEqual(b.get("location"), "北京，中国")
        self.assertEqual(b.get("website"), "https://www.tsinghua.edu.cn")
        campus = b.get("campus")
        self.assertIn("主校区", campus)
        self.assertIn("深圳校区", campus)
        self.assertNotIn("[[", campus)
        self.assertNotIn("ubl", campus)

    def test_lead_cut_before_section_and_refs(self):
        lead = extract_lead(ZH_PAGE)
        self.assertIn("清华大学", lead)
        self.assertIn("1911", lead)
        self.assertNotIn("清华学堂", lead)  # later section removed
        self.assertNotIn("某引用", lead)
        self.assertNotIn("<!--", lead)

    def test_quote_grounding_modes(self):
        self.assertTrue(quote_grounded("成立于1911年", ZH_PAGE)[0])
        ok, mode = quote_grounded("清华大学 是位于 北京 的研究型大学", ZH_PAGE)
        self.assertTrue(ok)
        self.assertIn(mode, ("normalized", "compact-normalized", "prefix-normalized"))
        bad, mode = quote_grounded("该校拥有诺贝尔经济学奖得主12人", ZH_PAGE)
        self.assertFalse(bad)
        self.assertEqual(mode, "missing")

    def test_normalize_keeps_digits_order(self):
        # Collapsed normalization keeps single spaces; quote matching also
        # has a whitespace-insensitive compact mode for CJK prose.
        self.assertEqual(normalize_text("成立于  1911 年"), "成立于 1911 年")
        ok, mode = quote_grounded("成立于 1911 年", "成立于1911年，以工程著称。")
        self.assertTrue(ok)
        self.assertEqual(mode, "compact-normalized")


if __name__ == "__main__":
    unittest.main()
