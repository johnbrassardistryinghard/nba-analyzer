/* Moneyball page (site/money_page.py): the player whiteboard card and the replace-a-star picker. */
window.MB={};
MB.board=function(D,F){

const $=id=>document.getElementById(id);
const usd=v=>v==null?"—":(v<0?"−":"")+"$"+(Math.abs(v)/1e6).toFixed(1)+"M";
const sg=(v,d=2)=>v==null?"—":(v>0?"+":v<0?"−":"")+Math.abs(v).toFixed(d);
const sel=$("mbp");
D.slice().sort((a,b)=>(b.wins??-99)-(a.wins??-99)).forEach(p=>{const o=document.createElement("option");
  o.value=p.id;o.textContent=p.n+" ("+p.t+")";sel.appendChild(o);});
function card(p){
  let rows="";
  F.feats.forEach(c=>{const avg=c==="scoring"?0:F.league[c];
    rows+=`<tr><td class="l">${F.labels[c]}</td><td>${c==="scoring"?sg(p.x[c],1):(p.x[c]??0).toFixed(1)}</td>`+
      `<td>${c==="scoring"?"0.0":avg.toFixed(1)}</td><td>× ${sg(F.w[c])}</td><td class="${p.c[c]>0?"pos":p.c[c]<0?"neg":""}">${sg(p.c[c])}</td>`+
      `<td>${sg(p.w[c],1)}</td></tr>`;});
  rows+=`<tr><td class="l">Being on the floor (average player vs bench)</td><td></td><td></td><td></td><td>${sg(p.base-F.repl)}</td><td>${sg(p.w.minutes,1)}</td></tr>`;
  rows+=`<tr><td class="l">Defense (on-court results)</td><td></td><td></td><td></td><td class="${p.def>0?"pos":p.def<0?"neg":""}">${sg(p.def)}</td><td>${sg(p.w.defense,1)}</td></tr>`;
  const verdict=p.sur==null?"No salary on file.":p.sur>0?`A bargain: worth ${usd(p.sur)} more than his salary.`:
    `Paid ${usd(-p.sur)} more than the formula says he is worth.`;
  return `<div class="cards two-up" style="margin-bottom:14px">`+
    `<div class="card"><div class="k">Rating</div><div class="v">${sg(p.rt)}</div><div class="s">points per 100 possessions vs an average player (offense ${sg(p.off)}, defense ${sg(p.def)})</div></div>`+
    `<div class="card"><div class="k">Wins added</div><div class="v">${sg(p.wins,1)}</div><div class="s">over a bench player, full-season pace, ${p.mpg??"—"} minutes a game</div></div>`+
    `<div class="card"><div class="k">Worth vs salary</div><div class="v">${usd(p.worth)}</div><div class="s">paid ${usd(p.sal)}. ${verdict}</div></div></div>`+
    `<div class="tablewrap"><table class="data"><thead><tr><th>Stat</th><th>His per 36</th><th>League avg</th><th>Weight</th><th>Points per 100</th><th>Wins</th></tr></thead>`+
    `<tbody>${rows}<tr><td class="l"><b>Total</b></td><td></td><td></td><td></td><td><b>${sg(p.rt-F.repl)}</b></td><td><b>${sg(p.wins,1)}</b></td></tr></tbody></table></div>`+
    `<p class="caption">Wins × ${usd(F.rate)} per win + the ${usd(F.minsal)} minimum salary = worth ${usd(p.worth)}. `+
    `Points per 100 here are counted above a bench player (replacement level ${sg(F.repl)}).${p.k?` <a href="players/${p.k}.html">Player page</a>.`:""}</p>`;
}
function draw(){const p=D.find(x=>String(x.id)===sel.value);$("mbcard").innerHTML=p?card(p):"";}
sel.addEventListener("change",draw);
const want=new URLSearchParams(location.hash.slice(1)).get("p");if(want)sel.value=want;draw();
};
MB.replace=function(S){
const $=id=>document.getElementById(id);
const usd=v=>v==null?"—":"$"+(Math.abs(v)/1e6).toFixed(1)+"M";
const sel=$("mbs");S.forEach((s,i)=>{const o=document.createElement("option");o.value=i;
  o.textContent=s.n+" ("+s.t+"), "+usd(s.sal);sel.appendChild(o);});
function draw(){const s=S[+sel.value];
  let h=`<p><b>${s.n}</b> adds <b>${s.wins.toFixed(1)}</b> wins for <b>${usd(s.sal)}</b>.</p>`;
  if(!s.combos.length){h+="<p>No one or two players elsewhere add as many wins for less money.</p>";}
  else{h+=`<div class="tablewrap"><table class="data"><thead><tr><th>Replace him with</th><th>Wins together</th><th>Salary together</th><th>Money saved</th></tr></thead><tbody>`+
    s.combos.map(c=>`<tr><td class="l">${c.names.map((n,i)=>n+" <span class='muted'>"+c.teams[i]+"</span>").join(" + ")}</td>`+
      `<td>${c.wins.toFixed(1)}</td><td>${usd(c.salary)}</td><td class="pos">${usd(s.sal-c.salary)}</td></tr>`).join("")+`</tbody></table></div>`;}
  $("mbrep").innerHTML=h;}
sel.addEventListener("change",draw);draw();
};
