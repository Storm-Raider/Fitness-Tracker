import re

import pytest


def _links(html: str, start: str) -> list[str]:
    """The hrefs between `start` and the end of the element's block of links."""
    return re.findall(r'<a href="([^"]+)"', html.split(start, 1)[1].split("</form>", 1)[0].split("<script", 1)[0])


# Regression: ISSUE-002 (2026-05-30): "More" items showed twice in the desktop menu.
@pytest.mark.asyncio
async def test_desktop_menu_lists_each_page_once(client):
    html = (await client.get("/", headers={"Accept": "text/html"})).text
    links = _links(html, 'id="nav-links"')
    links = links[:links.index("/settings") + 1]
    assert "/routines/manage" in links and len(links) == len(set(links))


@pytest.mark.asyncio
async def test_phone_more_sheet_has_routines(client):
    html = (await client.get("/", headers={"Accept": "text/html"})).text
    assert "/routines/manage" in _links(html, 'id="mob-more-sheet"')
