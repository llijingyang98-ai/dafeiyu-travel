import http from 'node:http';
import { randomBytes, timingSafeEqual } from 'node:crypto';
import { pathToFileURL } from 'node:url';
import { join } from 'node:path';
import { AppError, validateQuery } from './domain.mjs';
import { resolveCity } from './cities.mjs';

export const accountChannels = {
  tuniu: {name:'途牛',endpoint:'https://openapi.tuniu.cn/hybrid/mcp/flight',scope:'capability:invoke',tool:'searchLowestPriceFlight',cost:'以途牛授权页面和账户规则为准'},
  variflight: {name:'飞常准',endpoint:'https://ai.variflight.com/servers/aviation/mcp',tool:'getFlightPriceByCities',cost:'官方文档标价25积分/次，约0.25元；从账户额度扣除'},
};

export async function channelFetch(url, options) {
  const response=await fetch(url,{...options,signal:AbortSignal.timeout(20000)});
  // Tuniu's HTTPS endpoint advertises an HTTP metadata URL. Pin its verified HTTPS resource metadata instead.
  const header=response.headers.get('www-authenticate');
  if(new URL(url).origin==='https://openapi.tuniu.cn'&&header?.includes('resource_metadata="http://openapi.tuniu.cn/.well-known/oauth-protected-resource"')){
    const headers=new Headers(response.headers);
    headers.set('www-authenticate',header.replace('http://openapi.tuniu.cn/.well-known/oauth-protected-resource','https://openapi.tuniu.cn/.well-known/oauth-protected-resource/hybrid/mcp/flight'));
    return new Response(response.body,{status:response.status,statusText:response.statusText,headers});
  }
  return response;
}

export function channelArguments(id, input, now=Date.now()) {
  const query=validateQuery(input,now);
  if(id==='tuniu')return {departureCityName:query.from,arrivalCityName:query.to,departureDate:query.date};
  if(id==='variflight'){
    const dep=resolveCity(query.from)?.cityCode,arr=resolveCity(query.to)?.cityCode;
    if(!dep||!arr)throw new AppError('请选择有航空城市代码的城市',422);
    return {dep_city:dep,arr_city:arr,dep_date:query.date};
  }
  throw new AppError('账号渠道不存在',404);
}

