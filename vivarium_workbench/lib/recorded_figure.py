"""Dependency-free study figure for recorded native runs (same data as runs.db)."""
from __future__ import annotations
import json
import base64
import struct


def recorded_study_figure(cycle: dict | None, runs: list[dict]) -> str:
    # Use only inert serialized data; never render imported prose as executable HTML.
    def encode(grid):
        ny, nx = len(grid), len(grid[0])
        values = [v for row in grid for v in row]
        return {"ny":ny,"nx":nx,"data":base64.b64encode(struct.pack("<"+"f"*len(values),*values)).decode()}
    rows = [{"id":r["run_id"],"label":r["label"],"params":r["params"],
             "provenance":r["provenance"],
             "series":[[v["time"],v["state"].get("conversion")] for v in r["samples"]],
             "preview":{name:encode(g) for name,g in r["samples"][-1]["state"].get("preview",{}).items()}} for r in runs]
    # Compact enough to keep one study figure independently browsable.
    data = json.dumps({"cycle":cycle,"runs":rows},separators=(",",":"),allow_nan=False).replace("<","\\u003c")
    return """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>html{color-scheme:light dark}body{margin:0;font:14px system-ui;line-height:1.45}main{max-width:960px;margin:auto;padding:12px}
h2,h3{margin:.8em 0 .3em}p{margin:.3em 0 .7em}label{display:block}select{max-width:100%;width:100%;padding:6px;font:inherit}pre{white-space:pre-wrap;overflow-wrap:anywhere}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:5px;border-bottom:1px solid #8885}
#fields{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}canvas{width:100%;height:auto;display:block;image-rendering:pixelated}
svg{width:100%;height:230px;display:block;} .small{opacity:.7;font-size:.9em} strong{font-weight:600}
@media(max-width:450px){#fields{grid-template-columns:1fr 1fr}}
</style><main>
<h2>Recorded discovery evidence</h2><p id="question"></p><p id="claim"></p><details open><summary>Hypotheses, predictions and evaluation</summary><div id="eval"></div></details>
<h3>Inspect a recorded execution</h3><label for="run">Run (original ID retained)</label><select id="run"></select>
<p id="stats"></p><svg id="plot" role="img" aria-label="Recorded conversion trajectory" viewBox="0 0 600 230"></svg>
<div id="fields"></div><p class="small">Spatial previews are final block averages, not interpolated time frames. Numerical values and source authority are from the original records.</p>
<details><summary>Execution parameters and evidence provenance</summary><pre id="metadata"></pre></details>
<h3>Synthesize → question</h3><p id="next"></p><p id="limits" class="small"></p><p class="small">Recorded evidence only; no live execution or reconstructed engine state.</p>
</main><script type="application/json" id="data">""" + data + """</script><script>
(()=>{const d=JSON.parse(document.getElementById('data').textContent), $=id=>document.getElementById(id), c=d.cycle||{};
const append=(node,kind,text)=>{const e=document.createElement(kind);e.textContent=text;node.append(e);return e};
$('question').textContent=c.question?.question||'';$('claim').textContent=c.synthesis?.explanation?.claim||'';
$('next').textContent=c.synthesis?.next_question||'';$('limits').textContent=(c.synthesis?.validation_issues||[]).join('; ');
const table=append($('eval'),'table',''), head=append(table,'tr','');['Arm','Held-out mean','SD','n','Recorded verdict'].forEach(x=>append(head,'th',x));
Object.entries(c.evaluation?.arm_statistics||{}).forEach(([arm,metrics])=>{const s=metrics[c.measure];if(!s)return;const tr=append(table,'tr','');[arm,s.mean.toPrecision(5),s.sd.toPrecision(3),s.n,c.evaluation.verdicts?.[arm]||'control'].forEach(x=>append(tr,'td',x))});
if(c.preregistration?.regime)append($('eval'),'p','Selected regime: '+JSON.stringify(c.preregistration.regime));
if(c.prediction_table?.length){const det=append($('eval'),'details','');append(det,'summary','Candidate predictions (mean ± SD)');const t=append(det,'table',''),h=append(t,'tr','');['Hypothesis',c.axis,'Mean','SD','n'].forEach(x=>append(h,'th',x));c.prediction_table.forEach(p=>{const tr=append(t,'tr','');[p.hypothesis,p[c.axis],p.mean.toPrecision(5),p.sd.toPrecision(3),p.n].forEach(x=>append(tr,'td',x))})}
for(const r of d.runs){let o=append($('run'),'option',r.label+' · '+r.id.slice(0,10));o.value=r.id}
if(c.selected_record)$('run').value=c.selected_record;
const render=()=>{const r=d.runs.find(x=>x.id===$('run').value);if(!r)return;const m=r.provenance.measurements||{}, fmt=(x,s=1,d=3)=>typeof x==='number'?(x*s).toFixed(d):'—';
$('stats').textContent='Final conversion '+fmt(m.conversion,100,2)+'% · alignment 1 '+fmt(m.alignment1)+' · alignment 2 '+fmt(m.alignment2)+' · '+r.provenance.authority;
$('metadata').textContent=JSON.stringify({run_id:r.id,parameters:r.params,provenance:r.provenance},null,2);
const pts=r.series.filter(p=>typeof p[1]==='number'), maxX=Math.max(1,...pts.map(p=>p[0])),maxY=Math.max(.01,...pts.map(p=>p[1]))*1.1, X=x=>56+x/maxX*520,Y=y=>195-y/maxY*168;
$('plot').innerHTML='<path d="M56 20V195H580" stroke="currentColor" opacity=".5" fill="none"/><text x="56" y="14" fill="currentColor">Conversion fraction</text><text x="580" y="220" text-anchor="end" fill="currentColor">Ticks</text><text x="50" y="199" text-anchor="end" fill="currentColor">0</text><text x="50" y="28" text-anchor="end" fill="currentColor">'+maxY.toFixed(2)+'</text><path d="'+pts.map((p,i)=>(i?'L':'M')+X(p[0])+' '+Y(p[1])).join(' ')+'" stroke="#15969a" stroke-width="2.5" fill="none"/>'+pts.map(p=>'<circle cx="'+X(p[0])+'" cy="'+Y(p[1])+'" r="3" fill="#15969a"><title>'+p[0]+': '+p[1].toFixed(5)+'</title></circle>').join('');
$('fields').replaceChildren();for(const [name,g] of Object.entries(r.preview)){const el=append($('fields'),'div',''), cv=append(el,'canvas',''),raw=Uint8Array.from(atob(g.data),x=>x.charCodeAt(0)),values=new Float32Array(raw.buffer),max=Math.max(0,...values);append(el,'p',name.replace('field_','Field ')+' · 0–'+max.toPrecision(3));cv.width=g.nx;cv.height=g.ny;const ctx=cv.getContext('2d');for(let y=0;y<g.ny;y++)for(let x=0;x<g.nx;x++){const z=max>0?values[y*g.nx+x]/max:0;ctx.fillStyle='rgb('+Math.round(24+225*z)+','+Math.round(35+145*z)+','+Math.round(80+22*z)+')';ctx.fillRect(x,g.ny-1-y,1,1)}}
};$('run').onchange=render;render();})();</script></html>"""
