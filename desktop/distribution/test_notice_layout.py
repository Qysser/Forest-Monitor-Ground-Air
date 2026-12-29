"""Static markup and isolated JS notification regression checks."""
import collections
import json
import re
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path

class Markup(HTMLParser):
    def __init__(self):
        super().__init__();self.ids=[];self.cards=[]
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if 'id' in attrs:self.ids.append(attrs['id'])
class Layout(unittest.TestCase):
    def setUp(self):
        self.html=Path(__file__).with_name('index.html').read_text(encoding='utf-8')
    def test_analysis_before_flight_and_secondary_cards(self):
        s=self.html.split('<section id="intelligence"',1)[1].split('</section>',1)[0]
        ordered=['id="evidence"','id="fgCombined"','id="fgPolicyTag"','id="fgFlightMap"','id="weatherRefresh"','id="fgEnvLatest"','id="visualRecords"','id="analysisLog"']
        positions=[s.index(k) for k in ordered]
        self.assertEqual(positions,sorted(positions))
        parser=Markup();parser.feed(self.html)
        for k in ('dialogNotice','dialogNoticeText','toast','toastText','toastDismiss','dialogNoticeDismiss', 'fgFlightMap','weatherRefresh','fgEnvLatest','visualRecords'):
            self.assertEqual(parser.ids.count(k),1)
    def test_notice_survives_modal_transitions_and_dismissal(self):
        a=self.html.index("let lastNoticeLog=");b=self.html.index("function log(title",a)
        f=self.html[a:b]
        a=self.html.index('function dialog(title,body,save=null');b=self.html.index("$('closeDialog').onclick=close",a)
        d=self.html[a:b]
        script="""
const assert=require('node:assert/strict');
const elems={};
function $(id){return elems[id]??=( {hidden:false,open:false,textContent:'',classList:{toggle(){},add(){},remove(){}},showModal(){this.open=true},close(){this.open=false},addEventListener(){}} )}
let logs=[],modalSave; function api(path,body){logs.push([path,body]);return Promise.resolve()}
"""+f+d+"""
toast('Weather request queued');
assert.equal($('toast').hidden,false);assert.equal($('toastText').textContent,'Weather request queued');
dialog('settings','');assert.equal($('toast').hidden,true);assert.equal($('dialogNotice').hidden,false);
assert.equal($('dialogNoticeText').textContent,'Weather request queued');
toast('Camera error',true);assert.equal($('dialogNoticeText').textContent,'Camera error');
dialog('second','');assert.equal($('dialogNotice').hidden,false);
close();assert.equal($('toast').hidden,false);assert.equal($('toastText').textContent,'Camera error');
dialog('third','');$('dialogNoticeDismiss').onclick();assert.equal($('dialogNotice').hidden,true);
close();assert.equal($('toast').hidden,true);assert.equal(logs.length,2);
assert.equal(logs[1][1].error,true);
"""
        subprocess.run(["node","-e",script],check=True)
if __name__=='__main__':unittest.main()
