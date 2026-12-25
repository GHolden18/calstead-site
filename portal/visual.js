// The Visual Center: one block diagram of the whole shop you can tap into (plant, machine, part), plus a flow chart
// for each AI employee. SAMPLE DATA ONLY for now: every shop, job and number in this file is made up.
// app.js calls VisualCenter.show(element, path, linkFor) on #visual/<tab>/<plant>/<machine>/<part>.
// It draws in a shadow root with its own visual.css, and follows the client's --brand color.
(() => {
let root=null,linkFor=()=>null;
const brand=()=>getComputedStyle(root.host).getPropertyValue("--brand").trim()||"#635bff";
const open=o=>{const href=linkFor(o);return href?`<a class="go" href="${href.replace(/&/g,"&amp;").replace(/"/g,"&quot;")}">Open the ${o}</a>`:""};
const num=n=>n.toLocaleString("en-US"),$=(s,r=root)=>r.querySelector(s);
const vendors={harrow:["Harrow Steel Supply","Fixed price to Jun 30"],tallgrass:["Tallgrass Steel","Price follows an index"],bluestem:["Bluestem Plate","Fixed price to Jun 30"],none:["No supplier yet","Order by Feb 15"],ridgeline:["Ridgeline Bending","On time"],lakeland:["Lakeland Coatings","Moved from Feb 5 to Feb 10"],corbin:["Corbin Hardware","On time"]};
const items={quarter:["1/4 in A572 GR 50","31,000 lb short by June","harrow"],half:["1/2 in A36","9,000 lb short by June","harrow"],tenga:["10 ga A1011 SS","Covered","tallgrass"],three8:["3/8 in A36","Covered","bluestem"],three4:["3/4 in A36","6,100 lb short by June","none"],bend:["Long bends","14 ft, sent out","ridgeline"],coat:["Powder coat","Sent out","lakeland"],hw:["Bolts and hardware","Bought","corbin"]};
const jobs={
 enc:{n:"Equipment enclosure",c:"Keystone Power",q:"3 units",due:"Feb 5",ship:"Feb 5",st:"ok",steel:{tenga:6000},use:["coat","hw"],made:84,parts:84,sheets:6,cut:"Done Jan 18",weld:"Done Jan 25",bend:null,coat:["Lakeland Coatings","Back Feb 2","ok"],hw:"All 46 here",src:"Tallgrass Steel",from:"Delivered Jan 11"},
 pump:{n:"Pump skid",c:"Prairie Pump",q:"4 skids",due:"Feb 12",ship:"Feb 17",st:"er",steel:{quarter:12000,three8:4000},use:["coat","hw"],made:112,parts:112,sheets:8,cut:"Done Jan 20",weld:"Done by Jan 29",bend:null,coat:["Lakeland Coatings","Back Feb 10, was Feb 5","er"],hw:"All 60 here",src:"Harrow, Bluestem",from:"Delivered Jan 12"},
 chill:{n:"Chiller base frame",c:"Northfield Ag",q:"12 frames",due:"Mar 12",ship:"Mar 12",st:"ok",steel:{quarter:40000,half:8000},use:["bend"],made:48,parts:216,sheets:5,cut:"Done by Feb 12",weld:"Done by Mar 5",bend:["Ridgeline Bending","Back Feb 19","ok"],coat:null,hw:"None needed",src:"Harrow Steel Supply",from:"20,000 lb to release",need:1},
 conv:{n:"Conveyor supports",c:"Redfern Grain",q:"60 supports",due:"Apr 9",ship:"Apr 9",st:"ok",steel:{quarter:40000,tenga:24000,half:8000},use:["bend","hw"],made:0,parts:480,sheets:4,cut:"Starts Feb 15",weld:"Starts Mar 8",bend:["Ridgeline Bending","Back Mar 5","ok"],coat:null,hw:"Due Mar 1",src:"Harrow, Tallgrass",from:"Next delivery Feb 8"},
 press:{n:"Press base",c:"Oxbow Foundry",q:"2 bases",due:"May 21",ship:"May 21",st:"wa",steel:{half:7000,three8:5000,three4:7000},use:["coat"],made:0,parts:38,sheets:7,cut:"Starts Apr 19",weld:"Starts Apr 28",bend:null,coat:["Lakeland Coatings","Back May 18","ok"],hw:"None needed",src:"No supplier for 3/4 in",from:"Order by Feb 15",need:2}};
const word={ok:"On time",wa:"At risk",er:"Late"};
const J=Object.values(jobs),made=J.reduce((a,j)=>a+j.made,0),parts=J.reduce((a,j)=>a+j.parts,0),lbs=J.reduce((a,j)=>a+Object.values(j.steel).reduce((x,y)=>x+y,0),0),cnt=s=>J.filter(j=>j.st===s).length;
const todo=[
 {k:"quotes",t:"Mounting bracket: answer 2 questions",s:"The drawing doesn't give a weld size or say which holes are tapped. The quote is due Friday, Jan 29.",b:"Answer questions",o:"drawing reader"},
 {k:"quotes",t:"Loader arm: sign off the quote sheet",s:"All 9 sheets are read and nothing is missing.",b:"Check the quote",o:"drawing reader"},
 {k:"steel",t:"Chiller base frame: release 20,000 lb of 1/4 in",s:"It comes out of your Harrow agreement. You send the release.",b:"Read the release",o:"steel buyer"},
 {k:"steel",t:"Press base: line up 3/4 in A36",s:"You're 6,100 lb short through June, and no agreement covers it. Order by Feb 15.",b:"See your choices",o:"steel buyer"},
 {k:"out",t:"Pump skid: check the new ship date",s:"Lakeland Coatings moved powder coat to Feb 10, so it ships Feb 17 instead of Feb 12.",b:"See the change",o:"parts planner"}];
let v="A",sel=null,job="pump",tch="v:lakeland";
const edges=[];let redraw=()=>{};
const cp=a=>`<span class="cp" style="">${a.map(([x,y,c])=>`<span>${x}</span><b class="${c?"t-"+c:""}">${y}</b>`).join("")}</span>`;
const rows=l=>l.map(x=>`<div class="rw"><div><b>${x.t}</b><p>${x.s}</p></div>${x.b?open(x.o):`<span class="st t-${x.c}">${x.r}</span>`}</div>`).join("");
const note="";
const rnd=p=>p.map(([x,y],i)=>{if(!i)return`M${x} ${y}`;const n=p[i+1];if(!n)return`L${x} ${y}`;const q=p[i-1],a=Math.min(9,Math.hypot(x-q[0],y-q[1])/2,Math.hypot(n[0]-x,n[1]-y)/2),s=(u,w)=>Math.sign(u-w)*a;return`L${x+s(q[0],x)} ${y+s(q[1],y)}Q${x} ${y} ${x+s(n[0],x)} ${y+s(n[1],y)}`}).join("");
// draw wires between blocks from their real positions
function wires(box,E){
 const svg=$("svg",box),sv2=$("svg.pt",box);svg.innerHTML=sv2.innerHTML="";box.querySelectorAll(".lab").forEach(x=>x.remove());
 const small=innerWidth<=900,col={er:"#c9143a",wa:"#b93a08",p:brand(),g:"#a3acba",f:"#d3d9e1"};
 svg.setAttribute("width",box.offsetWidth);svg.setAttribute("height",box.offsetHeight);
 const pos=id=>{let e=$(`[data-k="${id}"]`,box);if(!e)return null;const w=e.offsetWidth,h=e.offsetHeight;let x=0,y=0;while(e!==box){x+=e.offsetLeft;y+=e.offsetTop;e=e.offsetParent}return{x,y,w,h}};
 let out="";
 if(small){if(v==="B"||v==="A"&&(part||!plant&&!mach)){const b=[...box.children].filter(e=>e.matches(".k,.fr"));b.slice(1).forEach((e,i)=>{const p=b[i],x=e.offsetLeft+e.offsetWidth/2,y=p.offsetTop+p.offsetHeight,z=e.offsetTop;out+=`<path d="M${x} ${y}V${z-3}m-5 -5l5 5l5 -5" fill="none" stroke="#8d97a6" stroke-width="2"/>`})}svg.innerHTML=out;return}
 const cntr={},slot=(id,side,o)=>{const k=id+side;(cntr[k]??=[]).push(o)};
 const L=E.map(e=>({...e,a:pos(e.f),b:pos(e.t)})).filter(e=>e.a&&e.b);
 L.forEach(e=>{if(!e.d){slot(e.f,"r",{e,end:"s",y:e.b.y+e.b.h/2});slot(e.t,"l",{e,end:"z",y:e.a.y+e.a.h/2})}});
 for(const k in cntr){const g=cntr[k].sort((a,b)=>a.y-b.y);g.forEach((o,i)=>{const n=o.end==="s"?o.e.a:o.e.b,sp=Math.min(26,n.h/(g.length+1));o.e[o.end]=n.y+n.h/2+(i-(g.length-1)/2)*sp})}
 const port=(x,y,c,dir)=>`<g transform="translate(${x} ${y}) rotate(${dir})"><rect x="-6.5" y="-6.5" width="13" height="13" rx="3" fill="#fff" stroke="${c}" stroke-width="1.8"/><path d="M-2 -3L1.5 0L-2 3" fill="none" stroke="${c}" stroke-width="1.8"/></g>`;
 const plain=(x,y,c)=>`<circle cx="${x}" cy="${y}" r="3.5" fill="${c}"/>`;
 let tops="";const order={f:0,g:1,p:2,wa:3,er:4};
 L.sort((a,b)=>order[a.c]-order[b.c]).forEach(e=>{const c=col[e.c],w=e.w||(e.c==="g"||e.c==="f"?1.8:2.6);let d,lx,ly;
  if(e.d){const up=e.d==="u",x=e.a.x+e.a.w/2,y1=up?e.a.y:e.a.y+e.a.h,y2=up?e.b.y+e.b.h:e.b.y;d=`M${x} ${y1}V${y2}`;tops+=plain(x,y1,c)+port(x,y2,c,up?-90:90);lx=x+70;ly=(y1+y2)/2}
  else{const x1=e.a.x+e.a.w,x2=e.b.x,y1=e.s,y2=e.z,V=e.via&&e.via.map(pos),yv=V&&(V[1]?(V[0].y+V[0].h+V[1].y)/2:y1<V[0].y+V[0].h/2?V[0].y-15:V[0].y+V[0].h+15),mx=x1+(x2-x1)*(e.m??.5),r=Math.min(10,Math.abs(y2-y1)/2),g=Math.sign(y2-y1);
   d=V?rnd([[x1,y1],[x1+20,y1],[x1+20,yv],[x2-(e.vx||22),yv],[x2-(e.vx||22),y2],[x2,y2]]):v==="C"?`M${x1} ${y1}C${mx} ${y1} ${mx} ${y2} ${x2} ${y2}`:Math.abs(y2-y1)<2?`M${x1} ${y1}H${x2}`:`M${x1} ${y1}H${mx-r}Q${mx} ${y1} ${mx} ${y1+g*r}V${y2-g*r}Q${mx} ${y2} ${mx+r} ${y2}H${x2}`;
   if(v!=="C"||e.c!=="f")tops+=plain(x1,y1,c)+port(x2,y2,c,0);lx=(x1+x2)/2;ly=y2}
  out+=`<path d="${d}" fill="none" stroke="${c}" stroke-width="${w}" ${e.x?'stroke-dasharray="6 5"':""}/>`;
  if(e.l){const s=document.createElement("span");s.className="lab"+(e.c==="er"||e.c==="wa"?" t-"+e.c:"");s.textContent=e.l;s.style.left=(e.lx?lx+e.lx:lx)+"px";s.style.top=ly+"px";box.append(s)}});
 svg.innerHTML=out;sv2.innerHTML=tops}
function fit(E){const box=$(".in"),cv=box.parentElement,go=()=>{box.style.transform="";box.style.marginBottom="";box.style.marginRight="";const small=innerWidth<=900;const room=v==="C"&&!small?cv.clientWidth-($(".side")?.offsetWidth||0):cv.clientWidth;
  if(!small){const k=room/box.offsetWidth;box.style.transform=`scale(${k})`;box.style.marginBottom=(box.offsetHeight*(k-1))+"px";box.style.marginRight=(box.offsetWidth*(k-1))+"px"}wires(box,E)};redraw=go;go()}
const K=(id,at,cls,inner,on)=>v==="B"?`<div class="k ${cls}" data-k="${id}" style="grid-area:${at}">${inner}</div>`:`<button class="k ${cls}" data-k="${id}" aria-pressed="${!!on}" style="grid-area:${at}">${inner}</button>`;
const hd=(t,r="")=>`<span class="hd"><span>${t}</span>${r}</span>`,pin=n=>n?`<span class="pin">${n} need${n>1?"":"s"} you</span>`:"";
const dot=s=>`<span class="dot ${s}"></span>`;
const PL={p1:["Plant 1","Cutting and bending",["laser","plasma","brake1","brake2"]],p2:["Plant 2","Welding and assembly",["weldA","weldB","asm"]],p3:["Plant 3","Machining",["saw","lathe","mill"]]};
const MC={laser:["Fiber laser","Cut","Up to 1 in steel, 5 x 10 ft"],plasma:["Plasma table","Cut","Plate up to 2 in"],brake1:["Press brake 1","Bend","10 ft, 230 tons"],brake2:["Press brake 2","Bend","6 ft, 90 tons"],weldA:["Weld cell A","Weld","2 welders"],weldB:["Weld cell B","Weld","2 welders"],asm:["Assembly","Assemble","4 people"],saw:["Band saw","Cut","Bar and tube"],lathe:["CNC lathe","Turn","Up to 10 in round"],mill:["CNC mill","Mill and drill","40 x 20 in table"]};
const OUT={ridge:"Ridgeline Bending",lake:"Lakeland Coatings"};
// name, job, pieces, material, steps: [where, state (d done, n now, w waiting), date, hours this week]
const T3={rail:["Side rail","chill",24,"1/4 in A572",[["laser","d","Jan 22"],["ridge","n","Back Feb 19"],["weldA","w","Feb 22"]]],end:["End member","chill",24,"1/4 in A572",[["laser","d","Jan 25"],["brake1","n","Today",14],["weldA","w","Feb 22"]]],cross:["Crossmember","chill",48,"1/4 in A572",[["laser","n","Today",11],["brake1","w","Jan 28",22],["weldA","w","Feb 22"]]],mount:["Mount plate","chill",48,"1/2 in A36",[["laser","w","Jan 27",8],["mill","w","Jan 28",12],["weldA","w","Feb 22"]]],gus:["Gusset","chill",72,"1/4 in A572",[["laser","w","Jan 28",6],["brake2","w","Jan 29",10],["weldA","w","Feb 22"]]],
leg:["Support leg","conv",120,"1/4 in A572",[["laser","w","Feb 15"],["ridge","w","Back Mar 5"],["weldB","w","Mar 8"]]],brace:["Cross brace","conv",240,"10 ga A1011",[["laser","w","Feb 16"],["brake2","w","Feb 18"],["weldB","w","Mar 8"]]],foot:["Foot plate","conv",120,"1/2 in A36",[["plasma","w","Feb 15"],["mill","w","Feb 17"],["weldB","w","Mar 8"]]],
base:["Base plate","press",2,"3/4 in A36",[["plasma","w","Apr 19"],["mill","w","Apr 21"],["weldA","w","Apr 28"]]],rib:["Rib","press",12,"1/2 in A36",[["laser","w","Apr 19"],["weldA","w","Apr 28"]]],cap:["Cap plate","press",12,"3/8 in A36",[["laser","w","Apr 20"],["weldA","w","Apr 28"]]],boss:["Pivot boss","press",12,"3 in round bar",[["saw","w","Apr 19"],["lathe","w","Apr 20"],["weldA","w","Apr 28"]]],
skid:["Skid frame","pump",4,"1/4 and 3/8 in",[["laser","d","Jan 20"],["weldB","n","Done by Jan 29",30],["lake","w","Back Feb 10"],["asm","w","Feb 11"]]],encl:["Enclosure","enc",3,"10 ga A1011",[["laser","d","Jan 18"],["weldB","d","Jan 25"],["lake","n","Back Feb 2"],["asm","w","Feb 3"]]]};
const TS=Object.entries(T3),at3=m=>TS.filter(([,t])=>t[4].some(x=>x[0]===m)).map(([id,t])=>{const i=t[4].findIndex(x=>x[0]===m);return{id,t,x:t[4][i],nx:t[4][i+1],pv:t[4][i-1]}}).filter(o=>o.x[1]!=="d");
const hrs=m=>at3(m).reduce((a,o)=>a+(o.x[3]||0),0),whoNow=m=>at3(m).find(o=>o.x[1]==="n"),plantOf=m=>Object.keys(PL).find(p=>PL[p][2].includes(m)),wh=m=>MC[m]?.[0]||OUT[m];
const full=m=>hrs(m)>=34,load=m=>`<span class="ld"><i class="${full(m)?"wa":""}" style="width:${hrs(m)/40*100}%"></i></span>`;
let one=false,plant=null,mach=null,part=null;
const crumbs=()=>{const c=[["top","Whole shop"]];if(plant&&!one)c.push(["plant",PL[plant][0]]);if(mach)c.push(["mach",MC[mach][0]]);if(part)c.push(["part",T3[part][0]]);return `<nav class="cr" aria-label="Where you are">${c.map(([k,n],i)=>i<c.length-1?`<button class="link" data-up="${k}">${n}</button><span aria-hidden="true">/</span>`:`<b style="color:var(--ink);font-weight:600">${n}</b>`).join("")}</nav>`};
const page3=(l,h,sub,css,inner,E,extra="")=>{box0().classList.add(l);$("#m").innerHTML=`${crumbs()}<h1>${h}</h1><p class="sub">${sub}</p><div class="cv"><div class="in" style="${css}"><svg aria-hidden="true"></svg><svg class="pt" aria-hidden="true"></svg>${inner}</div></div>${extra}${note}`;fit(E)};
function mb3(m){const n=whoNow(m),h=hrs(m),q=at3(m)[0];return `<button class="k go2 ${full(m)?"wa":""}" data-k="m:${m}"><span class="hd open">${MC[m][0]}</span><span class="n" style="font-size:22px">${h?h+" h":"Open"}</span><span class="s" style="padding-bottom:4px">${h?"of 40 this week":"this week"}</span>${load(m)}${cp([[n?"Now":"Next",n?n.t[0]:q?q.t[0]+", "+q.x[2]:"Nothing booked"]])}</button>`}
function A1(){const [n,d,ms]=PL[plant],top=[...ms].sort((a,b)=>hrs(b)-hrs(a))[0],cols=[...new Set(ms.map(m=>MC[m][1]))];
 const E=[],seen=new Set(),add=(f,t)=>{const k=f+t;if(!seen.has(k)){seen.add(k);E.push({f,t,c:"p"})}};
 const inn={},outp={};TS.forEach(([,t])=>t[4].forEach((x,i)=>{if(!ms.includes(x[0])||x[1]==="d")return;const p=t[4][i-1],q=t[4][i+1],pin=p&&ms.includes(p[0]),qin=q&&ms.includes(q[0]);if(!pin){const k=p?(MC[p[0]]?PL[plantOf(p[0])][0]:OUT[p[0]]):"Material";(inn[k]??=new Set()).add(t[0]);add("in:"+k,"m:"+x[0])}if(qin)add("m:"+x[0],"m:"+q[0]);else{const k=q?(MC[q[0]]?PL[plantOf(q[0])][0]:OUT[q[0]]):plant==="p2"&&x[0]!=="asm"?"Shipping":"Shipping";(outp[k]??=new Set()).add(t[0]);add("m:"+x[0],"out:"+k)}}));
 const io=(p,o)=>Object.entries(o).map(([k,v])=>`<div class="k" data-k="${p}:${k}"><span class="hd">${k}</span><span class="s">${v.size} ${v.size===1?"part":"parts"}</span></div>`).join("");
 page3("L1",`${n}: ${full(top)?`${MC[top][0]} is nearly full this week.`:`${MC[top][0]} is the busiest, with ${hrs(top)} of 40 hours booked.`}`,"Tap a machine to see the parts it makes.",`--c:${cols.length}`,`<h3 style="grid-area:1/1">Comes from</h3>${cols.map((c,i)=>`<h3 style="grid-area:1/${i+2}">${c}</h3>`).join("")}<h3 style="grid-area:1/${cols.length+2}">Goes to</h3><div class="col" style="grid-column:1">${io("in",inn)}</div>${cols.map((c,i)=>`<div class="col" style="grid-column:${i+2}">${ms.filter(m=>MC[m][1]===c).map(mb3).join("")}</div>`).join("")}<div class="col" style="grid-column:${cols.length+2}">${io("out",outp)}</div>`,E.map(e=>{const at=k=>k.startsWith("in:")?-1:k.startsWith("out:")?cols.length:cols.indexOf(MC[k.slice(2)][1]),a=at(e.f),b=at(e.t);if(b-a>1){const mid=ms.filter(m=>MC[m][1]===cols[a+1]).map(m=>"m:"+m);if(b-a===2)return{...e,via:mid}}return e}))}
function A2(){const q=at3(mach),h=hrs(mach),nx={};q.forEach(o=>{(nx[o.nx?o.nx[0]:"ship"]??=[]).push(o)});
 page3("L2",q.length?`${MC[mach][0]} has ${q.length} ${q.length===1?"part":"parts"} lined up${h?`, ${h} hours this week`:""}.`:`Nothing is booked on ${MC[mach][0]}.`,"Tap a part to follow it through the shop.","",
 `<h3 style="grid-area:1/1">Machine</h3><h3 style="grid-area:1/2">Makes, in order</h3><h3 style="grid-area:1/3">Goes to next</h3>${K("M","2/1","key",hd(MC[mach][0])+`<span class="n">${h?h+" h":"Open"}</span><span class="s">${h?"of 40 this week":"this week"}</span>`+cp([["Size",MC[mach][2]],...(one?[]:[["Where",PL[plantOf(mach)][0]]])])).replace("<button","<div").replace(/<\/button>$/,"</div>")}<div style="grid-area:2/2;display:grid;gap:12px">${q.map(o=>`<button class="k go2 ${jobs[o.t[1]].st==="ok"?"":jobs[o.t[1]].st}" data-k="t:${o.id}"><span class="hd open">${o.t[0]}, ${o.t[2]} pieces</span><span class="s">${jobs[o.t[1]].n}, ${o.t[3]}</span>${cp([[o.x[1]==="n"?"Running now":"Starts",o.x[1]==="n"&&o.x[2]==="Today"?"Today":o.x[2]]])}</button>`).join("")}</div><div style="grid-area:2/3;display:grid;gap:14px;align-content:space-around">${Object.entries(nx).map(([k,v])=>`<div class="k" data-k="n:${k}">${hd(k==="ship"?"Shipping":wh(k))}<span class="s">${v.length} ${v.length===1?"part":"parts"}${MC[k]&&!one?", "+PL[plantOf(k)][0]:OUT[k]?", sent out":""}</span></div>`).join("")}</div>`,
 q.flatMap(o=>{const c=jobs[o.t[1]].st==="ok"?"p":jobs[o.t[1]].st;return[{f:"M",t:"t:"+o.id,c},{f:"t:"+o.id,t:"n:"+(o.nx?o.nx[0]:"ship"),c}]}))}
function A3(){const t=T3[part],j=jobs[t[1]],w={d:"Done",n:"Now",w:"Next"},n=t[4].find(x=>x[1]==="n")||t[4].find(x=>x[1]==="w"),late=j.st==="er"&&t[4].some(x=>x[0]==="lake");
 const st=[["Material",t[3],"In the shop","d"]];const steps=t[4];
 const mat=part==="base"?["No supplier","Order by Feb 15","er"]:["Ready",t[3],""];
 const bl=[`<div class="k ${mat[2]}" data-k="s0" style="grid-area:1/1">${hd("Material",dot(mat[2]||"ok"))}<span class="n" style="font-size:21px">${mat[0]}</span><span class="s">${mat[1]}</span></div>`,...steps.map((x,i)=>{const bad=late&&(x[0]==="lake"||x[0]==="asm");const tag=MC[x[0]]?"button":"div";return `<${tag} class="k ${x[1]==="n"?"key":""} ${bad?"er":""} ${tag==="button"?"go2":""}" data-k="${MC[x[0]]?"m:"+x[0]:"o:"+x[0]}" style="grid-area:1/${i+2}"><span class="hd ${tag==="button"?"":""}">${wh(x[0])}${x[1]==="d"?dot("ok"):""}</span><span class="n" style="font-size:21px">${x[2].replace("Back ","").replace("Done by ","")}</span><span class="s">${x[1]==="d"?"done":x[2].startsWith("Back")?(x[1]==="n"?"there now, date it's back":"back in the shop"):x[2].startsWith("Done by")?"running now, done by":x[1]==="n"?"running now":"starts"}</span>${cp([[MC[x[0]]?MC[x[0]][1]:"Sent out",MC[x[0]]&&!one?PL[plantOf(x[0])][0]:""]])}</${tag}>`}),`<div class="k ${j.st==="ok"?"":j.st}" data-k="end" style="grid-area:1/${steps.length+2}">${hd("Ships",dot(j.st))}<span class="n" style="font-size:21px">${j.ship}</span><span class="s">${j.n}</span>${cp([["Promised",j.due]])}</div>`];
 const ids=["s0",...steps.map(x=>(MC[x[0]]?"m:":"o:")+x[0]),"end"];
 page3("L3",`${t[0]}: ${n[1]==="n"?`now at ${wh(n[0])}`:`starts ${n[2]}`}, ships ${j.ship}.`,`${t[2]} pieces for ${j.c}. Tap a machine to see what else is on it.`,`--c:${steps.length+2}`,bl.join(""),ids.slice(1).map((k,i)=>({f:ids[i],t:k,c:part==="base"?"er":late&&i>=2?"er":steps[i-1]?.[1]==="d"||i===0?"p":"g",x:part==="base"&&i===0})),
 `<section class="panel"><header><h2>${j.n}</h2></header>${rows([{t:word[j.st],s:`${j.q} for ${j.c}, promised ${j.due}`,r:"Ships "+j.ship,c:j.st}])}</section>`)}
function A(){
 box0().classList.remove("L1","L2","L3");
 if(part)return A3();if(mach)return A2();if(plant)return A1();
 const T={need:247800,stock:17000,agreed:184700,short:46100},need=k=>todo.filter(t=>t.k===k).length;
 const pb=p=>{const [n,d,ms]=PL[p],top=[...ms].sort((a,b)=>hrs(b)-hrs(a))[0];return `<button class="k ${full(top)?"wa":""}" data-k="${p}"><span class="hd open">${n}</span><span class="s" style="padding-bottom:7px">${d}</span>${cp([["Machines",ms.length],["Busiest",`${MC[top][0]}, ${hrs(top)} h`,full(top)?"wa":""]])}</button>`};
 const all=Object.values(PL).flatMap(p=>p[2]);
 const b=K("quotes","1/1","",hd("Quotes",pin(need("quotes")))+`<span class="n">3</span><span class="s">open now</span>`+cp([["Bracket","2 questions","wa"],["Loader arm","Ready"],["Drill fixture","Being read"]])+`<span class="who">Drawing reader</span>`,sel==="quotes")
 +K("jobs","2/1","key",hd("Won jobs")+`<span class="n">${J.length}</span><span class="s">in progress</span>`+cp([["On time",cnt("ok")],["At risk",cnt("wa")],["Late",cnt("er")]]),sel==="jobs")
 +K("steel","1/2/3/3","er",hd("Steel",pin(need("steel")))+`<span class="n t-er">${num(T.short)}</span><span class="s">lb short by June</span>`+cp([["In stock",num(T.stock)],["Agreements",num(T.agreed)],["Order by","Feb 15","er"]])+`<span class="who">Steel buyer</span>`,sel==="steel")
 +(one?`<div class="fr one" data-k="fr" style="grid-area:1/3/3/4"><h3>Your shop</h3>${all.map(m=>`<button class="k ${full(m)?"wa":""}" data-k="m:${m}"><span class="hd">${MC[m][0]}</span><span class="s">${hrs(m)?hrs(m)+" of 40 h":"Open this week"}</span></button>`).join("")}</div>`:`<div class="fr" data-k="fr" style="grid-area:1/3/3/4"><h3>Your plants</h3>${["p1","p2","p3"].map(pb).join("")}</div>`)
 +K("out","1/4/3/5","wa",hd("Sent out",pin(need("out")).replace("needs you","for you"))+`<span class="n t-wa">1 of 3</span><span class="s">vendors moved a date</span>`+cp([["Coating","5 days late","wa"],["Bending","On time"],["Hardware","On time"]])+`<span class="who">Parts planner</span>`,sel==="out")
 +K("ship","1/5/3/6","",hd("Shipping")+`<span class="n">Feb 5</span><span class="s">next truck</span>`+cp(Object.values(jobs).map(j=>[j.n.split(" ")[0],j.ship,j.st==="ok"?"":j.st])),sel==="ship");
 const D={quotes:["Quotes",[...todo.filter(t=>t.k==="quotes"),{t:"Drill fixture",s:"The drawing reader is on sheet 3 of 4.",r:"Being read",c:"mu"}]],
  jobs:["Won jobs",J.map(j=>({t:j.n,s:`${j.c}, ${j.q}`,r:word[j.st],c:j.st}))],
  steel:["Steel through June",[...todo.filter(t=>t.k==="steel"),...["quarter","half"].map(i=>({t:items[i][0],s:"Harrow agreement runs out before June. Order more by "+(i==="half"?"Mar 12.":"Mar 15."),r:items[i][1].replace(" by June",""),c:"er"})),...["tenga","three8"].map(i=>({t:items[i][0],s:`${vendors[items[i][2]][0]} agreement`,r:"Covered",c:"ok"}))]],
  out:["Sent out",[...todo.filter(t=>t.k==="out"),{t:"Ridgeline Bending",s:"Long bends for the chiller frames and conveyor supports",r:"On time",c:"ok"},{t:"Corbin Hardware",s:"Bolts for three jobs",r:"On time",c:"ok"}]],
  ship:["Shipping",J.map(j=>({t:j.n,s:`${j.c}, promised ${j.due}`,r:j.st==="er"?`Ships ${j.ship}, late`:`Ships ${j.ship}`,c:j.st}))]};
 const [t,l]=sel?D[sel]:["What needs you",todo];
 $("#m").innerHTML=`<div class="tl"><div><h1>One job is late, and steel is short through June.</h1><p class="sub">Tap ${one?"a machine to see what it makes":"a plant to see its machines, then a machine to see its parts"}.</p></div><div class="tog chips" role="group" aria-label="Kind of shop"><button data-one="shop" aria-pressed="${!one}">Three plants</button><button data-one="one" aria-pressed="${one}">One building</button></div></div><div class="cv"><div class="in"><svg aria-hidden="true"></svg><svg class="pt" aria-hidden="true"></svg>${b}</div></div><section class="panel"><header><h2>${t}</h2>${sel?`<button class="link" id="all">Show what needs you</button>`:""}</header>${rows(l)}</section>${note}`;
 fit([{f:"quotes",t:"jobs",d:"d",c:"g",l:"Won"},{f:"jobs",t:"steel",c:"er"},...(one?[{f:"steel",t:"fr",c:"er",x:1},{f:"fr",t:"out",c:"wa"}]:[{f:"steel",t:"p1",c:"er",x:1},{f:"steel",t:"p3",c:"p"},{f:"p1",t:"p2",d:"d",c:"p"},{f:"p3",t:"p2",d:"u",c:"p"},{f:"p2",t:"out",c:"wa"}]),{f:"out",t:"ship",c:"wa"}])}
function B(){
 const j=jobs[job],er=j.st==="er",wa=j.st==="wa",tot=Object.values(j.steel).reduce((a,b)=>a+b,0),steelBad=wa;
 const title={enc:"The equipment enclosure ships Feb 5, on time.",pump:"The pump skid is late because of powder coat.",chill:"The chiller base frame is on time if you release the steel.",conv:"The conveyor supports ship Apr 9, on time.",press:"The press base is at risk because no one is lined up for its 3/4 in steel."}[job];
 const block=(id,at,cls,t,big,cap,c,who,d="ok")=>K(id,at,cls,hd(t,cls==="key"||d===""?"":dot(d))+`<span class="n" style="font-size:21px;line-height:1.25;padding-top:2px">${big}</span><span class="s">${cap}</span>`+(c?cp(c):"")+(who?`<span class="who">${who}</span>`:""));
 const st=Object.entries(j.steel);
 const b=block("order","1/1/2/2","","Order",j.q,j.c,[["Promised",j.due]],"","")
 +block("draw","2/1/3/2","","Drawing",j.sheets+" sheets","Read, no open questions",null,"Drawing reader")
 +block("steel","1/2/2/3",steelBad?"wa":"","Steel",num(tot)+" lb",st.length===1?"One kind of steel":st.length+" kinds of steel",st.map(([i,n])=>[items[i][0].split(" A")[0],num(n),i==="three4"&&steelBad?"wa":""]),"",steelBad?"wa":"ok")
 +block("src","2/2/3/3",steelBad?"wa":"","Supplier",j.from.replace(/^(Delivered|Order by|Next delivery) /,""),(/^(Delivered|Order by|Next delivery)/.exec(j.from)||["Waiting on your OK"])[0],[["From",j.src.replace(" Steel Supply","").replace(" Steel","").replace("No supplier for 3/4 in","Nobody yet")]],"Steel buyer",steelBad?"wa":"ok")
 +block("cut","1/3/2/4","","Cut and bend",`${j.made} of ${j.parts}`,"parts cut",[["Here",j.cut.replace("Done by ","By ")]],"Parts planner",steelBad?"":"ok")
 +block("bend","2/3/3/4","","Outside bending",j.bend?j.bend[1].replace("Back ",""):"None",j.bend?"back from Ridgeline":"All bends fit your brake",null,j.bend?"Parts planner":"",j.bend?"ok":"")
 +block("weld","1/4/2/5","","Weld",j.weld.replace(/^(Done by|Done|Starts) /,""),/^(Done by|Done|Starts)/.exec(j.weld)[0],null,"Parts planner",wa?"":"ok")
 +block("hw","2/4/3/5","","Hardware",j.hw==="None needed"?"None":j.hw.replace("All 46 here","46 of 46").replace("All 60 here","60 of 60").replace("Due ",""),j.hw==="None needed"?"Nothing to buy":j.hw.startsWith("Due")?"due from Corbin":"here from Corbin",null,j.hw==="None needed"?"":"Parts planner",j.hw==="None needed"?"":"ok")
 +block("coat","1/5/2/6",er?"er":"",j.coat?"Powder coat":"Finish",j.coat?(er?"Feb 10":j.coat[1].replace("Back ","")):"Here",j.coat?"back from Lakeland":"Painted in your shop",er?[["It was","Feb 5","er"]]:null,j.coat?"Parts planner":"",er?"er":wa?"":"ok")
 +block("ship","2/5/3/6",er?"er":"key","Ships",j.ship,er?"3 working days late":wa?"if the steel comes in time":"on time",[["Promised",j.due]],"","er");
 const act=er?[{...todo[4],t:"Check the new ship date"},{t:"Tell Prairie Pump",s:"The inbox sorter wrote an email with the new date. It saves to your Gmail Drafts, and you send it.",b:"Read the email",o:"inbox sorter"}]:job==="chill"?[{...todo[2],t:"Release 20,000 lb of 1/4 in"}]:wa?[{...todo[3],t:"Line up 3/4 in A36"}]:[{t:"Nothing needs you on this job",s:"Your AI employees are watching the dates.",r:"On time",c:"ok"}];
 $("#m").innerHTML=`<h1>${title}</h1><div class="chips" role="group" aria-label="Pick a job">${Object.entries(jobs).map(([k,x])=>`<button data-j="${k}" aria-pressed="${k===job}">${dot(x.st)}${x.n}</button>`).join("")}</div><div class="cv"><div class="in"><svg aria-hidden="true"></svg><svg class="pt" aria-hidden="true"></svg>${b}</div></div><section class="panel"><header><h2>What to do next</h2></header>${rows(act)}</section>${note}`;
 $("#m").querySelectorAll(".in .k").forEach(e=>{e.removeAttribute("aria-pressed")});
 const w=wa?"wa":"p";
 fit([{f:"order",t:"draw",d:"d",c:"p"},{f:"draw",t:"steel",c:"p"},{f:"src",t:"steel",d:"u",c:w,x:wa},{f:"steel",t:"cut",c:w,x:wa},{f:"cut",t:"bend",d:"d",c:j.bend?"p":"f"},{f:"cut",t:"weld",c:w,x:wa},{f:"bend",t:"weld",c:j.bend?"p":"f"},{f:"hw",t:"weld",d:"u",c:j.hw==="None needed"?"f":"p"},{f:"weld",t:"coat",c:w,x:wa},{f:"coat",t:"ship",d:"d",c:er?"er":w,x:wa}])}
function C(){
 const E=[];for(const i in items)E.push(["v:"+items[i][2],"i:"+i]);for(const k in jobs){for(const i of[...Object.keys(jobs[k].steel),...jobs[k].use])E.push(["i:"+i,"j:"+k])}
 const lit=new Set([tch]),walk=(id,d)=>E.forEach(([a,b])=>{const x=d>0?[a,b]:[b,a];if(x[0]===id){lit.add(x[1]);walk(x[1],d)}});walk(tch,1);walk(tch,-1);
 const on=(a,b)=>lit.has(a)&&lit.has(b);
 const bad={"v:lakeland":"wa","v:none":"er open","i:three4":"er","i:quarter":"er","i:half":"er","i:coat":"wa"};for(const k in jobs)if(jobs[k].st!=="ok")bad["j:"+k]=jobs[k].st;
 const bl=(id,t,s)=>`<button class="k ${bad[id]||""} ${lit.has(id)?"":"dim"}" data-k="${id}" aria-pressed="${id===tch}"><span class="hd"><span>${t}</span>${dot((bad[id]||"ok").split(" ")[0])}</span><span class="s">${s}</span></button>`;
 const [ty,k]=tch.split(":"),hit=[...lit].filter(x=>x[0]==="j").map(x=>jobs[x.slice(2)]),late=hit.filter(j=>j.st==="er").length,risk=hit.filter(j=>j.st==="wa").length;
 const nm=ty==="v"?vendors[k][0]:ty==="i"?items[k][0]:jobs[k].n,what=ty==="v"?vendors[k][1]:ty==="i"?items[k][1]:`${jobs[k].c}, ships ${jobs[k].ship}`;
 const ups=[...lit].filter(x=>x[0]==="i").map(x=>x.slice(2));
 const list=ty==="j"?ups.map(i=>({t:items[i][0],s:vendors[items[i][2]][0],r:jobs[k].steel[i]?num(jobs[k].steel[i])+" lb":i==="coat"?vendors.lakeland[1].replace("Moved from Feb 5 to Feb 10",k==="pump"?"5 days later":"On time"):"On time",c:i==="three4"?"er":i==="coat"&&k==="pump"?"er":"mu"})):hit.map(j=>({t:j.n,s:`${j.c}, ships ${j.ship}`,r:word[j.st],c:j.st}));
 const T=todo.find(t=>(tch==="v:lakeland"||tch==="i:coat"||tch==="j:pump")?t.k==="out":(tch==="v:none"||tch==="i:three4"||tch==="j:press")?t.t.startsWith("Press"):(tch==="v:harrow"||tch==="i:quarter"||tch==="j:chill")?t.t.startsWith("Chiller"):false);
 $("#m").innerHTML=`<h1>${ty==="j"?`${nm} depends on ${ups.length} ${ups.length>1?"things":"thing"}.`:`${nm} ${ty==="v"&&k!=="none"?"touches":"touches"} ${hit.length} ${hit.length===1?"job":"jobs"}.${late?` ${late} is late.`:risk?` ${risk} is at risk.`:""}`}</h1><p class="sub">Click a supplier, a steel or a job to light up everything it touches.</p><div class="cv"><div class="in"><svg aria-hidden="true"></svg><svg class="pt" aria-hidden="true"></svg><h3 style="grid-area:1/1/2/2">Suppliers</h3><h3 style="grid-area:1/2/2/3;margin-left:45px">Steel and outside work</h3><h3 style="grid-area:1/3/2/4">Jobs</h3><div class="col" style="grid-area:2/1/3/2">${Object.entries(vendors).map(([i,x])=>bl("v:"+i,...x)).join("")}</div><div class="col" style="grid-area:2/2/3/3;width:210px;justify-self:center">${Object.entries(items).map(([i,x])=>bl("i:"+i,x[0],x[1])).join("")}</div><div class="col" style="grid-area:2/3/3/4;align-content:space-around">${Object.entries(jobs).map(([i,x])=>bl("j:"+i,x.n,`${x.c}, ships ${x.ship}`)).join("")}</div></div><aside class="side"><h2>${nm}</h2><p class="sub">${what}</p>${rows(list)}${T?`<div class="act">${open(T.o)}</div>`:""}</aside></div>${note}`;
 if(innerWidth<=900){const h=$(".in").querySelectorAll("h3"),c=$(".in").querySelectorAll(".col");c.forEach((x,i)=>{h[i].after(x);x.style.width="100%"})}
 fit(E.map(([a,b])=>({f:a,t:b,c:!on(a,b)?"f":a==="v:none"||(a==="i:three4")?"er":(a==="v:lakeland"||a==="i:coat"&&b==="j:pump")?"wa":"p",x:a==="v:none"||a==="i:three4"})))}
const P2=[["side","Side plate",40,"1/2 in A36",["laser","weld"]],["brk","Cylinder bracket",40,"3/8 in A36",["laser","brake","weld"]],["cover","Cover",20,"10 ga A1011 SS",["laser","brake","weld"]],["lip","Bucket lip",20,"3/4 in A36",["laser","ridge","weld"],"3/4 in is too thick for your brake, which stops at 1/2 in."],["tube","Cross tube",20,"4 in square tube",["saw","weld"]],["boss","Pivot boss",40,"2 in round bar",["saw","lathe","weld"]]];
const M2={laser:["Laser","Up to 1 in steel"],saw:["Saw","Tube and bar"],brake:["Press brake","10 ft, up to 1/2 in"],ridge:["Ridgeline Bending","Sent out"],lathe:["Lathe","Up to 8 in round"],weld:["Weld","Makes 20 arms"],coat:["Lakeland Coatings","Powder coat, sent out"]};
let pick2="lip";
function D(){
 const isP=P2.some(p=>p[0]===pick2),lit=pick2?new Set(P2.filter(p=>isP?p[0]===pick2:pick2==="coat"||p[4].includes(pick2)).map(p=>p[0])):new Set(P2.map(p=>p[0]));
 const mach=new Set(["coat"]);P2.forEach(p=>lit.has(p[0])&&p[4].forEach(m=>mach.add(m)));
 const E={};P2.forEach(p=>{const path=["p:"+p[0],...p[4].map(m=>"m:"+m)];path.slice(1).forEach((t,i)=>{const k=path[i]+">"+t;(E[k]??=[]).push(p[0])})});E["m:weld>m:coat"]=P2.map(p=>p[0]);
 const pb=p=>`<button class="k pt ${p[5]?"wa":""} ${lit.has(p[0])?"":"dim"}" data-k="p:${p[0]}" aria-pressed="${pick2===p[0]}">${hd(p[1],`<span>${p[2]}</span>`)}<span class="s">${p[3]}</span></button>`;
 const mb=m=>{const q=P2.filter(p=>p[4].includes(m)),n=q.reduce((a,p)=>a+p[2],0);return `<button class="k ${m==="ridge"||m==="coat"?"out":""} ${mach.has(m)?"":"dim"}" data-k="m:${m}" aria-pressed="${pick2===m}">${hd(M2[m][0])}<span class="n">${m==="coat"?"20 arms":n+" pieces"}</span><span class="s">${M2[m][1]}</span></button>`};
 const p=P2.find(x=>x[0]===pick2),col=(c,t,b)=>`<h3 style="grid-area:1/${c}">${t}</h3><div class="col" style="grid-column:${c}">${b}</div>`;
 const route=p?[...p[4],"coat"].map(m=>M2[m][0]).join(", then "):"";
 const L=p?[{t:`${p[1]}, ${p[2]} pieces`,s:p[5]||"Every step fits your own machines except powder coat.",r:route,c:p[5]?"wa":"ok"}]:pick2==="coat"?[{t:"Lakeland Coatings",s:"All 20 finished arms go out for powder coat.",r:"Sent out",c:"mu"}]:P2.filter(x=>x[4].includes(pick2)).map(x=>({t:x[1],s:`${x[2]} pieces, ${x[3]}`,r:x[5]&&pick2==="ridge"?"Too thick for your brake":"",c:"wa"}));
 $("#m").innerHTML=`<h1>The loader arm fits 5 of your machines. One part has to go out for bending.</h1><p class="sub">Quote for 20 arms, made from 6 different parts. Click a part to follow it, or a machine to see its parts.</p><div class="cv"><div class="in"><svg aria-hidden="true"></svg><svg class="pt" aria-hidden="true"></svg>${col(1,"Parts on the drawing",P2.map(pb).join(""))}${col(2,"Cut",["laser","saw"].map(mb).join(""))}${col(3,"Shape",["brake","ridge","lathe"].map(mb).join(""))}${col(4,"Join",mb("weld"))}${col(5,"Finish",mb("coat"))}</div></div><section class="panel"><header><h2>${p?"Where this part goes":M2[pick2][0]}</h2></header>${rows(L)}</section>${note}`;
 fit(Object.entries(E).map(([k,ps])=>{const [f,t]=k.split(">"),on=ps.some(x=>lit.has(x)),bad=on&&(t==="m:ridge"||f==="m:ridge"||(isP&&p[5]));return{f,t,c:on?(bad?"wa":"p"):"f",via:t==="m:weld"&&f==="m:laser"?["m:brake","m:ridge"]:t==="m:weld"&&f==="m:saw"?["m:ridge","m:lathe"]:null,vx:f==="m:saw"||f==="m:laser"?14:0}}))}
const H=[["enc",13,14,"Powder coat","Lakeland, back Feb 2","ok","Feb 3","as planned"],["pump",17,18,"Powder coat","Lakeland, Feb 10, was Feb 5","er","Feb 11","planned Feb 8"],["chill",4,9,"Long bends","Ridgeline, back Feb 19","ok","Feb 22","as planned"],["conv",2,11,"Long bends","Ridgeline, back Mar 5","ok","Mar 8","as planned"],["press",3,6,"3/4 in A36","No supplier, order by Feb 15","wa","Apr 19","only if steel is ordered"]];
let row2="pump";
function E(){
 const b=H.map(([k,a,n,w,ws,st,d,ds],i)=>{const j=jobs[k],c=st==="ok"?"":st,at=x=>`${i+2}/${x}`;return K(k+"1",at(1),"",hd(j.n)+`<span class="s">${j.c}, ${j.q}</span>`,row2===k)
  +K(k+"2",at(2),"",hd(`${a} of ${n} items here`)+`<span class="bar"><i style="width:${100*a/n}%;background:var(--p)"></i><i style="flex:1;background:#dfe4ea"></i></span>`)
  +K(k+"3",at(3),c,hd(w,dot(st))+`<span class="s">${ws}</span>`)+K(k+"4",at(4),c,hd(d)+`<span class="s">${ds}</span>`)+K(k+"5",at(5),c,hd(j.ship)+`<span class="s ${c?"t-"+c:""}">${st==="er"?"3 days late":word[st].toLowerCase()}</span>`)}).join("");
 const h=H.find(x=>x[0]===row2),j=jobs[row2];
 const L={er:[{...todo[4],t:"Check the new ship date"}],wa:[{...todo[3],t:"Line up 3/4 in A36"}],ok:[{t:`${h[2]-h[1]} ${h[2]-h[1]===1?"item":"items"} still to come`,s:`The last one is ${h[3].toLowerCase()} from ${h[4].replace(", "," and it's ").replace("it's back","it's due back")}.`,r:"On time",c:"ok"}]}[h[5]];
 $("#m").innerHTML=`<h1>3 of 5 builds are on plan. Powder coat is holding up the pump skid.</h1><p class="sub">Each row is one build and the last thing it's waiting for. Click a row for details.</p><div class="cv"><div class="in"><svg aria-hidden="true"></svg><svg class="pt" aria-hidden="true"></svg>${["Build","Parts and steel","Waiting on","Can start","Ships"].map((t,i)=>`<h3 style="grid-area:1/${i+1}">${t}</h3>`).join("")}${b}</div></div><section class="panel"><header><h2>${j.n}</h2></header>${rows(L)}</section>${note}`;
 $("#m").querySelectorAll(".in .k").forEach(e=>{if(!e.dataset.k.endsWith("1"))e.removeAttribute("aria-pressed")});
 fit(H.flatMap(([k,,,,,st])=>[1,2,3,4].map(i=>({f:k+i,t:k+(i+1),c:i<2||st==="ok"?(k===row2?"p":"g"):st,x:st==="wa"&&i>1}))))}
function F(){
 const I=[["rfq","Requests for quote",9,"reader"],["ord","New orders",6,"plan"],["date","Supplier dates",14,"plan"],["rep","Needs a reply",18,"you"],["inv","Invoices",21,"lab"],["not","Newsletters and notices",244,"lab"]],G={reader:["Drawing reader","Starts the first read"],plan:["Parts planner","Suggests the date change"],you:["Your Gmail Drafts","Replies written, you send them"],lab:["Labeled in Gmail","Nothing to do"]},tot=I.reduce((a,x)=>a+x[2],0);
 $("#m").innerHTML=`<h1>${tot} emails came in this week. 18 need a reply from you.</h1><p class="sub">The rest went to the AI employee that handles it, or just got a label.</p><div class="cv"><div class="in"><svg aria-hidden="true"></svg><svg class="pt" aria-hidden="true"></svg><h3 style="grid-area:1/1">Inbox</h3><h3 style="grid-area:1/2">What it was</h3><h3 style="grid-area:1/3">Where it went</h3><div class="col" style="grid-column:1"><div class="k key" data-k="in">${hd("Sales inbox")}<span class="n">${tot}</span><span class="s">this week</span></div></div><div class="col" style="grid-column:2">${I.map(x=>`<div class="k ${x[0]==="rep"?"wa":""}" data-k="${x[0]}">${hd(x[1],`<span>${x[2]}</span>`)}<span class="s" style="padding-bottom:3px"></span></div>`).join("")}</div><div class="col" style="grid-column:3">${Object.entries(G).map(([k,g])=>`<div class="k ${k==="you"?"wa":""}" data-k="g:${k}">${hd(g[0],`<span>${I.filter(x=>x[3]===k).reduce((a,x)=>a+x[2],0)}</span>`)}<span class="s">${g[1]}</span></div>`).join("")}</div></div></div><section class="panel"><header><h2>What needs you</h2></header>${rows([{t:"Read 18 replies",s:"Each one is written and saved to your Gmail Drafts. Nothing goes out until you send it.",b:"Read the replies",o:"inbox sorter"}])}</section>${note}`;
 fit(I.flatMap(x=>{const c=x[0]==="rep"?"wa":x[3]==="lab"?"g":"p";return[{f:"in",t:x[0],c},{f:x[0],t:"g:"+x[3],c}]}))}
const R={A,B,C,D,E,F};
const keep=(focus)=>{R[v]();if(focus)$(focus)?.focus({preventScroll:true})};
const box0=()=>$(".vc");

// ---------- tabs and addresses ----------
const TABS=[["shop","A","Whole shop"],["job","B","One job"],["links","C","What touches what"],["reader","D","Drawing reader"],["planner","E","Parts planner"],["inbox","F","Inbox sorter"]];
const go=(...p)=>{location.hash="visual/"+p.filter(Boolean).join("/")};
const shop=(...p)=>one?go("one",...p.slice(1)):go("shop",...p);
function click(e){const b=e.target.closest("button");if(!b)return;const d=b.dataset;
 if(d.j){job=d.j;keep(`[data-j=${job}]`)}
 else if(d.one)go(d.one);
 else if(d.up)shop(d.up!=="top"&&plant,(d.up==="mach"||d.up==="part")&&mach);
 else if(b.id==="all"){sel=null;keep()}
 else if(!d.k)return;
 else if(v==="A"){if(PL[d.k])shop(d.k);else if(d.k.startsWith("m:")){const m=d.k.slice(2);shop(plantOf(m),m)}else if(d.k.startsWith("t:"))shop(plant,mach,d.k.slice(2));else{sel=sel===d.k?null:d.k;keep(`[data-k="${d.k}"]`)}}
 else if(v==="C"){tch=d.k;keep(`[data-k="${d.k}"]`)}
 else if(v==="D"){pick2=d.k.slice(2);keep(`[data-k="${d.k}"]`)}
 else if(v==="E"){row2=d.k.slice(0,-1);keep(`[data-k="${row2}1"]`)}}
let small=innerWidth<=900;
addEventListener("resize",()=>{if(!root||!root.host.offsetWidth)return;const s=innerWidth<=900;if(s!==small){small=s;keep()}else redraw()});
function show(el,path,link){
 linkFor=link||linkFor;
 if(!root){root=el.attachShadow({mode:"open"});root.innerHTML=`<link rel="stylesheet" href="/portal/visual.css"><div class="vc" hidden><p class="samp"><b>Sample data.</b> This shop, its jobs and every number are made up, dated Jan 26, 2027.</p><nav class="tabs" aria-label="Flow charts">${TABS.map(([k,,n])=>`<a href="#visual/${k}">${n}</a>`).join("")}</nav><div id="m"></div></div>`;
  root.addEventListener("click",click);$("link").onload=()=>{$(".vc").hidden=false;keep()};document.fonts?.ready.then(()=>redraw())}
 const [t,...p]=path||[],tab=TABS.find(x=>x[0]===t)||TABS[0];
 v=tab[1];one=t==="one";
 // an address can be typed or old, so only known plants, machines and parts count
 plant=!one&&PL[p[0]]?p[0]:null;const [m,x]=one?p:p.slice(1);
 mach=MC[m]&&(one||plant&&PL[plant][2].includes(m))?m:null;part=mach&&T3[x]&&T3[x][4].some(s=>s[0]===mach)?x:null;
 $(".vc").className="vc "+v;root.querySelectorAll(".tabs a").forEach((a,i)=>TABS[i]===tab?a.setAttribute("aria-current","page"):a.removeAttribute("aria-current"));
 if(!$(".vc").hidden)keep()}
window.VisualCenter={show};
})();
