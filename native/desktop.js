'use strict';
const $=id=>document.getElementById(id);
const tabs=['行程规划','票价监测','我的行程','来源平台','连接手机'], kinds=['全部','铁路','机票','组合'];
const weights=['价格优先','时间优先','舒适优先'], flags={train:'包含火车',flight:'包含飞机',availableFirst:'铁路有票优先',onlyAvailable:'仅显示有票'};
const presets={'均衡':[30,40,30],'价格优先':[70,15,15],'时间优先':[10,80,10],'舒适优先':[10,10,80]};
const send=(op,extra={})=>window.chrome.webview.postMessage({op,...extra});
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const btn=(text,op,key='',index=null)=>'<button data-op="'+esc(op)+'" data-key="'+esc(key)+'"'+(index===null?'':' data-index="'+index+'"')+'>'+esc(text)+'</button>';
const info={
 '票价监测':['手动刷新监测记录。','watches',[['刷新列表','refresh_state'],['更新选中监测','refresh_watch'],['删除选中监测','remove_watch'],['查看历史','watch_details']]],
 '我的行程':['模拟订单无真实票证、无扣款。','orders',[['刷新行程','refresh_state'],['取消选中模拟订单','cancel_order']]],
 '来源平台':['选择来源查看状态或打开官方入口。','sources',[['打开选中平台官方入口','open_source'],['查看来源详情','source_details'],['途牛 / 飞常准 · 账号授权与查询','channels'],['携程 / 去哪儿机票 / 海航 · 网页核对','browser_channels'],['查看参考快照','qunar_details']]],
 '连接手机':['手机与电脑连接同一 Wi-Fi。开启后，将地址和配对码填入安卓 App。','',[['开启手机共享','share'],['复制连接信息','copy_pair'],['关闭共享','unshare']]]
};
let state=null,tab=tabs[0],kind=kinds[0],page=0,seq=-1,cardKey='',recordKey='';
const selected={};
let revision=0, readyToShow=false;
const pending=new Map();
function pulse(el,cls){if(!el||!readyToShow)return;el.classList.remove(cls);void el.offsetWidth;el.classList.add(cls);}
document.addEventListener('animationend',e=>e.target.classList.remove('switching','morphing'));
function sendChange(op,field,extra){
 pending.set(field,{revision:++revision,value:extra.value});
 send(op,{...extra,revision});
}
function editField(key,value,preset){
 const current=key==='weights'?state.weights:key in flags?state.flags[key]:state.values[key];
 const previous=pending.get(key)?.value??current;
 if(Array.isArray(value)?value.every((v,i)=>v===previous[i]):value===previous)return;
 sendChange('edit',key,{key,value,preset});
}
document.querySelector('nav').innerHTML=tabs.map(t=>'<button data-tab="'+t+'">'+t+'</button>').join('');
$('kinds').innerHTML=kinds.map(k=>'<button data-kind="'+k+'">'+k+'</button>').join('');
$('weights').innerHTML=weights.map((t,i)=>'<label>'+t+'<output id="n'+i+'">30</output><input id="w'+i+'" type="range" min="0" max="100"></label>').join('');
$('flags').innerHTML=Object.entries(flags).map(([k,t])=>'<label><input id="'+k+'" type="checkbox"> '+t+'</label>').join('');
function direct(r){
 const [title,stations,timing,seat,price,available]=r.values;
 return '<article class="ticket direct"><div><b>'+esc(title)+'</b> '+esc(seat)+'<span class="pill">'+(r.demo?'虚构数据':r.flight?'机票参考价':'铁路参考价')+'</span><div class="times">'+esc(timing.split(' / ')[0])+'</div>'+esc(stations)+'<p>'+esc(timing.split(' / ')[1]||'')+' · '+esc(available)+'</p>'+esc(r.reference)+'</div><div class="fare"><strong>'+esc(price)+'</strong><small>'+(r.demo?'演示金额，无真实扣款':'未含两端接驳，请到平台核价')+'</small><div>'+btn('查看详情','details',r.key)+(r.demo?btn('模拟购买','simulate',r.key):(r.watch?btn('监测票价','add_watch',r.key):'')+btn('准备购票','prepare_purchase',r.key))+'</div></div></article>';
}
function journey(j){
 const legs=j.legs.map((l,i)=>{
   let actions='';
   if(l.kind==='ground'){
     const input='<input data-leg="'+esc(j.key+'/'+i)+'" inputmode="decimal" aria-label="预计公里数" value="'+esc(l.km)+'" placeholder="公里（选填）">';
     actions=[btn('地图核对接驳','map',j.key,i),input,btn('更新预算','km',j.key,i)].join(' ');
   }else if(l.kind==='train')actions=btn('单段实查','verify',j.key,i);
   return '<div class="leg"><b>'+({ground:'接驳',train:'火车',flight:'飞机'}[l.kind]||'')+' · '+esc(l.name)+'</b><p>'+esc(l.detail)+'</p>'+actions+'</div>';
 }).join('');
 return '<article class="ticket"><h2>'+esc(j.title)+'</h2><h3>'+esc(j.label)+'</h3><p>'+esc(j.detail)+'</p>'+j.selected.map(v=>'<p>参考班次 '+esc([v.code,v.date,v.dep+' → '+v.arrivalTime,v.arrivalDay?'+'+v.arrivalDay+'天':'',v.transferMinutes!=null?'换乘间隔 '+v.gapMinutes+' 分钟，预留 '+v.transferMinutes+' 分钟':''].join(' '))+'</p>').join('')+esc(j.note)+legs+'<p>每人票价参考加整车接驳预算。未含行李、路桥、候时及过夜费用。</p></article>';
}
function drawCards(){
 const rows=(kind==='组合'?[]:state.routes.filter(r=>kind==='全部'||(r.flight?'机票':'铁路')===kind)).concat(kind==='全部'||kind==='组合'?state.journeys:[]);
 const pages=Math.max(1,Math.ceil(rows.length/6));page=Math.min(Math.max(0,page),pages-1);
 const visible=rows.slice(page*6,page*6+6),sig=JSON.stringify([seq,page,kind,visible,state.empty]);
 $('page').textContent=rows.length?'第 '+(page+1)+' / '+pages+' 页 · 共 '+rows.length+' 条':'暂无方案';
 $('prev').disabled=page===0;$('next').disabled=page===pages-1;
 if(sig!==cardKey){
   const c=$('cards'),top=c.scrollTop;
   const active=document.activeElement;
   const previous=new Map();
   if(cardKey)for(const input of c.querySelectorAll('[data-leg]'))previous.set(input.dataset.leg,input);
   c.innerHTML=visible.length?visible.map(r=>r.legs?journey(r):direct(r)).join(''):'<p>'+esc(state.empty)+'</p>';
   for(const input of c.querySelectorAll('[data-leg]')){
     const old=previous.get(input.dataset.leg);
     if(old && old.value!==old.defaultValue)input.value=old.value;
     if(old===active)input.focus({preventScroll:true});
   }
   c.scrollTop=cardKey?top:0;cardKey=sig;
 }
 document.querySelectorAll('[data-kind]').forEach(b=>b.classList.toggle('on',b.dataset.kind===kind));
}
function drawPage(){
 document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('on',b.dataset.tab===tab));
 $('planner').hidden=tab!==tabs[0];$('other').hidden=tab===tabs[0];
 if(tab===tabs[0]){drawCards();return;}
 const [desc,group,tools]=info[tab], rows=state[group]||{};
 if(!(selected[group] in rows))selected[group]='';
 $('heading').textContent=tab;$('description').textContent=desc;
 const sig=JSON.stringify([tab,group?rows:state.share]);
 if(sig!==recordKey){
   recordKey=sig;
   $('tools').innerHTML=tools.map(([t,o])=>btn(t,o)).join('');
   $('records').innerHTML=group?Object.entries(rows).map(([k,v])=>'<article tabindex="0" role="button" data-record="'+esc(k)+'" class="record"><b>'+esc(v[0])+'</b><p>'+esc(v.slice(1).join(' · '))+'</p></article>').join('')||'<p>暂无记录</p>':'<article class="ticket">'+esc(state.share)+'</article>';
 }
 const ops=['refresh_watch','remove_watch','watch_details','cancel_order','open_source','source_details'];
 $('tools').querySelectorAll('button').forEach(b=>{
   b.dataset.key=selected[group];
   b.disabled=ops.includes(b.dataset.op)?!selected[group]:b.dataset.op==='share'&&!state.canShare;
 });
 for(const r of $('records').querySelectorAll('[data-record]'))r.classList.toggle('on',r.dataset.record===selected[group]);
}
function render(s){
 if(state && (s.seq<seq || s.ack<state.ack))return;
 // A snapshot may already be in the pipe when the user edits or changes tabs.
 for(const [field,sent] of pending)if(sent.revision<=s.ack)pending.delete(field);
 if(seq!==s.seq){pending.delete('kind');delete selected.sources;}
 const nextKind=pending.has('kind')?kind:s.kind;
 if(seq!==s.seq||kind!==nextKind){page=0;cardKey='';}
 state=s;seq=s.seq;kind=nextKind;
 const prevTab=tab;
 if(!pending.has('tab'))tab=s.tab;
 for(const [key,value] of Object.entries(s.values)){
   if(key==='from'||key==='to')$(key).textContent=value;
   else if(!pending.has(key)&&$(key).value!==value)$(key).value=value;
 }
 if(!pending.has('weights'))drawWeights(s.weights);
 for(const key of Object.keys(flags))if(!pending.has(key))$(key).checked=s.flags[key];
 $('status').textContent=s.status;$('summary').textContent=s.summary;$('note').textContent=s.note;
 $('search').disabled=!s.search;$('cancel').disabled=!s.cancel;drawPage();
 if(readyToShow && tab!==prevTab)pulse($(tab===tabs[0]?'planner':'other'),'switching');
 if(!readyToShow){
   window.chrome.webview.postMessage("ready-to-show");
   readyToShow=true;
 }
}
function drawWeights(values){
 values.forEach((v,i)=>{$('w'+i).value=v;$('n'+i).value=v;});
 $('sort').value=Object.keys(presets).find(name=>presets[name].every((v,i)=>v===values[i]))||'自定义';
}
document.addEventListener('click',e=>{
 const b=e.target.closest('button,[data-record]');if(!b)return;
 if(b.dataset.op==='hide_tray'||b.dataset.op==='quit_app'){send(b.dataset.op);return;}
 if(!state)return;
 if(b.dataset.tab){
   const changed=b.dataset.tab!==tab;
   tab=b.dataset.tab;drawPage();
   if(changed)pulse($(tab===tabs[0]?'planner':'other'),'switching');
   sendChange('tab','tab',{value:tab});return;
 }
 if(b.dataset.kind || (b.dataset.op==='show_journeys' && state.journeys.length)){
   kind=b.dataset.kind||'组合';page=0;cardKey='';drawCards();
   pulse($('cards'),'switching');
   sendChange(b.dataset.op||'kind','kind',{seq,value:kind});return;
 }
 if(b.hasAttribute('data-record')){selected[info[tab][1]]=b.dataset.record;drawPage();return;}
 if(b.id==='prev'||b.id==='next'){page+=b.id==='next'?1:-1;cardKey='';drawCards();pulse($('cards'),'switching');return;}
 if(b.dataset.op)send(b.dataset.op,{seq,key:b.dataset.key,index:Number(b.dataset.index),value:b.dataset.op==='km'?b.parentElement.querySelector('input').value:null});
});
$('records').addEventListener('dblclick',e=>{const r=e.target.closest('[data-record]');if(r&&['票价监测','来源平台'].includes(tab))send(tab==='票价监测'?'watch_details':'source_details',{seq,key:r.dataset.record});});
$('records').addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.hasAttribute('data-record'))e.target.click();});
$('cards').addEventListener('keydown',e=>{
 if(e.key==='Enter' && e.target.hasAttribute('data-leg')){
   e.preventDefault();
   e.target.parentElement.querySelector('[data-op="km"]').click();
 }
});
function handleFieldEdit(e){
 if(!state)return;
 const k=e.target.id;
 if(k==='sort' && e.type==='change'){
   const values=presets[e.target.value];
   drawWeights(values);
   editField('weights',values,e.target.value);
 }else if(/^w[012]$/.test(k)){
   const values=weights.map((_,i)=>Number($('w'+i).value));
   drawWeights(values);
   editField('weights',values,$('sort').value);
 }else if(k==='date'||k==='budget'||k==='mode')editField(k,e.target.value);
 else if(k in flags)editField(k,e.target.checked);
}
document.addEventListener('input',handleFieldEdit);
document.addEventListener('change',handleFieldEdit);
let clientSize;
function applyClientSize(){
 if(!clientSize)return;
 document.body.style.width=clientSize[0]/window.devicePixelRatio+'px';
 document.body.style.height=clientSize[1]/window.devicePixelRatio+'px';
}
function watchPixelRatio(){
 const resolution=window.matchMedia('(resolution: '+window.devicePixelRatio+'dppx)');
 resolution.addEventListener('change',()=>{applyClientSize();watchPixelRatio();},{once:true});
}
window.addEventListener('resize',applyClientSize);
watchPixelRatio();
window.chrome.webview.addEventListener('message',e=>{
 if(Array.isArray(e.data)){
   if(e.data.length===2 && e.data.every(n=>Number.isFinite(n)&&n>=0)){
     const bigJump=clientSize&&(Math.abs(e.data[0]-clientSize[0])>160||Math.abs(e.data[1]-clientSize[1])>120);
     clientSize=e.data;
     applyClientSize();
     if(bigJump)pulse($(tab===tabs[0]?'planner':'other'),'morphing');
   }
   return;
 }
 render(e.data);
});
send('ready');
