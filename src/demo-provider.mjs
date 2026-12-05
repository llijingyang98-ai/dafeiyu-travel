// All timetables, prices and comfort scores are fictional. No external requests.
export const fixtures = [
{id:'a',city:'广州',type:'flight',name:'直飞 · 经济舱',code:'演示航班 A01',fare:460,fee:130,access:58,minutes:255,comfort:76,dep:'09:30',main:85,buffer:75,first:50,last:45,stationA:'美兰机场',stationB:'白云机场',seat:'经济舱 · 含演示税费',transfer:'主交通直达'},
{id:'b',city:'广州',type:'flight',name:'直飞 · 舒适舱',code:'演示航班 A02',fare:830,fee:130,access:58,minutes:255,comfort:96,dep:'11:00',main:85,buffer:75,first:50,last:45,stationA:'美兰机场',stationB:'白云机场',seat:'舒适舱 · 行李额 20kg（模拟）',transfer:'主交通直达'},
{id:'c',city:'广州',type:'train',name:'普速列车 · 硬卧',code:'演示列车 T01',fare:310,fee:0,access:34,minutes:825,comfort:67,dep:'16:00',main:720,buffer:40,first:30,last:35,stationA:'海口站',stationB:'广州站',seat:'硬卧 · 轮渡时段计入耗时',transfer:'主交通直达'},
{id:'d',city:'广州',type:'train',name:'普速列车 · 硬座',code:'演示列车 T02',fare:155,fee:0,access:34,minutes:825,comfort:30,dep:'17:00',main:720,buffer:40,first:30,last:35,stationA:'海口站',stationB:'广州站',seat:'硬座 · 长时间乘坐',transfer:'主交通直达'},
{id:'e',city:'上海',type:'flight',name:'直飞 · 经济舱',code:'演示航班 A03',fare:720,fee:150,access:74,minutes:365,comfort:78,dep:'09:30',main:180,buffer:80,first:50,last:55,stationA:'美兰机场',stationB:'浦东机场',seat:'经济舱 · 含演示税费',transfer:'主交通直达'},
{id:'f',city:'上海',type:'flight',name:'直飞 · 舒适舱',code:'演示航班 A04',fare:1180,fee:150,access:74,minutes:365,comfort:96,dep:'11:00',main:180,buffer:80,first:50,last:55,stationA:'美兰机场',stationB:'浦东机场',seat:'舒适舱 · 行李额 20kg（模拟）',transfer:'主交通直达'},
{id:'g',city:'上海',type:'train',name:'普速列车 · 软卧',code:'演示列车 T03',fare:780,fee:0,access:42,minutes:1840,comfort:83,dep:'12:30',main:1710,buffer:50,first:30,last:50,stationA:'海口站',stationB:'上海南站',seat:'软卧 · 跨日行程',transfer:'主交通直达'},
{id:'h',city:'上海',type:'train',name:'普速列车 · 硬卧',code:'演示列车 T04',fare:480,fee:0,access:42,minutes:1840,comfort:62,dep:'12:30',main:1710,buffer:50,first:30,last:50,stationA:'海口站',stationB:'上海南站',seat:'硬卧 · 跨日行程',transfer:'主交通直达'}];
export const demoProvider = {
 id: 'demo-v1',
 search(query) {
  if (![query.from, query.to].includes('海口') || ![query.from, query.to].every(c => ['海口', '广州', '上海'].includes(c))) return [];
  const city = query.from === '海口' ? query.to : query.from;
  return fixtures.filter(r => r.city === city).map(r => query.from === '海口' ? {...r} : {...r, stationA:r.stationB,stationB:r.stationA,first:r.last,last:r.first});
 }
};