export class AccountChannels {
  constructor({now=Date.now}={}){this.now=now;this.sessions=new Map();this.stopped=false;}
  states(){return Object.entries(accountChannels).map(([id,c])=>({id,name:c.name,state:this.sessions.get(id)?.state||'disconnected',cost:c.cost,detail:this.sessions.get(id)?.detail||'未授权；网页登录账号仍需单独授权'}));}
  async sdk(){
    const root=process.env.TRAVEL_MCP_SDK||'node_modules\\@modelcontextprotocol\\sdk\\dist\\esm';
    try{return await Promise.all([import(pathToFileURL(join(root,'client/index.js'))),import(pathToFileURL(join(root,'client/streamableHttp.js')))]);}
    catch{throw new AppError('官方MCP SDK未安装，请检查电脑采集环境',503);}
  }
  async connect(id){
    if(this.stopped)throw new AppError('程序正在关闭',409);
    const config=accountChannels[id];if(!config)throw new AppError('账号渠道不存在',404);
    await this.disconnect(id);
    const [{Client},{StreamableHTTPClientTransport}]=await this.sdk();
    const session={state:'connecting',detail:'正在连接官方授权服务',stateValue:randomBytes(32).toString('base64url')};
    this.sessions.set(id,session);
    const provider={
      get redirectUrl(){return session.redirectUrl;},
      get clientMetadata(){return {client_name:'大肥鱼行程规划',redirect_uris:[session.redirectUrl],grant_types:['authorization_code','refresh_token'],response_types:['code'],token_endpoint_auth_method:'none',...(config.scope?{scope:config.scope}:{})};},
      state:()=>session.stateValue,
      clientInformation:()=>session.clientInfo,saveClientInformation:value=>{session.clientInfo=value;},
      tokens:()=>session.tokens,saveTokens:value=>{session.tokens=value;},
      saveCodeVerifier:value=>{session.verifier=value;},codeVerifier:()=>session.verifier,
      redirectToAuthorization:url=>{
        if(url.protocol!=='https:'||url.origin!==new URL(config.endpoint).origin)throw new Error('Unexpected authorization origin');
        session.authorizationUrl=url.href;session.state='authorizing';session.detail='请在官方网页完成登录与授权';
      },
      invalidateCredentials:scope=>{if(scope==='all'||scope==='tokens')session.tokens=undefined;if(scope==='all'||scope==='client')session.clientInfo=undefined;if(scope==='all'||scope==='verifier')session.verifier=undefined;},
    };
    const makeClient=()=>{
      if(session.disposed||this.stopped)throw new Error('Session closed');
      session.client=new Client({name:'dafeiyu-travel',version:'0.11.0'},{capabilities:{}});
      session.transport=new StreamableHTTPClientTransport(new URL(config.endpoint),{authProvider:provider,fetch:channelFetch});
      return session.client.connect(session.transport,{timeout:25000});
    };
    session.callback=http.createServer(async(req,res)=>{
      const reply=(status,message)=>{res.writeHead(status,{'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store','Referrer-Policy':'no-referrer'});res.end(message);};
      const callbackUrl=new URL(req.url,'http://127.0.0.1');
      const supplied=Buffer.from(callbackUrl.searchParams.get('state')||''),expected=Buffer.from(session.stateValue);
      if(req.method!=='GET'||req.headers.host!==new URL(session.redirectUrl).host||callbackUrl.pathname!=='/oauth/callback'||supplied.length!==expected.length||!timingSafeEqual(supplied,expected))return reply(400,'授权回调无效，请回到程序重新连接。');
      if(session.state!=='authorizing')return reply(409,'此授权请求已处理。');
      if(callbackUrl.searchParams.has('error')||!callbackUrl.searchParams.get('code')){
        session.state='error';session.detail='授权被取消或拒绝';reply(400,'授权未完成，请返回程序。');this.stopCallback(session);return;
      }
      session.state='connecting';
      try{
        await session.transport.finishAuth(callbackUrl.searchParams.get('code'));
        await session.client.close().catch(()=>{});
        await makeClient();
        await this.ready(session,config);
        reply(200,'授权成功，请返回大肥鱼行程规划。报价查询需在程序内手动发起。');
      }catch{session.state='error';session.detail='官方授权未完成；请重新连接，账号登录不等于接口授权';reply(502,'连接未完成，请返回程序重新连接。');}
      finally{this.stopCallback(session);}
    });
    await new Promise((ok,fail)=>{session.callback.once('error',fail);session.callback.listen(0,'127.0.0.1',ok);});
    session.redirectUrl=`http://127.0.0.1:${session.callback.address().port}/oauth/callback`;
    session.timer=setTimeout(()=>{session.state='error';session.detail='授权等待超时，请重新连接';this.stopCallback(session);},300000);session.timer.unref();
    try{await makeClient();await this.ready(session,config);this.stopCallback(session);}
    catch{
      if(!session.authorizationUrl){session.state='error';session.detail='官方连接失败；可能需要开放平台资格或服务暂不可用';this.stopCallback(session);}
    }
    return {id,state:session.state,detail:session.detail,authorizationUrl:session.authorizationUrl};
  }
  async ready(session,config){
    const list=await session.client.listTools();
    if(session.disposed||this.stopped)throw new Error('Session closed');
    if(!list.tools.some(t=>t.name===config.tool))throw new Error('Required fare tool unavailable');
    session.state='connected';session.detail='已授权；报价仅手动查询，退出程序清除登录凭据';session.authorizationUrl=undefined;
  }
  stopCallback(session){clearTimeout(session.timer);session.callback?.close();}
  async disconnect(id){
    const session=this.sessions.get(id);if(!session)return;
    this.sessions.delete(id);session.disposed=true;this.stopCallback(session);await session.client?.close().catch(()=>{});session.tokens=undefined;session.clientInfo=undefined;session.verifier=undefined;
  }
  async query(id,input){
    const config=accountChannels[id];if(!config)throw new AppError('账号渠道不存在',404);
    const args=channelArguments(id,input,this.now()),session=this.sessions.get(id);
    if(!session||session.state!=='connected')throw new AppError('请先完成该平台网页登录授权',409);
    if(input.acknowledgeCost!==true)throw new AppError('请先确认本次查询的额度消耗说明',409);
    if(session.running)throw new AppError('该渠道正在查询，请等待结果',429);
    session.running=true;
    try{
      const result=await session.client.callTool({name:config.tool,arguments:args},undefined,{timeout:40000});
      if(result.isError)throw new Error('Upstream tool error');
      // shortcut: provider schemas need authorized live fixtures before numeric fares enter comparison cards.
      const text=(result.content||[]).filter(c=>c.type==='text').map(c=>c.text).join('\n');
      const structured=result.structuredContent;
      const output=structured?JSON.stringify(structured,null,2):text;
      if(!output||output.length>500000||/^Error executing tool/.test(output))throw new Error('Invalid tool result');
      return {id,source:config.name,query:{from:input.from,to:input.to,date:input.date},fetchedAt:new Date(this.now()).toISOString(),referenceText:output,comparable:false,note:'官方工具原始返回，尚未逐条完成机场、日期、税费核验；仅供核对，不进入方案排名。'};
    }catch{throw new AppError('官方报价工具未成功返回；请检查授权、额度和平台状态，未自动重试扣费查询',502);}
    finally{session.running=false;}
  }
  async close(){this.stopped=true;await Promise.all([...this.sessions.keys()].map(id=>this.disconnect(id)));}
}
