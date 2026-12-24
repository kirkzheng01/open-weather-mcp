# open-weather-mcp

[English](README.md) | 简体中文

[更新日志](CHANGELOG.md) · [v0.2.0 发布说明草稿（英文）](docs/releases/v0.2.0.md)

面向 AI 智能体的开源天气数据 MCP 服务器——实时天气、预报、历史气候数据，
以及建筑能耗模型真正需要的逐时气象变量。

任何需要天气数据的智能体都能用：暖通空调（HVAC）选型、负荷估算、
太阳能分析，或者只是判断"今天要不要穿外套"。

- **数据源**：[Open-Meteo](https://open-meteo.com)——免费接口仅限非商业用途，有调用限额，无需密钥
  （预报、1940 年起的 ERA5 再分析存档、CMIP6 气候预测）。
- **运行环境**：Python 3.10+，stdio 传输。Windows 安装时自动包含 `tzdata`。
- **自然语言地点**：可传地名（`"San Jose, California"`、`"Shanghai"`、
  `"上海"`），也可为模拟场地传精确经纬度。
- **单位**：`get_current_weather` 与 `get_forecast` 支持
  `units: "imperial"`（°F、mph、inch），默认公制；建筑模拟相关工具
  始终使用 SI 单位。
- **默认省 token**：`get_forecast`、`get_historical_weather`、
  `get_simulation_weather` 与 `get_climate_projection` 默认返回紧凑聚合
  （`detail: "summary"`，按天、长区间按月），而非原始逐时数组；
  需要原始序列时传 `detail: "full"`。

## 工具

| 工具 | 返回内容 |
|---|---|
| `geocode_location` | 地名 → 经纬度、国家、时区 |
| `get_current_weather` | 气温、相对湿度、风、气压、降水、云量 |
| `get_forecast` | 1–16 天逐时 + 逐日预报，含太阳辐射 |
| `get_historical_weather` | 指定日期范围的 ERA5 再分析数据（逐日或逐时） |
| `get_simulation_weather` | 逐时干球温度、相对湿度、露点、风速风向、气压、总/直射/散射太阳辐射、降水、云量 + 采暖/制冷度日数 |
| `export_epw_weather` | 可直接加载的 **EPW** 文件（平年 8760 小时，闰年 8784 小时），适用于 EnergyPlus / OpenStudio / DesignBuilder |
| `export_tmy_epw_weather` | 使用简化的加权 Finkelstein–Schafer 评分，从多年 ERA5 数据中逐月选取并拼接典型年 EPW |
| `get_climate_projection` | 降尺度 CMIP6 逐日数据（1950–2050），用于未来气候分析 |

`get_simulation_weather` 是建筑能耗模拟的主力工具：给出场地和日期范围，
它返回 EnergyPlus/OpenStudio 模型需要的逐时序列，并按你选定的基准温度
计算采暖/制冷度日数，方便快速核查 HVAC 负荷量级。

`export_epw_weather` 将实际年份的 ERA5 再分析数据（`models=era5`）写入 **EPW** 文件，包含 8 行文件头，每小时一行、每行 35 个字段。

`export_tmy_epw_weather` 默认使用最近十个完整年份的 ERA5 网格数据，拼成 **8,760 小时的典型年**。
工具按日历月汇总合格年份的逐日数据，用简化的加权 Finkelstein–Schafer 评分比较各候选月与总体的分布。
总权重为 24，水平面总太阳辐射日总量占 12，干球温度、露点和风速各占 4。
每月选取得分最低的年份，精确同分时选较早的年份。返回结果和文件头均记录各月来源年份。

此方法省略了 TMY3 的天气持续性筛选，拼接时也未平滑月份交界处的数据，跨月时可能出现突变。
合规计算应使用主管部门指定的气象文件。

两种 EPW 的**水平面红外辐射**（第 13 个字段）均为晴空估算值，依据干球温度、露点和
[Clark 与 Allen 的晴空发射率公式](https://bigladdersoftware.com/epx/docs/24-1/engineering-reference/climate-calculations.html)
计算。公式未做云量修正，多云时可能低估向下红外辐射。任一温度缺失时写入 EPW 缺失码 `9999`。

## 历史和模拟逐时时间戳

逐时历史数据、历史模拟和预报模拟使用当地标准时间的小时起点（ISO 8601，00:00–23:00）。
摘要和完整结果均返回 `time_basis` 和 `utc_offset_seconds`，偏移量按请求起始年份固定。
TMY 各来源年统一使用记录结束年的标准时差。直接从源码运行时，如系统缺少 IANA 时区库，请安装 `tzdata`。
例如温哥华以 2027 年为记录结束年时，早期月份也按 UTC−7 处理。实际年份导出采用起始年。
返回结果和 EPW 注释均记录时区、偏移量、策略和年份。

- `iana_monthly_standard_mode` 取每月标准偏移的众数，保留各地历史规则。
- `morocco_annual_2026c` 适用于 2018 年起的 Africa/Casablanca 和 Africa/El_Aaiun。
  依据 IANA 2026c 的全年主要标准偏移，2018 年取 UTC+0，2019–2026 年取 UTC+1，
  2027 年起取 UTC+0。斋月临时调整和数据库的夏令时标记方式不影响结果。更早年份沿用历史规则。

16 天模拟预报按小时补取末尾时段。非整小时时区若超出上游日期限制，会尝试滚动预报。
仍不可用的观测保留为空值，并按变量计入 `missing_hours`。
气温和风为整点读数，降水和辐射对应随后一小时，上游午夜的累计降水计入前一天 23:00。
EPW 仍使用小时终点（1–24）。

完整结果的缺失时次保留为空值。摘要仅统计有效观测，缺测时按变量标明 `missing` 数量。
降水合计仅覆盖有观测的时段。风向取圆周平均值，方向相互抵消时返回空值。

## 气象数据检查

两种 EPW 导出均要求逐时时间戳连续、各列长度一致。空列、整列缺失、无效观测或缺少时次会在写入前终止导出。
零星缺测使用 EPW 缺失码，可查看 `quality.status` 和 `quality.missing_values`。
TMY 候选月的四项评分变量必须每天完整，每月至少有两个合格年份，且各年站点信息和标准时差一致。
度日数仅使用有效气温，使用前请对比 `temperature_coverage.valid_hours` 和 `expected_hours`。

## 中文地名与文件名

含汉字的地名默认用 `zh` 搜索，其他地名默认用 `en`。可在 `geocode_location`
中指定 `language`。支持 `上海`、`上海市`、`中国上海` 和 `上海，中国`
等写法。中文城市名优先查询去掉“市”的简称，查无结果时可再试带“市”的名称。
自动定位采用首个匹配项。同名地点建议先用 `geocode_location` 核对，再传入经纬度。

示例脚本生成的默认文件名会保留汉字，例如 `上海-2024.epw` 和 `深圳-tmy.epw`。
通过 MCP 保存文件时仍需指定 `output_path`。

## EPW 导出设置

两种导出工具的 `output_path` 只接受文件名，例如 `berlin-2024.epw`，不再接受绝对路径或子目录。
服务器返回实际保存路径，省略该参数则直接返回文件内容。

- 默认写入服务器上的 `~/weather`。可将环境变量 `OPEN_WEATHER_MCP_EXPORT_DIR` 设为无符号链接的私有绝对目录，
  设为空字符串即可禁用磁盘导出。默认无覆盖写入需要文件系统支持硬链接。
- 默认保留已有文件。仅在用户明确同意替换时传入 `"overwrite": true`，服务器不会再次弹窗确认。
- 实际年份导出可选完整历史年份或含首尾日期在内不超过一年的区间。历史模拟需同时提供起止日期，
  不可混用预报参数。地点名与完整经纬度二选一。未知参数会被拒绝。

## 安装

```bash
pip install git+https://github.com/kirkzheng01/open-weather-mcp.git
# 或从克隆的仓库安装：
pip install .
```

也可以不安装直接运行：

```bash
PYTHONPATH=src python3 -m open_weather_mcp
```

## 在 MCP 客户端中使用

Claude Code：

```bash
claude mcp add open-weather -- open-weather-mcp
```

Claude Desktop / Cursor / 其他 stdio 客户端：

```json
{
  "mcpServers": {
    "open-weather": {
      "command": "open-weather-mcp"
    }
  }
}
```

然后就可以这样问你的智能体：

- "上海现在天气怎么样？"
- "获取 2025 年 7 月亚利桑那州凤凰城的逐时模拟气象数据，
  并告诉我制冷度日数。"
- "比较过去五年芝加哥和西雅图 1 月的采暖度日数。"
- "为南京导出 2024 年的 EPW 文件，用于 EnergyPlus 模拟。"

## MCP 会话与错误恢复

stdio 每行接收一条 UTF-8 JSON-RPC 消息，含换行符上限为 1 MiB。
支持 `2025-11-25`、`2025-06-18` 和 `2024-11-05`。其他版本会收到
`2025-11-25` 作为协商建议。客户端完成 `initialize` 并发送
`notifications/initialized` 后即可列出或调用工具。随时可以发送 ping。
格式错误会收到 JSON-RPC 错误，会话继续运行。工具执行失败通过 `isError` 返回。

每个连接最多同时接受 8 个未完成的工具调用，串行执行。ping 和工具列表可以先返回。
在调用参数中提供 `_meta.progressToken` 可接收 TMY 进度。
发送带 `params.requestId` 的 `notifications/cancelled` 可取消排队或运行中的调用。
取消为协作式，可能需要等待当前 HTTP 读取结束，已经发布的文件不会回滚。

超时、连接重置或 HTTP 502/503/504 时，单次 GET 最多重试一次。
HTTP 429 返回限流提示，不自动重试。错误消息尽量保留限长的 Open-Meteo 原因。
文件写入不会自动重试。

## 示例

- [`examples/epw-quickstart.md`](examples/epw-quickstart.md)（英文）——
  为任意场地生成 EPW 并在 EnergyPlus / OpenStudio / DesignBuilder 中
  加载，包括实际年份与 TMY 的区别说明。
- [`examples/export_epw.py`](examples/export_epw.py)——同样的导出功能
  写成普通脚本，无需 MCP 客户端。
- [`examples/export_tmy.py`](examples/export_tmy.py)——TMY 典型年 EPW
  导出脚本，会打印每个月选中的来源年份。

## 开发

```bash
python3 -m pytest tests/
```

## 许可证

项目代码采用 [MIT 许可证](LICENSE)。分发代码副本或其中的重要部分时，请保留版权和许可声明。

本服务调用 Open-Meteo 的**免费接口，仅限非商业用途，且有调用限额**。
部署前请查看[使用条款](https://open-meteo.com/en/terms)。
商业调用需要[商业方案](https://open-meteo.com/en/pricing)，并接入客户专用接口和 API 密钥。本版本尚未支持该配置。

[Open-Meteo 接口数据](https://open-meteo.com/en/licence)采用
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 许可，允许按署名要求进行商业再利用。
展示数据时，请在旁边附上 [Open-Meteo](https://open-meteo.com/) 链接。
分享时请保留来源署名、许可链接和修改说明，并注明后续修改。所有工具均返回
`attribution`，两种 EPW 文件也将其写入 `COMMENTS 2`。
摘要会聚合数值，EPW 转换会调整单位和时间戳，典型年文件会组合不同月份的数据。

- 历史数据和 EPW 使用 [ECMWF ERA5](https://doi.org/10.24381/cds.adbb2d47)，
  基于哥白尼气候变化服务（Copernicus Climate Change Service）提供的信息生成。
- 地名数据由 [Open-Meteo 地理编码接口](https://open-meteo.com/en/docs/geocoding-api)
  提供，来源为 [GeoNames](https://www.geonames.org/)。
- 使用气候预估数据时，请注明 [CMIP6](https://pcmdi.llnl.gov/CMIP6/TermsOfUse)
  和 [Open-Meteo](https://open-meteo.com/en/docs/climate-api)，并根据返回的
  `models` 字段引用所用模型。
