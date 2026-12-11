"""Install the geographic monitoring map into Forest Guard Desktop V1."""
from pathlib import Path
import shutil

HEAD = '''<!-- FG_MAP_V1 -->
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" integrity="sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=" crossorigin="anonymous">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" integrity="sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=" crossorigin="anonymous"></script>
<style>
#fgGeo{height:320px;background:#17291f;position:relative;z-index:0}
#fgGeo .leaflet-tile-pane{filter:grayscale(.72) sepia(.35) hue-rotate(35deg) saturate(.8) brightness(.77)}
#fgGeo .leaflet-control-zoom a{background:#17291f;color:#b8d98f;border-color:#49624e}
#fgGeo .leaflet-control-attribution{background:#17291fee;color:#eaf1e7;font-size:10px}
#fgGeo .leaflet-control-attribution a{color:#b8d98f}
#fgGeo .leaflet-popup-content-wrapper,#fgGeo .leaflet-popup-tip{background:#17291f;color:#eaf1e7}
#fgGeo .leaflet-tooltip{background:#17291f;color:#b8d98f;border:1px solid #73ad52}
#fgMapStatus{font-size:11px;color:#b8d98f;padding:5px 0}
#fgMapTools{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0}
</style>
'''
MAP = '''<div id="fgGeo" class="map" aria-label="Registered sensor geographic map"></div><div id="fgMapTools"><button class="btn small ghost" id="fgFit">Fit sensors</button><button class="btn small ghost" id="fgAdd">Pick sensor location</button></div><div id="fgMapStatus" role="status">Loading geographic map...</div><div class="mapcaption"><span>Registered locations · not live aircraft telemetry</span><span id="zoneCaption">Zone diameter: 500 m</span></div>'''
JS = '''
// FG_MAP_V1: render only registered sensors and stored zone centers.
let fgMap,fgLayers,fgSignature='',fgPick=false,fgFitted=false;
const fgStatus=document.getElementById('fgMapStatus');
function fgRefresh(){
 if(!window.L){fgStatus.textContent='Map library unavailable — check Internet and restart. Coordinates remain in Sensor registry.';return;}
 if(!state)return;
 const points=state.sensors.filter(s=>Number.isFinite(s.latitude)&&Number.isFinite(s.longitude));
 if(!fgMap){
  fgMap=L.map('fgGeo',{scrollWheelZoom:false,zoomControl:true}).setView([45.75,21.23],13);
  const tiles=L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',referrerPolicy:'strict-origin-when-cross-origin'});
  tiles.on('tileerror',()=>{fgStatus.textContent='Map tiles unavailable — sensor positions are still shown.';});
  tiles.on('load',()=>{fgStatus.textContent=fgPick?'Click map to enter sensor coordinates.':'Geographic map · registered sensors';});tiles.addTo(fgMap);
  fgLayers=L.layerGroup().addTo(fgMap);L.control.scale({imperial:false}).addTo(fgMap);
  const fit=()=>{if(points.length||state.sensors.length){const p=state.sensors.filter(s=>Number.isFinite(s.latitude)&&Number.isFinite(s.longitude));if(p.length)fgMap.fitBounds(L.latLngBounds(p.map(s=>[s.latitude,s.longitude])).pad(.4),{maxZoom:16,padding:[25,25]});}};
  $('fgFit').onclick=fit;
  $('fgAdd').onclick=()=>{fgPick=!fgPick;$('fgAdd').textContent=fgPick?'Cancel selection':'Pick sensor location';fgStatus.textContent=fgPick?'Click map to enter sensor coordinates.':'Geographic map · registered sensors';};
  fgMap.on('click',e=>{if(!fgPick)return;fgPick=false;$('fgAdd').textContent='Pick sensor location';openDialog('sensor');$('sensorLat').value=e.latlng.lat.toFixed(7);$('sensorLon').value=e.latlng.lng.toFixed(7);$('sensorId').value='';$('sensorId').focus();fgStatus.textContent='Verify the coordinates before saving.';});
  new ResizeObserver(()=>fgMap.invalidateSize({pan:false})).observe($('fgGeo'));
  if(points.length){fit();fgFitted=true;}
 }
 const zones=state.zones||[], diameter=state.settings.diameter;
 const sig=JSON.stringify([points.map(s=>[s.id,s.latitude,s.longitude,s.zone]),zones,diameter]);
 if(sig===fgSignature)return;fgSignature=sig;fgLayers.clearLayers();
 const active=new Set(points.map(s=>s.zone));
 zones.filter(z=>active.has(z.id)).forEach(z=>L.circle([z.lat,z.lon],{radius:diameter/2,color:'#81b85a',weight:2,fillColor:'#a4c947',fillOpacity:.14,dashArray:'6 5',interactive:false}).addTo(fgLayers));
 points.forEach(s=>L.circleMarker([s.latitude,s.longitude],{radius:7,color:'#d3e6ba',fillColor:'#73ad52',fillOpacity:1,weight:2}).bindTooltip(esc(s.id),{permanent:true,direction:'top'}).bindPopup(`<strong>${esc(s.id)}</strong><br>${s.latitude.toFixed(7)}, ${s.longitude.toFixed(7)}<br>Weather zone ${esc(s.zone)}`).addTo(fgLayers));
 if(!fgFitted&&points.length){fgMap.fitBounds(L.latLngBounds(points.map(s=>[s.latitude,s.longitude])).pad(.4),{maxZoom:16});fgFitted=true;}
}
const fgPaint=paint;paint=function(){fgPaint();fgRefresh();};fgRefresh();
'''

def patch(root):
    root=Path(root); h=root/'index.html'; p=root/'forestguard.py'
    old=h.read_text(encoding='utf-8'); py=p.read_text(encoding='utf-8')
    if 'FG_MAP_V1' in old:return False
    start=old.index('<div class="map">');end=old.index('</article>',start)
    new=old[:start]+MAP+old[end:]
    new=new.replace('SCHEMATIC VIEW','GEOGRAPHIC VIEW',1).replace('</head>',HEAD+'</head>',1)
    a=new.index('function setZoom(');b=new.index('\n',a)
    assert 'zoomReset' in new[a:b]
    new=new[:a]+new[b:]
    # Remove legacy schematic-only settings updates.
    legacy='document.querySelector(\'.zonekey\').textContent=`◌ Weather zone · radius ${z/2} m`;const zoneText=$(\'mapSvg\').querySelector(\'text[x="384"]\');zoneText.textContent=`Ø ${z} m`;'
    assert new.count(legacy)==1
    new=new.replace(legacy,'')
    mark='})();\n</script></body></html>'
    assert new.count(mark)==1
    new=new.replace(mark,JS+'\n'+mark)
    anchor="return {'sensors':sensors,'weather':latest,"
    assert py.count(anchor)==1
    py=py.replace(anchor,"return {'sensors':sensors,'zones':self.rows('SELECT * FROM zones'),'weather':latest,")
    compile(py,str(p),'exec')
    for path in (h,p):shutil.copy2(path,path.with_suffix(path.suffix+'.v1-backup'))
    p.write_text(py,encoding='utf-8');h.write_text(new,encoding='utf-8')
    return True
if __name__=='__main__':
    import sys
    print('Map installed' if patch(Path(sys.argv[1]) if len(sys.argv)>1 else Path.cwd()) else 'Already installed')
