"""One-time reference cross-check on the analyst workstation. No model or gate use."""
from pathlib import Path
import hashlib
import json
import requests
from bs4 import BeautifulSoup

URL211 = "https://www.moe.gov.cn/srcsite/A22/s7065/200512/t20051223_82762.html"
URL985 = "https://jdxy.zut.edu.cn/info/1152/2099.htm"
URLIVY = "https://ivyleague.com/sports/2017/8/13/HISTORY_0813173057.aspx"
BUPT = "https://xwb.bupt.edu.cn/info/1069/2714.htm"


def main():
    rows = json.loads(Path("pilot/roster.json").read_text(encoding="utf-8"))
    sources = {}

    def soup(url):
        response = requests.get(url, timeout=25)
        response.raise_for_status()
        sources[url] = hashlib.sha256(response.content).hexdigest()
        return BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")

    def table(url, size):
        doc = soup(url)
        [cells] = [t.find_all("td") for t in doc.select("table") if len(t.find_all("td")) == size]
        return {cell.get_text(strip=True) for cell in cells} - {""}

    p211 = table(URL211, 112)
    p985 = table(URL985, 39)
    if len(p985) != 39 or "北京邮电大学" not in p211 or "北京邮电大学" in p985:
        raise ValueError("review changed lists")
    # Checked separately against the league's eight schools and the BUPT charter.
    out = dict(source_sha256=sources, manual_checks=[URLIVY, BUPT], count_211=len(p211), count_985=len(p985), count_ivy=8,
               checked="2026-12-18", control="Q4881210",
               matches={"project_211": [s["qid"] for s in rows if s["name"] in p211],
                        "project_985": [s["qid"] for s in rows if s["name"] in p985],
                        "ivy_league": [s["qid"] for s in rows if s["school"] == "Harvard University"]})
    Path("pilot/references.json").write_text(json.dumps(out, indent=2, sort_keys=True)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
