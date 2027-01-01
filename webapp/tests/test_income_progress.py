"""Exercise the real INCOME navigation and progress scripts without a server."""
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
from unittest.mock import Mock

import pytest

from income.progress import LOADING_PAGE, SCRIPT, send_loading


def test_initial_loading_response():
    handler=Mock(wfile=BytesIO())
    send_loading(handler)
    handler.send_header.assert_any_call('Cache-Control','no-store')
    handler.send_header.assert_any_call('Content-Length',str(len(LOADING_PAGE)))
    assert handler.wfile.getvalue()==LOADING_PAGE
    assert b'<progress aria-label' in LOADING_PAGE
    assert b'<form' not in LOADING_PAGE


@pytest.mark.skipif(not shutil.which('node'),reason='Node required')
def test_income_form_progress_and_navigation():
    app=(Path(__file__).resolve().parents[1]/'app.py').read_text(encoding='utf-8-sig')
    assert 'if not cached_review and parse_qs' in app
    submit=app.split('const heavyActionLabels =',1)[1].split('const isHomePage',1)[0]
    submit='const heavyActionLabels ='+submit.replace('{{','{').replace('}}','}').replace("\\\\'","\\'")
    navigation=LOADING_PAGE.decode().split('<script>')[1].split('</script>')[0]
    script="""
    const assert=require('node:assert/strict');
    const location=new URL('http://localhost/income?x=1');
    location.replace=href=>location.href=href;
    const history={replaceState:(state,title,url)=>location.replace(url)};
    const bar={hidden:true},events={},globalWorkDetail={};
    const document={getElementById:()=>bar,addEventListener:(k,f)=>events[k]=f};
    let depth=0, tick;
    const setTimeout=fn=>fn(),setInterval=fn=>{tick=fn;return 1},clearInterval=()=>tick=null;
    const window={location,setTimeout,addEventListener:document.addEventListener};
    function beginGlobalWork(){depth++}
    function endGlobalWork(){depth--}
    """+navigation+"""
    assert.equal(location.searchParams.get('income_loading'),'1');
    """+SCRIPT+submit+"""
    assert.equal(location.search,'?x=1');
    for(const path of ['/income/load','/income/cash/monthly-master','/income/cash/monthly-generate',
                       '/income/cash/monthly-evaluate','/income/cash/monthly-refresh']){
      const event={submitter:{formAction:path}};
      events.submit({...event,defaultPrevented:true});
      assert.equal(depth,0);
      events.submit(event);
      events.submit(event);
      assert.equal(depth,1);
      assert.equal(bar.hidden,false);
      tick();
      assert.match(globalWorkDetail.textContent,/seconds elapsed/);
      events.pageshow();
      assert.equal(depth,0);
      assert.equal(bar.hidden,true);
    }
    events.submit({submitter:{formAction:'/income/sell-pe'}});
    assert.equal(bar.hidden,true);
    """
    subprocess.run(['node'],input=script.encode(),check=True)
