# open-weather-mcp

[English](README.md) | 简体中文

[更新日志](CHANGELOG.md) · [v0.2.1 发布说明（英文）](docs/releases/v0.2.1.md)

面向 AI 智能体的开源天气数据 MCP 服务器——实时天气、预报、历史气候数据，
以及建筑能耗模型真正需要的逐时气象变量。

任何需要天气数据的智能体都能用：暖通空调（HVAC）选型、负荷估算、
太阳能分析，或者只是判断"今天要不要穿外套"。

- **典型年下载**优先使用 Climate.OneBuilding，其次为 PVGIS，最后使用 ERA5 合成典型年。
- **其他天气数据**：[Open-Meteo](https://open-meteo.com)——免费接口仅限非商业用途，有调用限额，无需密钥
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
| `download_tmy_epw` | 按地点下载典型年文件，依次选择 OneBuilding 最近站点、PVGIS 坐标数据、ERA5 合成典型年 |
| `export_tmy_epw_weather` | **TMY 风格**典型年 EPW：从多年 ERA5 记录中按简化的 Sandia 风格 Finkelstein–Schafer 排序为每个日历月选出最典型的月份（不是 TMY3） |
| `get_climate_projection` | 降尺度 CMIP6 逐日数据（1950–2050），用于未来气候分析 |

`get_simulation_weather` 是建筑能耗模拟的主力工具：给出场地和日期范围，
它返回 EnergyPlus/OpenStudio 模型需要的逐时序列，并按你选定的基准温度
计算采暖/制冷度日数，方便快速核查 HVAC 负荷量级。

`export_epw_weather` 更进一步，直接生成行业标准的 **EPW** 文件——
8 行文件头 + 每行 35 个字段的逐时数据——数据来自明确指定 `models=era5` 的历史 ERA5
再分析。这样即使场地附近没有 TMY 气象站，智能体也能给模拟软件提供
可用的气象文件。（这是实际年份数据，不是 TMY 典型年；Open-Meteo
没有的字段使用 EPW 缺失值代码填充。）

### 下载典型年文件

调用 `download_tmy_epw`，指定文件名和地名或经纬度。

```json
{"location":"上海","output_path":"上海.epw","source":"auto"}
```

1. **onebuilding** 按球面距离从 [Climate.OneBuilding 区域目录](https://climate.onebuilding.org/sources/)
   中查找 100 公里内最近的 TMYx 站点。距离相同时优先选择结束年份最新的有日期版本。
   请结合海拔和地形判断站点代表性。
2. **pvgis** 在附近没有合适站点时，向
   [欧盟委员会 JRC PVGIS 5.3 API](https://joint-research-centre.ec.europa.eu/photovoltaic-geographical-information-system-pvgis/getting-started-pvgis/api-non-interactive-service_en)
   发送经纬度，获取该坐标的典型年 EPW。
3. **era5** 在 PVGIS 明确报告无覆盖时，使用最近十个完整年份的 ERA5 网格数据生成典型年，
   标注为合成备选，适用下方 Open-Meteo 条款。自定义年份仍可用 `export_tmy_epw_weather`。

指定上述任一来源即可关闭自动切换。网络故障、限流或文件异常会中止请求，可稍后重试或手动指定来源。
结果包含来源、链接、查询坐标、切换原因，站点文件另附站号、距离和资料时段。
地名由 Open-Meteo 解析。上述接口均无需密钥。

仅按需保存原始 EPW，保留文件内署名。项目不打包站点目录或气象文件。
[OneBuilding](https://climate.onebuilding.org/) 保留版权，未查到明确的再分发许可。
再分发前请向提供方确认，并查阅[欧盟委员会再利用声明](https://commission.europa.eu/legal-notice_en)及第三方数据条款。
项目 MIT 许可证适用于代码。合规计算应使用指定气象文件。

### ERA5 合成备选

`export_tmy_epw_weather` 则生成典型年：从多年 ERA5 记录（默认最近
十个完整年份）中，用简化的 Sandia 风格 Finkelstein–Schafer 排序对
逐日干球温度、露点、风速与全球太阳辐射指数评分——采用原始 Sandia
权重，全球太阳辐射占一半——为每个日历月选出最典型的月份，拼成一个
8760 小时的 EPW。这不是 TMY3：TMY3 将太阳辐射权重拆分给全球与直射
辐射（各 5/20），还要对得分最低的五个月份做均值/中位数接近度排序、
持续性检查和月份边界平滑；这些步骤本工具均未实现，不要把输出称为
TMY3。每个月选中的来源年份会出现在返回结果中，也会写进文件头。
这是 ERA5 网格数据，不是气象站 TMY；若当地法规指定了合规气象
文件，应优先使用指定文件。

## 历史和模拟逐时时间戳

逐时历史数据、历史模拟和预报模拟使用当地标准时间的小时起点（ISO 8601，00:00–23:00）。
摘要和完整结果均返回 `time_basis` 和 `utc_offset_seconds`，偏移量按请求起始年份固定。
ERA5 TMY 各来源年统一使用记录结束年的标准时差。直接从源码运行时，如系统缺少 IANA 时区库，请安装 `tzdata`。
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

两种 ERA5 导出均要求逐时时间戳连续、各列长度一致。空列、整列缺失、无效观测或缺少时次会在写入前终止导出。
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

三种 EPW 工具的 `output_path` 只接受文件名，例如 `berlin-2024.epw`，不再接受绝对路径或子目录。
服务器返回实际保存路径。**通过 MCP 导出典型年或超过 31 天的实际年份数据时，必须指定 `output_path`。**
不超过 31 天的实际年份区间可省略文件名，直接返回内容。超出天数限制的内联请求会在地理编码和下载之前被拒绝。
直接通过 Python 调用仍可返回完整 EPW 文本。

MCP 工具结果文本按 UTF-8 计量，上限为 256 KiB，包含文本内的 JSON 格式字符。
超限会返回工具错误，避免截断数据。可使用 `detail: "summary"`、缩短日期范围或将 EPW 保存到文件。

- 默认写入服务器上的 `~/weather`。可将环境变量 `OPEN_WEATHER_MCP_EXPORT_DIR` 设为无符号链接的私有绝对目录，
  设为空字符串即可禁用磁盘导出。默认无覆盖写入需要文件系统支持硬链接。
- 默认保留已有文件。仅在用户明确同意替换时传入 `"overwrite": true`，服务器不会再次弹窗确认。
- 实际年份导出可选完整历史年份或含首尾日期在内不超过一年的区间。历史模拟需同时提供起止日期，
  不可混用预报参数。地点名与完整经纬度二选一。未知参数会被拒绝。

## 安装

运行 `python -m pip install epw-weather-mcp` 安装，然后在 stdio 客户端中运行
`open-weather-mcp`。从 0.2.1 起，`epw-weather-mcp` 也会启动同一个服务。
0.2.1 发布到 PyPI 后，可运行 `uvx epw-weather-mcp@0.2.1`。

使用 0.2.0 时请显式指定命令名。

```bash
uvx --from epw-weather-mcp==0.2.0 open-weather-mcp
```

也可以直接从 GitHub 或本地源码安装。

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

### EnergyPlus 集成测试

将环境变量 `ENERGYPLUS_EXE` 设为解压后的
[EnergyPlus 25.2.0](https://github.com/NatLabRockies/EnergyPlus/releases/tag/v25.2.0)
可执行文件的完整路径，然后运行 `python3 -m pytest -q tests/test_energyplus.py`。
未设置该变量时跳过这三项测试。Ubuntu 的 Python 3.12 CI 会下载官方 Linux 发行包并校验 SHA-256。

测试使用模拟的存档响应，无需调用天气 API。两种导出工具将 EPW 写入临时目录，
然后由 EnergyPlus 逐小时读取平年、闰年和典型年文件，核对日期、小时、干球温度和水平面红外辐射，
涵盖 2 月 29 日和每天的第 24 小时。测试范围仅限气象文件读取，未验证建筑负荷或天气代表性。

## 许可证

项目代码采用 [MIT 许可证](LICENSE)。分发代码副本或其中的重要部分时，请保留版权和许可声明。

本服务调用 Open-Meteo 的**免费接口，仅限非商业用途，且有调用限额**。
部署前请查看[使用条款](https://open-meteo.com/en/terms)。
商业调用需要[商业方案](https://open-meteo.com/en/pricing)，并接入客户专用接口和 API 密钥。本版本尚未支持该配置。

[Open-Meteo 接口数据](https://open-meteo.com/en/licence)采用
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 许可，允许按署名要求进行商业再利用。
展示数据时，请在旁边附上 [Open-Meteo](https://open-meteo.com/) 链接。
分享时请保留来源署名、许可链接和修改说明，并注明后续修改。所有工具均返回
`attribution`，两种 ERA5 导出文件也将其写入 `COMMENTS 2`。
摘要会聚合数值，EPW 转换会调整单位和时间戳，典型年文件会组合不同月份的数据。

- 历史数据和 EPW 使用 [ECMWF ERA5](https://doi.org/10.24381/cds.adbb2d47)，
  基于哥白尼气候变化服务（Copernicus Climate Change Service）提供的信息生成。
- 地名数据由 [Open-Meteo 地理编码接口](https://open-meteo.com/en/docs/geocoding-api)
  提供，来源为 [GeoNames](https://www.geonames.org/)。
- 使用气候预估数据时，请注明 [CMIP6](https://pcmdi.llnl.gov/CMIP6/TermsOfUse)
  和 [Open-Meteo](https://open-meteo.com/en/docs/climate-api)，并根据返回的
  `models` 字段引用所用模型。
