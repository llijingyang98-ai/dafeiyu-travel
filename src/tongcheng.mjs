import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { AppError, validateQuery } from './domain.mjs';
import { resolveCity, flightCityMatches } from './cities.mjs';

export function tongchengUrl(query) {
  const a=resolveCity(query.from), b=resolveCity(query.to);
  if (!a?.cityCode || !b?.cityCode) return 'https://www.ly.com/flights/home';
  return `https://www.ly.com/flights/itinerary/oneway/${a.cityCode}-${b.cityCode}?` + new URLSearchParams({date:query.date,from:query.from,to:query.to,childticket:'0,0'});
}

export function normalizeTongcheng(payload, query, now=Date.now()) {
  if (!payload?.ok || !Array.isArray(payload.rows) || payload.sourceUrl!==tongchengUrl(query)) throw new AppError('同程返回的查询路线无法核验',502);
  const quotes=new Map(); let skipped=0;
  for (const row of payload.rows) {
    const dep=row.flyOffTime, arr=row.arrivalTime;
    const datePattern=/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/;
    const depart=datePattern.test(dep||'')?Date.parse(dep.replace(' ','T')+':00+08:00'):NaN;
    const arrive=datePattern.test(arr||'')?Date.parse(arr.replace(' ','T')+':00+08:00'):NaN;
    const segment={depCityCode:row.departureCityCode,arrCityCode:row.arrivalCityCode,depStationCode:row.originAirportCode,arrStationCode:row.arriveAirportCode};
    const amount=String(row.lcp??'');
    if (!Number.isFinite(depart)||!Number.isFinite(arrive)||arrive<=depart||arrive-depart>86400000||dep.slice(0,10)!==query.date||!flightCityMatches(query.from,segment,'dep')||!flightCityMatches(query.to,segment,'arr')||!/^\d+(?:\.\d{1,2})?$/.test(amount)||Number(amount)<=0||Number(amount)>100000||!/^\w{2}\d{3,5}$/.test(row.flightNo||'')||typeof row.oapname!=='string'||typeof row.aapname!=='string'||row.stopNum!==0) {skipped++;continue;}
    const fareCents=Math.round(Number(amount)*100), fetchedAt=new Date(now).toISOString();
    const id='tongcheng:'+createHash('sha256').update([row.flightNo,dep,arr,row.originAirportCode,row.arriveAirportCode].join('|')).digest('hex').slice(0,24);
    const offer={sourceId:'tongcheng',source:'同程旅行',fareCents,totalCents:null,taxStatus:'unknown',baggageStatus:'unknown',refundStatus:'unknown',bookingUrl:payload.sourceUrl,fetchedAt,simulated:false};
    const quote={id,type:'flight',flightNo:row.flightNo,airline:row.airCompanyName||'',cabin:row.lcd||'舱等待核实',from:query.from,to:query.to,date:query.date,stationA:row.oapname,stationB:row.aapname,airportA:row.originAirportCode,airportB:row.arriveAirportCode,terminalA:row.offPoint||'',terminalB:row.boardPoint||'',departAt:dep,arriveAt:arr,dep:dep.slice(11),arrivalTime:arr.slice(11),arrivalDay:Math.round((Date.parse(arr.slice(0,10))-Date.parse(dep.slice(0,10)))/86400000),minutes:Math.round((arrive-depart)/60000),availability:row.lcn==='A'||/^\d+$/.test(String(row.lcn))&&Number(row.lcn)>0?'available':'unknown',stopCount:0,comparable:false,accessKnown:false,supportsWatch:false,simulated:false,offers:[offer],fetchedAt};
    if(!quotes.has(id)||quotes.get(id).offers[0].fareCents>fareCents)quotes.set(id,quote);
  }
  if(payload.rows.length&&!quotes.size)throw new AppError('同程返回数据与本次城市、日期或票价不一致，已拒绝展示',502);
  return {quotes:[...quotes.values()].sort((a,b)=>a.offers[0].fareCents-b.offers[0].fareCents),fetchedAt:new Date(now).toISOString(),warnings:[...(skipped?[`${skipped}条同程航班因信息不完整、经停或路线不符未展示`]:[]),'同程为网页起价快照，税费、行李、退改条件待核实；不代表最终订单总价。']};
}

export function collectTongcheng(query) {
  return new Promise((resolve,reject)=>{
    const child=spawn(process.env.TRAVEL_BROWSER_PYTHON||'python',[fileURLToPath(new URL('../integrations/tongcheng_flights.py',import.meta.url))],{windowsHide:true,stdio:['pipe','pipe','ignore'],env:{...process.env,PYTHONIOENCODING:'utf-8',PYTHONDONTWRITEBYTECODE:'1'}});
    let output='',done=false;
    const finish=(error,value)=>{if(done)return;done=true;clearTimeout(timer);error?reject(error):resolve(value);};
    const timer=setTimeout(()=>{child.kill();finish(new AppError('同程查询超时，请稍后重试',504));},35000);
    child.stdout.setEncoding('utf8');child.stdout.on('data',s=>{output+=s;if(output.length>4*1024*1024){child.kill();finish(new AppError('同程数据过大',502));}});
    child.stdin.on('error',()=>{});child.on('error',()=>finish(new AppError('同程浏览器采集环境未就绪',503)));
    child.on('close',code=>{try{const data=JSON.parse(output);if(code||!data.ok)throw new AppError(data.error||'同程查询失败',502);finish(null,data);}catch(e){finish(e instanceof AppError?e:new AppError('同程返回格式异常',502));}});
    child.stdin.end(JSON.stringify({...query,fromCode:resolveCity(query.from)?.cityCode,toCode:resolveCity(query.to)?.cityCode}));
  });
}

export class TongchengService {
  constructor({collect=collectTongcheng,now=Date.now}={}){this.collect=collect;this.now=now;this.cache=new Map();this.pending=new Map();this.lastAttempt=0;}
  async search(input){
    const query=validateQuery(input,this.now()),key=[query.from,query.to,query.date].join('|');
    if(!resolveCity(query.from)?.cityCode||!resolveCity(query.to)?.cityCode)throw new AppError('该城市没有可核验的航空城市代码；请选择附近机场城市',422);
    const cached=this.cache.get(key);if(cached&&cached.until>this.now())return {...cached.value,cached:true};
    if(this.pending.has(key))return this.pending.get(key);
    if(this.pending.size||this.lastAttempt&&this.now()-this.lastAttempt<15000)throw new AppError('同程查询过密，请15秒后重试',429);
    this.lastAttempt=this.now();
    const task=Promise.resolve().then(()=>this.collect(query)).then(data=>{const value=normalizeTongcheng(data,query,this.now());this.cache.set(key,{until:this.now()+60000,value});return {...value,cached:false};}).finally(()=>this.pending.delete(key));
    this.pending.set(key,task);return task;
  }
}
