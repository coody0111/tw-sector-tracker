"""點外面就關、開關順暢（2026-12-30 Cody，docs/design/specs/2026-12-30-drawer-close.md）。"""
import json
import subprocess
from datetime import date

import pytest

from export.index_generator import generate
from tests.test_index_generator import _sample_meta_perf, _sample_prices_df, _sample_universe_df


@pytest.fixture()
def html(tmp_path):
    out = tmp_path / "index.html"
    generate(date(2026, 12, 30), _sample_meta_perf(), _sample_universe_df(), {}, {}, _sample_prices_df(), {},
             output_path=str(out))
    return out.read_text(encoding="utf-8")


def test_click_outside_closes_only_the_top_layer(html):
    listeners = html.split("document.addEventListener('pointerdown'", 1)[1].split("let _panelStocks", 1)[0]
    script = """
    let _pressTarget=null, _releaseTarget=null, open=true; const on={}, calls=[];
    const body={classList:{contains:()=>open}}, inner={id:''}, card={id:'stockCardBackdrop'}, help={id:'indicatorDialog'};
    const document={body,addEventListener:(name,fn)=>on[name]=fn};
    const closeStockCard=()=>calls.push('card'), closeIndicatorHelp=()=>calls.push('help'), closeSectorDrawer=()=>calls.push('drawer');
    document.addEventListener('pointerdown'""" + listeners + """
    const run=(down,up,click=up)=>{calls.length=0;on.pointerdown({target:down});on.pointerup({target:up});on.click({target:click});return calls.join()};
    const out=[run(body,body),run(card,card),run(help,help),run(inner,inner),run(inner,inner,body),run(inner,body),run(inner,card,card),run(body,inner,body),run(card,inner,card)];
    open=false; out.push(run(body,body)); console.log(JSON.stringify(out));
    """
    result = subprocess.run(["node", "-"], input=script, text=True, encoding="utf-8", capture_output=True)
    assert result.returncode == 0, result.stderr
    # 裡面點、從裡拖到外、從外拖到裡（click 算在共同外層）、側欄沒開：都不關
    assert json.loads(result.stdout) == ["drawer", "card", "help"] + [""] * 7


def test_drawer_content_stays_until_it_has_slid_out(html):
    body = html.split("function closeSectorDrawer()", 1)[1].split("\n}\n", 1)[0]
    assert "setTimeout(() => document.getElementById('drawerContent').replaceChildren(), 240)" in body
    assert "clearTimeout(_drawerClear);" in html.split("function selectGroup(", 1)[1].split("function closeSectorDrawer", 1)[0]


def test_opening_from_the_table_keeps_page_position(html):
    """從主表點族群，後面的頁面不可以被捲去方塊區；只有連結或搜尋進來才捲。"""
    assert "scrollIntoView" not in html.split("function selectGroup(", 1)[1].split("function closeSectorDrawer", 1)[0]
    assert "scrollIntoView" in html.split("function openFromHash()", 1)[1].split("openFromHash();", 1)[0]


def test_dim_layer_never_blocks_clicks_when_closed(html):
    rule = html.split("body::after{", 1)[1].split("}", 1)[0]
    assert "pointer-events:none" in rule and "transition:opacity" in rule
    assert "scrollbar-gutter:stable" in html
