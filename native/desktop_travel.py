"""Region scopes, mixed-mode candidates and reviewed browser ticketing for the desktop app."""
import json
import os
from pathlib import Path
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone, timedelta
import tkinter as tk
from tkinter import messagebox, simpledialog
import customtkinter as ctk
from travel_planning import allowed_url, journey_candidates, rail_url, region_entries, valid_departure, validate_purchase_drafts


class TravelFeatures:
    def _dialog_owner(self, preferred=None):
        helper = getattr(self, 'dialog_parent', None)
        if callable(helper):
            return helper(preferred)
        return preferred if preferred is not None else self

    def paged_window(self, title, rows, render, page_size=8):
        from desktop_ui import label, button
        window=ctk.CTkToplevel(self); window.title(title); window.geometry('900x650'); window.minsize(760,500)
        if not getattr(self, 'browser_window', False): window.transient(self)
        window.configure(fg_color='#eef2f7')
        if hasattr(self, 'present_popup'): self.present_popup(window)
        toolbar=ctk.CTkFrame(window,fg_color='transparent');toolbar.pack(fill='x',padx=20,pady=15)
        info=label(toolbar,title,size=18,bold=True);info.pack(side='left')
        body=ctk.CTkScrollableFrame(window,fg_color='transparent');body.pack(fill='both',expand=True,padx=20,pady=(0,15))
        page=[0]; pages=max(1,(len(rows)+page_size-1)//page_size)
        def draw(delta=0):
            page[0]=max(0,min(pages-1,page[0]+delta))
            for child in body.winfo_children():child.destroy()
            info.configure(text=f'{title} · 第{page[0]+1}/{pages}页 · 共{len(rows)}项')
            for row in rows[page[0]*page_size:(page[0]+1)*page_size]:
                card=ctk.CTkFrame(body,fg_color='white',corner_radius=14,border_width=1,border_color='#e0e7f0');card.pack(fill='x',pady=(0,12))
                inner=ctk.CTkFrame(card,fg_color='transparent');inner.pack(fill='x',padx=16,pady=12)
                render(inner,row,window)
            if not rows:label(body,'暂无记录。').pack(anchor='w')
            previous.configure(state='normal' if page[0]>0 else 'disabled')
            following.configure(state='normal' if page[0]+1<pages else 'disabled')
            body._parent_canvas.yview_moveto(0)
        following=button(toolbar,'下一页',lambda:draw(1),width=75);following.pack(side='right',padx=4)
        previous=button(toolbar,'上一页',lambda:draw(-1),width=75);previous.pack(side='right',padx=4)
        draw();return window

    def city_named(self, name):
        return next((c for c in self.cities if name==c['name'] or name in c.get('aliases',[])),None)

    def expand_regions(self):
        from desktop_ui import label,button
        scopes={k:v for k,v in self.region_scopes.items() if self.values[k].get()==v.get('label')}
        if not scopes:return False
        regions=json.loads((self.resource_root/'resources/regions.json').read_text(encoding='utf-8'))
        targets={}
        for key in ['from','to']:
            if key in scopes:targets[key]=region_entries(regions,scopes[key],self.cities)
            else:
                name=self.values[key].get();city=self.city_named(name)
                targets[key]=[dict(name=name,city=city,queryable=bool(city))]
        a,b=targets['from'],targets['to']
        def render(parent,index,window):
            x,y=a[index//len(b)],b[index%len(b)];ca,cb=x['city'],y['city']
            label(parent,x['name']+' → '+y['name'],size=17,bold=True).pack(anchor='w',pady=(12,3))
            if not ca or not cb:label(parent,f"{x.get('context','')} → {y.get('context','')} · 交通目录未覆盖，未替换为上级市。",color='#58687d').pack(anchor='w');return
            if ca['id']==cb['id']:label(parent,'同一交通城市，请查询本地接驳。').pack(anchor='w');return
            def query():
                for key,city in [('from',ca),('to',cb)]:self.region_scopes.pop(key,None);self.values[key].set(city['name'])
                window.destroy();self.search()
            button(parent,'实查该线路',query,width=150).pack(anchor='w',pady=(2,12))
        self.save_preferences()
        self.paged_window('范围内全部地点（选线路逐条实查）',range(len(a)*len(b)),render)
        self.status.set('已展开范围内全部地点，尚未采集票价。');return True

    def show_journeys(self, focus=True):
        from journey_checks import leg_key, verification_jobs, summarize_leg,ground_override_key
        if not self.query or self.query['mode']!='real':return
        a,b=self.city_named(self.query['from']),self.city_named(self.query['to'])
        if not a or not b:return
        if getattr(self,'journey_sequence',None)!=self.sequence:
            self.journey_sequence=self.sequence
            self.journey_checks={}
            plans=[p for p in journey_candidates(self.cities,a,b,self.query['date'],self.query['types']) if len(p['legs'])>1]
            for plan in plans:
                for index,leg in enumerate(plan['legs']):
                    if leg['type']=='ground':
                        saved=self.ground_overrides.get(ground_override_key(self.query,plan,index))
                        if saved is not None:leg['estimateKm']=saved
            self.journey_rows={f'journey:{i}':p for i,p in enumerate(plans)}
            for leg in verification_jobs(plans):
                if (leg['from'],leg['to'],leg['date'])==(self.query['from'],self.query['to'],self.query['date']):
                    result=getattr(self,'last_result',{})
                    source='rail' if leg['type']=='train' else 'tongcheng'
                    if any(s.get('id')==source and s.get('state')=='live' for s in result.get('sources',[])) or leg['type']=='flight' and result.get('flightQuotes'):
                        self.journey_checks[leg_key(leg)]=summarize_leg(leg,result)
            self.journey_jobs=[l for l in verification_jobs(plans) if leg_key(l) not in self.journey_checks]
            self.journey_done=0
            if self.journey_jobs:
                self.cancel_button.configure(state='normal')
                self.after(15500,lambda seq=self.sequence:self.verify_next_journey_leg(seq))
        for key in self.journey_rows:self.table.data[key]=()
        self.table.schedule()
        if focus:self.table.filter_kind('组合')

    def render_journey_card(self,parent,iid):
        from desktop_ui import CardCanvas,BLUE,INK,MUTED,LINE
        from journey_checks import leg_description,ground_budget,plan_cost_reference,ground_override_key,TRANSFER_NOTE
        plan=self.journey_rows[iid];entries={};errors={}
        def update(index,leg):
            key=ground_override_key(self.query,plan,index)
            try:
                text=entries[index].var.get().strip()
                if not text:leg.pop('estimateKm',None);self.ground_overrides.pop(key,None)
                else:
                    km=float(text)
                    if not 0<km<=3000:raise ValueError()
                    leg['estimateKm']=km
                    self.ground_overrides[key]=km
                errors.pop(index,None)
                self.save_preferences()
                self.table.refresh_journeys()
            except ValueError:
                errors[index]='预计公里数请输入0–3000之间的正数，或留空恢复默认预算。';box.redraw()
        def draw(c,w):
            s=c.s;wrap=w-40;y=16
            def para(value,size=12,color=MUTED,bold=False,gap=0):
                nonlocal y
                item=c.text(20,y+gap,value,size,color,bold=bold,wrap=wrap);y=c.box(item)[3]
            para(plan['title'].replace('（待核验）',''),17,INK,True)
            reference=plan_cost_reference(plan,self.journey_checks)
            para(reference['label'],20,BLUE,True,8)
            para(reference['detail'],12,MUTED,False,2)
            for selected in reference['selected']:
                para(f"参考班次：{selected.get('code','')} / {selected['date']} {selected.get('dep','')} → {selected.get('arrivalTime','')} +{selected.get('arrivalDay',0)}天",12,INK,False,2)
                if 'transferMinutes' in selected:para(f"换乘间隔 {selected['gapMinutes']}分钟 / 假设至少预留 {selected['transferMinutes']}分钟",12,INK)
            if reference['timing'] in ('matched','unmatched','unknown'):para(TRANSFER_NOTE,11,MUTED,False,2)
            for index,leg in enumerate(plan['legs']):
                kind={'train':'火车','flight':'飞机','ground':'接驳'}[leg['type']]
                para(f"{kind} · {leg['from']} → {leg['to']} · {leg['date']}",14,INK,True,12)
                description=leg_description(leg,self.journey_checks)
                if leg['type']=='ground':
                    low,high,basis=ground_budget(leg);description=f'接驳预算 ¥{low}–{high} · {basis}（非实时报价）'
                para(description,12,MUTED,False,2)
                if leg['type']=='ground':
                    y+=8
                    c.button(20,y,150,y+32,'地图核对接驳',lambda l=leg:self.open_travel_url(l['url']))
                    entry=entries.get(index)
                    if entry is None:
                        var=tk.StringVar(value=str(leg.get('estimateKm','')))
                        entry=tk.Entry(c,textvariable=var,font=c.font(13),relief='flat',bd=0,bg='white',fg=INK,insertbackground=INK,
                                       highlightthickness=max(1,round(s)),highlightbackground=LINE,highlightcolor=BLUE)
                        entry.var=var;entry.bind('<Return>',lambda e,i=index,l=leg:update(i,l));entries[index]=entry
                    c.create_window(158*s,y*s,window=entry,anchor='nw',width=round(110*s),height=round(32*s))
                    c.text(274,y+16,'公里（选填）',11,MUTED,anchor='w')
                    c.button(354,y,450,y+32,'更新预算',lambda i=index,l=leg:update(i,l))
                    y+=32
                    if errors.get(index):para(errors[index],11,'#b42318',False,4)
            para('每人票价最低参考 + 整车接驳预算；未含机票税费、行李、路桥、停车、候时及过夜费。\n预算按假设里程计算，未保证各段最低价可衔接，不用于自动下单或硬性预算筛选。',11,MUTED,False,12)
            return y+16
        box=CardCanvas(parent,draw)
        box.pack_in_list();self.table.items[iid]=box

    def verify_next_journey_leg(self,sequence):
        from journey_checks import leg_key,summarize_leg,advance_plan_dates,verification_jobs
        if sequence!=self.sequence or not self.query:return
        if not self.journey_jobs:
            self.cancel_button.configure(state='disabled');self.status.set('组合路段核查完成；实际结果已写入主列表。');return
        leg=self.journey_jobs.pop(0);key=leg_key(leg)
        self.journey_checks[key]={'state':'checking'};self.table.refresh_journeys()
        self.status.set(f"核查组合路段：{leg['from']} → {leg['to']}；剩余{len(self.journey_jobs)}段（可停止）")
        payload=dict(self.query,**{'from':leg['from'],'to':leg['to'],'date':leg['date'],'types':[leg['type']]})
        def finish(value=None,error=None):
            if sequence!=self.sequence:return
            self.journey_checks[key]={'state':'error','detail':str(error),'rows':[]} if error else summarize_leg(leg,value)
            advance_plan_dates(list(self.journey_rows.values()),self.journey_checks)
            queued={leg_key(l) for l in self.journey_jobs}
            for pending in verification_jobs(list(self.journey_rows.values())):
                if leg_key(pending) not in self.journey_checks and leg_key(pending) not in queued:
                    self.journey_jobs.append(pending);queued.add(leg_key(pending))
            self.journey_done+=1;self.table.refresh_journeys()
            self.after(15500,lambda:self.verify_next_journey_leg(sequence))
        self.api('/api/legs/verify',payload,callback=lambda v:finish(value=v),error=lambda e:finish(error=e))

    def verify_leg(self,leg):
        day=simpledialog.askstring('铁路段日期','后续段跨日请改日期；本次仅核查这一段，不代表全程已可衔接。',initialvalue=leg['date'],parent=self)
        if day is None:return
        q=dict(self.query,**{'from':leg['from'],'to':leg['to'],'date':day.strip(),'types':['train'],'onlyAvailable':False})
        def show(value):
            rows=value.get('routes',[])
            body='\n'.join(f"{r['code']} {r['stationA']} → {r['stationB']} {r['dep']} → {r['arrivalTime']} +{r.get('arrivalDay',0)}天 {r['seat']} ¥{r['fare']:.2f}" for r in rows)
            self.show_text('本段铁路实查（全程衔接待确认）',(body or '没有返回可核验的直达方案。')+'\n\n'+'\n'.join(value.get('warnings',[])))
        self.api('/api/search',q,callback=show,error=lambda msg:messagebox.showinfo('本段查询失败',msg))

    def open_travel_url(self,url):
        if not allowed_url(url):messagebox.showinfo('链接未核实','请自行打开平台官方App或网站。');return
        import webbrowser
        webbrowser.open(url)

    def draft_path(self):return self.prefs_file.with_name('purchase-drafts.json')
    def read_drafts(self):
        path=self.draft_path();rows=json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
        return validate_purchase_drafts(rows)
    def write_drafts(self,rows):
        path=self.draft_path();path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_suffix('.json.tmp')
        temp.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8');os.replace(temp,path)
    def save_draft(self,row):
        if row.get('simulated') is not False or not self.query or self.query['mode']!='real':raise ValueError('只有真实方案可进入购票准备。')
        rows=self.read_drafts();ident=row['id']+'|'+self.query['date']
        existing=next((r for r in rows if r['id']==ident),None)
        if existing:return existing
        offers=row.get('offers',[]);url=offers[0].get('bookingUrl','') if offers else row.get('sourceUrl','')
        a,b=self.city_named(self.query['from']),self.city_named(self.query['to'])
        if not allowed_url(url):url=rail_url(a,b,self.query['date'])
        draft=dict(id=ident,query=dict(self.query),route=dict(row),url=url,state='draft',savedAt=time.time())
        rows.append(draft);self.write_drafts(rows);return draft

    def prepare_purchase(self,row=None):
        row=row or self.selected(self.table,self.rows)
        if not row:return
        try:draft=self.save_draft(row)
        except (OSError,ValueError,KeyError) as e:messagebox.showinfo('未保存',str(e));return
        self.status.set('已保存电脑购票清单；不是订单，尚未锁票或付款。')
        self.show_purchase_drafts()

    def show_purchase_drafts(self):
        from desktop_ui import label,button
        try:rows=self.read_drafts()
        except (OSError,ValueError) as e:messagebox.showinfo('无法读取',str(e));return
        def render(parent,item,window):
            q,r=item['query'],item['route']
            label(parent,f"{q['from']} → {q['to']}  {q['date']}  {r.get('code',r.get('flightNo',''))}",size=17,bold=True).pack(anchor='w',pady=(12,4))
            label(parent,{'draft':'购票清单：不是订单，需重新核价','submission_attempted':'已尝试提交，先核对官网未完成订单','uncertain':'提交结果不明，先核对官网','awaiting_payment':'官网已返回待支付订单，付款由你完成'}.get(item['state'],item['state']),color='#58687d').pack(anchor='w')
            if item.get('orderId'):label(parent,'官网订单号：'+item['orderId'],size=14).pack(anchor='w')
            try:
                offers=r.get('offers',[]);amount=min(o['fareCents'] for o in offers)/100 if offers else sum(r.get(k,0) for k in ['fare','fee','access'])
                label(parent,f'保存时参考价 ¥{amount:.2f} · 当前价格和余票需重新核对',size=12,color='#58687d').pack(anchor='w')
            except (TypeError,ValueError,KeyError):label(parent,'保存时价格无法读取，请重新查价。',color='#58687d').pack(anchor='w')
            actions=ctk.CTkFrame(parent,fg_color='transparent');actions.pack(fill='x',pady=8)
            button(actions,'去平台核价',lambda:self.open_travel_url(item['url']),width=125).pack(side='left',padx=(0,8))
            button(actions,'重查这条线路',lambda:self.recheck_draft(item,window),width=125).pack(side='left',padx=(0,8))
            if r.get('type')=='train':button(actions,'12306下单助手',lambda:self.start_order_assistant(item,window),primary=True,width=155).pack(side='left',padx=(0,8))
            secondary=ctk.CTkFrame(parent,fg_color='transparent');secondary.pack(fill='x',pady=(0,8))
            if item['state'] in ['submission_attempted','uncertain']:
                def unlock():
                    process=getattr(self,'order_process',None)
                    if process and process.poll() is None:messagebox.showinfo('先完成当前会话','请先在当前下单浏览器核对订单并关闭助手，再决定是否解锁。');return
                    if messagebox.askyesno('已亲自核对官网订单？','只有你已在12306官网检查未完成及已支付订单，确认这一行程没有订单，才可重新准备。\n\n这不是取消订单，也不会退款。确定已经核对无订单？',parent=window):
                        self.update_order_state(item['id'],'draft');window.destroy();self.show_purchase_drafts()
                button(secondary,'核对无订单后解锁',unlock,width=160).pack(side='left',padx=(0,8))
            def remove():
                if item['state']!='draft':messagebox.showinfo('请先核对订单','先在官网确认订单状态，此按钮不会取消真实订单。');return
                self.write_drafts([r for r in self.read_drafts() if r['id']!=item['id']]);window.destroy();self.show_purchase_drafts()
            button(secondary,'移出清单',remove,width=100).pack(side='left')
        window=self.paged_window('电脑购票清单（独立于模拟订单）',rows,render)
        self.draft_window = window
        bar=ctk.CTkFrame(window,fg_color='transparent');bar.pack(fill='x',side='bottom',padx=20,pady=(0,14))
        button(bar,'多票一次确认下单（同车次合单，不同车次拆单）',self.start_batch_purchase,primary=True,width=330).pack(side='left')

    def recheck_draft(self,item,window):
        q=dict(item['query']);today=datetime.now(timezone(timedelta(hours=8))).date()
        if not valid_departure(q['date'],today):
            day=simpledialog.askstring('更新出发日期','这份清单日期已过或无效，请明确选择新的出发日期（YYYY-MM-DD）。',initialvalue=today.isoformat(),parent=window)
            if day is None:return
            if not valid_departure(day.strip(),today):messagebox.showinfo('日期无效','请填写今天或之后的有效日期。',parent=window);return
            q['date']=day.strip()
        self.region_scopes.clear()
        for key in ['from','to','date','budget']:self.values[key].set(str(q[key]))
        self.values['mode'].set('多平台实查')
        for key in ['train','flight']:self.flags[key].set(key in q.get('types',['train','flight']))
        for key in ['availableFirst','onlyAvailable']:
            if isinstance(q.get(key),bool):self.flags[key].set(q[key])
        if isinstance(q.get('weights'),list) and len(q['weights'])==3:
            for var,value in zip(self.weight_values,q['weights']):var.set(value)
        window.destroy();self.navigate('行程规划');self.search()

    def update_order_state(self,ident,state,order_id=None):
        rows=self.read_drafts();item=next((r for r in rows if r['id']==ident),None)
        if item is None:raise ValueError('购票清单不存在，未提交。')
        item['state']=state
        if order_id:item['orderId']=order_id
        self.write_drafts(rows)

    def batch_order_line(self,order):
        names={'pending':'待处理','preparing':'准备中','review':'待确认','submitting':'提交中','awaiting_payment':'待支付','uncertain':'结果未知','blocked':'被拦下'}
        timing=' / '.join(f'{key} {value}ms' for key,value in (order.get('timings') or {}).items() if value is not None)
        line=f"第{order['index']}单 · {order['date']} {order['train']} {order['stationA']}→{order['stationB']} · {order['passengerCount']}人（{'、'.join(order['seats'])}） · 确认清单预算 ¥{order['budgetCents']/100:.2f} · {names.get(order['state'],order['state'])}"
        if order.get('totalCents'):line+=f" · 官方总额 ¥{order['totalCents']/100:.2f}"
        if order.get('orderId'):line+=f" · 订单号 {order['orderId']}"
        if order.get('userProceeded'):line+=' · 你已标记处理'
        if order.get('message'):line+='\n'+order['message']
        if timing:line+=f"\n分段耗时：{timing}"
        return line

    def sync_batch_drafts(self, orders):
        transitions = {
            'submitting': ('submission_attempted', {'draft'}),
            'awaiting_payment': ('awaiting_payment', {'draft', 'submission_attempted', 'uncertain'}),
            'uncertain': ('uncertain', {'draft', 'submission_attempted'}),
        }
        relevant = [o for o in (orders or []) if o.get('state') in transitions]
        if not relevant:
            return
        try:
            rows = self.read_drafts()
        except (OSError, ValueError):
            if getattr(self, 'status', None):
                self.status.set('多票状态已更新，但购票清单读取失败，请在官网核对订单。')
            return
        changed = False
        for order in relevant:
            target_state, allowed_sources = transitions[order['state']]
            order_id = order.get('orderId')
            for draft in rows:
                route = draft.get('route', {})
                query = draft.get('query', {})
                if route.get('type') != 'train' or draft.get('state') not in allowed_sources:
                    continue
                if (query.get('date'), route.get('code'), route.get('stationA'), route.get('stationB')) != (
                    order.get('date'), order.get('train'), order.get('stationA'), order.get('stationB')
                ):
                    continue
                if order.get('dep') and route.get('dep') and route.get('dep') != order.get('dep'):
                    continue
                if draft.get('state') != target_state:
                    draft['state'] = target_state
                    changed = True
                if order_id and target_state in ('awaiting_payment', 'uncertain') and draft.get('orderId') != order_id:
                    draft['orderId'] = order_id
                    changed = True
        if changed:
            try:
                self.write_drafts(rows)
            except OSError:
                if getattr(self, 'status', None):
                    self.status.set('多票状态已更新，但本地清单保存失败，请在官网核对订单。')

    def start_batch_purchase(self):
        parent = self._dialog_owner(getattr(self, 'draft_window', None))
        active=getattr(self,'order_process',None)
        if active and active.poll() is None:messagebox.showinfo('助手已打开','请先关闭当前单票下单助手窗口，再使用多票合并确认。',parent=parent);return
        def open_or_create(value):
            if value.get('planId') and value.get('status') != 'stopped':
                self.show_batch_window(value)
                return
            try:rows=self.read_drafts()
            except (OSError,ValueError) as e:messagebox.showinfo('无法读取',str(e),parent=parent);return
            today=datetime.now(timezone(timedelta(hours=8))).date();tickets=[]
            for item in rows:
                if item.get('state')!='draft' or item.get('route',{}).get('type')!='train':continue
                if not valid_departure(item['query']['date'],today):
                    messagebox.showinfo('日期需更新','清单里有已过期的出发日期，请先“重查这条线路”更新日期再合并下单。',parent=parent);return
                tickets.append(dict(query=item['query'],route=item['route'],url=item['url']))
            if not tickets:messagebox.showinfo('没有可确认的清单','购票清单里还没有可确认的真实铁路方案（草稿状态）。',parent=parent);return
            self.api('/api/purchase/batch',dict(idempotencyKey=str(uuid.uuid4()),tickets=tickets),callback=lambda value:self.show_batch_window(value),error=lambda msg:messagebox.showinfo('批次未创建',msg,parent=parent))
        self.api('/api/purchase/batch',callback=open_or_create,
                 error=lambda msg:messagebox.showinfo('批次查询失败',msg,parent=parent))

    def show_batch_window(self,snapshot=None):
        from desktop_ui import label,button
        window=ctk.CTkToplevel(self);window.title('多票一次确认下单 · 官方浏览器助手');window.geometry('880x600');window.minsize(780,520)
        self.batch_window = window
        if not getattr(self, 'browser_window', False): window.transient(self)
        if hasattr(self, 'present_popup'): self.present_popup(window)
        info=label(window,'正在获取批次状态…',size=14,wraplength=820,justify='left');info.pack(fill='both',expand=True,padx=24,pady=14)
        actions=ctk.CTkFrame(window,fg_color='transparent');actions.pack(fill='x',padx=24,pady=(0,10))
        current = {}
        def call(path,title):
            plan_id, index = current.get('planId'), current.get('index')
            if not plan_id or not isinstance(index, int):
                return
            body = dict(planId=plan_id, index=index)
            if path.endswith('/close') and current.get('status') == 'uncertain':
                confirmed = messagebox.askyesno(
                    '核对官方订单后结束批次',
                    '请先在12306官网或 App 核对未完成订单。你已核对并确认结束当前批次吗？',
                    parent=window,
                )
                if not confirmed or not window.winfo_exists():
                    return
                if (current.get('planId'), current.get('index'), current.get('status')) != (plan_id, index, 'uncertain'):
                    return
                body['checkedOfficial'] = True
            self.api(path,body,callback=render,error=lambda msg:messagebox.showinfo(title,msg,parent=window))
        read_button=button(actions,'读取官方确认单',lambda:call('/api/purchase/batch/review','读取失败'),width=150);read_button.pack(side='left',padx=(0,8))
        confirm_button=button(actions,'确认并下单（不支付）',lambda:call('/api/purchase/batch/confirm','未提交'),primary=True,width=170);confirm_button.pack(side='left',padx=(0,8))
        continue_button=button(actions,'已支付/已处理，继续下一单',lambda:call('/api/purchase/batch/payment-done','继续失败'),width=200);continue_button.pack(side='left',padx=(0,8))
        stop_button=button(actions,'停止批次',lambda:call('/api/purchase/batch/close','停止失败'),width=110);stop_button.pack(side='left')
        def render(value):
            nonlocal current
            try:
                if not window.winfo_exists():return
            except Exception:return
            current = value or {}
            if not current.get('planId'):
                self.batch_active = False
                info.configure(text='还没有购票批次。请在购票清单点“多票一次确认下单”。')
                for control in (read_button, confirm_button, continue_button, stop_button):
                    control.configure(state='disabled')
                return
            status=value.get('status');flag['stop']=status=='stopped'
            self.batch_active = status not in ('stopped', None)
            self.sync_batch_drafts(value.get('orders', []))
            summary=value.get('summary')
            text=f"【{value.get('message','')}】\n当前第{value.get('index')}单 / 共{value.get('total')}单 · 批次状态：{value.get('status')}\n"
            if summary:
                text+=f"官方确认单：{summary.get('date')} {summary.get('train')} {summary.get('stationA')} → {summary.get('stationB')}\n"+'\n'.join(f"  {p['name']}  {p['seat']} {p['ticketType']} 证件尾号{p['identityTail']}" for p in summary.get('passengers',[]))+f"\n官方应付总额 ¥{summary.get('totalCents',0)/100:.2f}\n"
            for order in value.get('orders',[]):text+='\n'+self.batch_order_line(order)+'\n'
            text+='\n支付永远由你本人在官方收银台完成；助手不操作支付。'
            info.configure(text=text)
            read_button.configure(state='normal' if status in ('ready','blocked','review') else 'disabled')
            confirm_button.configure(state='normal' if status=='review' else 'disabled')
            continue_button.configure(state='normal' if status in ('waiting_payment','blocked') else 'disabled')
            stop_button.configure(state='disabled' if status in ('stopped','submitting') else 'normal')
        flag={'stop':False}
        def poll():
            try:
                if not window.winfo_exists():return
            except Exception:return
            if flag['stop']:return
            self.api('/api/purchase/batch',callback=render,error=lambda msg:None)
            window.after(2000,poll)
        render(snapshot);poll()

    def start_order_assistant(self,item,parent_window=None):
        from desktop_ui import label,button
        parent = self._dialog_owner(parent_window or getattr(self, 'draft_window', None))
        active=getattr(self,'order_process',None)
        if active and active.poll() is None:messagebox.showinfo('助手已打开','请使用已经打开的下单助手窗口。',parent=parent);return
        batch_checker = getattr(self, 'has_active_batch', None)
        if (batch_checker() if callable(batch_checker) else bool(getattr(self, 'batch_active', False))):
            messagebox.showinfo('批次助手运行中','请先在“多票一次确认下单”窗口完成或停止当前批次，再打开单票下单助手。',parent=parent);return
        item=next((r for r in self.read_drafts() if r['id']==item['id']),None)
        if not item or item['state']!='draft':messagebox.showinfo('先核对未完成订单','这笔行程已尝试提交、已有订单或记录不存在，请到官网核对；不会自动重试。',parent=parent);return
        if item['route'].get('simulated') is not False or item['route'].get('type')!='train' or item['query'].get('mode')!='real':messagebox.showinfo('仅限真实铁路','演示方案不能进入真实下单助手。',parent=parent);return
        if not valid_departure(item['query']['date'],datetime.now(timezone(timedelta(hours=8))).date()):messagebox.showinfo('请重新查询','清单出发日期已过去或无效，请先点击“重查这条线路”选择有效日期。',parent=parent);return
        a,b=self.city_named(item['query']['from']),self.city_named(item['query']['to'])
        if not a or not b:messagebox.showinfo('请重新查询','购票清单中的交通城市无法解析。',parent=parent);return
        if not messagebox.askokcancel('启动可见的12306下单助手','请本人在官网登录，选择乘车人与席别。先读取官网确认单，再由你确认具体订单，助手才会点击提交。支付由你完成。\n\n官网页面结构尚需真实登录验收；页面或金额无法核实会停止。',parent=parent):return
        work=Path(str(Path.home() / '.dafeiyu-travel' / 'order-browser'));work.mkdir(parents=True,exist_ok=True)
        env=dict(os.environ,TEMP=str(work),TMP=str(work),PYTHONIOENCODING='utf-8',PYTHONDONTWRITEBYTECODE='1')
        try:
            process=subprocess.Popen([os.environ.get('TRAVEL_ORDER_PYTHON','python'),str(self.resource_root/'native/order_browser.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8',env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except OSError:messagebox.showinfo('启动失败','未找到既有Python/Playwright环境。',parent=parent);return
        self.order_process=process;self.order_review=None;self.order_item=item;self.order_busy=True
        session=uuid.uuid4().hex;self.order_session=session
        window=ctk.CTkToplevel(self);window.title('12306下单助手 · 实单流程待验收');window.geometry('800x530')
        self.order_window = window
        if not getattr(self, 'browser_window', False): window.transient(self)
        if hasattr(self, 'present_popup'): self.present_popup(window)
        info=label(window,'正在打开可见官方浏览器…',size=14,wraplength=740,justify='left');info.pack(fill='both',expand=True,padx=24,pady=20)
        self.order_info=info
        label(window,'1 官网登录并选乘车人  →  2 读取确认单  →  3 逐单确认提交  →  4 你本人支付',size=12,wraplength=740).pack(padx=24,pady=5)
        read_button=button(window,'读取官方确认单（尚不最终提交）',lambda:self.send_order_command('review'),width=300)
        read_button.configure(state='disabled');read_button.pack(pady=5);self.order_read_button=read_button
        submit=button(window,'确认具体订单后提交（不支付）',self.confirm_order_submit,primary=True,width=300);submit.configure(state='disabled');submit.pack(pady=5);self.order_submit_button=submit
        def close():
            if not messagebox.askyesno('关闭下单浏览器？','这会关闭本助手打开的浏览器。若已有待支付订单，请先自行完成或核对。',parent=window):return
            self.send_order_command('close');window.destroy()
        window.protocol('WM_DELETE_WINDOW',close)
        def deliver(value):self.order_event(value,session)
        def read():
            try:
                for line in process.stdout:
                    try:value=json.loads(line)
                    except ValueError:continue
                    self.events.put(('callback',(deliver,value)))
            finally:self.events.put(('callback',(deliver,dict(event='closed'))))
        threading.Thread(target=read,daemon=True).start()
        request=dict(query=item['query'],route=item['route'],url=rail_url(a,b,item['query']['date']))
        try:process.stdin.write(json.dumps(request,ensure_ascii=False)+'\n');process.stdin.flush()
        except OSError:info.configure(text='浏览器助手未能启动，请检查既有Python与Playwright环境。')

    def send_order_command(self,command):
        if command!='close' and getattr(self,'order_busy',False):return
        process=getattr(self,'order_process',None)
        if process and process.poll() is None:
            if command!='close':
                self.order_busy=True
                if command=='review':self.order_review=None
                self.order_submit_button.configure(state='disabled')
                if getattr(self,'order_read_button',None) and self.order_read_button.winfo_exists():self.order_read_button.configure(state='disabled')
            try:process.stdin.write(json.dumps(dict(command=command))+'\n');process.stdin.flush()
            except OSError:self.order_busy=False;self.status.set('下单助手已关闭，请核对官网订单。')
        else:
            self.order_review=None;self.order_busy=False
            self.status.set('下单助手已退出，请重新打开助手；已尝试提交的行程先核对官网订单。')

    def order_event(self,event,session=None):
        if session is not None and session!=getattr(self,'order_session',None):return
        self.order_busy=False
        kind=event.get('event')
        if kind=='submitted':
            try:self.update_order_state(self.order_item['id'],event['status'],event.get('orderId'))
            except (OSError,ValueError,KeyError):
                self.order_review=None;self.status.set('官网返回了提交结果，但本机保存失败。请核对官网订单，不能盲目重试。')
                if self.order_submit_button.winfo_exists():self.order_submit_button.configure(state='disabled')
                if getattr(self,'order_read_button',None) and self.order_read_button.winfo_exists():self.order_read_button.configure(state='disabled')
                if self.order_info.winfo_exists():self.order_info.configure(text='本机无法保存官网返回的结果。此前提交锁定仍保留，请在官网确认订单与付款状态。')
                return
        if not self.order_info.winfo_exists():return
        self.order_submit_button.configure(state='disabled')
        if getattr(self,'order_read_button',None) and self.order_read_button.winfo_exists():self.order_read_button.configure(state='disabled' if kind in ['closed','error','submitted'] else 'normal')
        if kind=='closed':
            self.order_review=None;self.status.set('下单助手已退出。已尝试提交的行程请先核对官网订单。')
            text=self.order_info.cget('text')
            if not text.startswith('助手已退出'):self.order_info.configure(text='助手已退出。\n\n'+text)
            return
        if kind=='review':
            self.order_review=event['summary'];summary=self.order_review
            self.order_info.configure(text=f"{summary['date']}  {summary['train']}\n{summary['stationA']} → {summary['stationB']}\n"+'\n'.join(f"{p['name']}  {p['seat']} {p['ticketType']} 证件尾号{p['identityTail']}" for p in summary['passengers'])+f"\n官网总额 ¥{summary['totalCents']/100:.2f}\n请核对以上具体订单，付款由你本人完成。")
            self.order_submit_button.configure(state='normal')
        else:
            self.order_review=None;self.order_info.configure(text=event.get('message','请查看官方浏览器。')+('\n官网订单号：'+event['orderId'] if event.get('orderId') else ''))

    def confirm_order_submit(self):
        if not self.order_review or getattr(self,'order_busy',False):return
        parent = self._dialog_owner(getattr(self, 'order_window', None))
        summary=self.order_review
        if not messagebox.askyesno('确认提交这一笔订单？',f"{summary['date']} {summary['train']} {summary['stationA']} → {summary['stationB']}\n"+'、'.join(f"{p['name']} {p['seat']} {p['ticketType']} 证件尾号{p['identityTail']}" for p in summary['passengers'])+f"\n官网总额 ¥{summary['totalCents']/100:.2f}\n确认后自动提交未支付订单，支付仍由你完成。",parent=parent):return
        try:self.update_order_state(self.order_item['id'],'submission_attempted')
        except (OSError,ValueError):messagebox.showinfo('未提交','无法保存提交状态，为避免重复订单未发起提交。',parent=parent);return
        self.order_review=None;self.order_submit_button.configure(state='disabled');self.send_order_command('submit')
