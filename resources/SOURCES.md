# 城市目录来源

本目录为交通查询参考快照，不代表所有地点都有列车、机场或可订票额。开源行政与机场资料可能滞后；实际班次、车站、机场与供给由来源查询结果决定。

- 铁路站名与城市分组：12306官方公开站名字典；抓取时有3407条记录。
- 行政城市与县级市：modood/Administrative-divisions-of-China，使用pc-code.json、pca-code.json，WTFPL 2。
- 城市拼音与机场参考码：Timeon1/TMC_Dataset，使用citys-cn-code.json，MIT。

许可证原文在resources/licenses。原始下载留在D盘travel-data，resources/cities.json为编译后的应用小型数据资产。

城市与机场代码只作参考，不把目录中没有记录解释成现实中没有机场；无法核实的代码、拼音路径不随意猜测。

更新：`python tools/build-cities.py --refresh`，仅显式执行时联网，不添加定时任务；失败时不覆盖当前应用目录。更新后需重启本地服务以加载新版本。

上游链接与本次输入校验值：

- https://kyfw.12306.cn/otn/resources/js/framework/station_name.js
  SHA-256: b23aab2792d1c5646b20aa5117a5088dbe5124453b950ddd4eecdb4b24fc17be

- https://raw.githubusercontent.com/modood/Administrative-divisions-of-China/master/dist/pc-code.json
  SHA-256: 809d72fa8f1eca68a6843618ab95a6819f6f42a37ee2d97c573fc5c26d9ad9bd

- https://raw.githubusercontent.com/modood/Administrative-divisions-of-China/master/dist/pca-code.json
  SHA-256: 83b7536f853ad16beb4d37b92890a3fd7bb9d33d4f37e7c8885fb948749a9bc4

- https://raw.githubusercontent.com/Timeon1/TMC_Dataset/master/citys-cn-code.json
  SHA-256: 221d0e8070c9420f063458a88986358cae5b5973a6e4c1bbba559234f2a06b31

2026-11-15：新增 resources/regions.json，复用上述已缓存的 pca-code.json 省/地级/县区三级数据（未重新联网下载），用于桌面地区面板。行政地区列表与交通目录分开：未收录交通地点的县区显示未覆盖，不自动替换为上级市。
