# GA4 能力与数据质量门槛

**状态：** 设计冻结稿 — T11 只实现，不改门槛语义。

## 1. Unique ready 基础五项

全部满足才可宣称 `event_level_unique_capability=ready`：

1. 所需转化事件可查询  
2. dedupe key **name + value** 均可取得  
3. 可识别会话入口（session landing）  
4. 可归属到 date / channel / landing  
5. 次数与金额来自同一可证明事件集合  

## 2. 数据质量硬门槛（响应元数据）

| 检查 | 处理 |
| --- | --- |
| samplingMetadatas / 抽样 | 相关查询 → partial；不得 unique 完整 |
| dataLossFromOtherRow / `(other)` | 不得宣称完整 |
| dataTruncationReasons | partial |
| subjectToThresholding | 相关数据不得直接完整 |
| schemaRestrictionResponse / 缺自定义 dedupe 维 | 不得 unique_ready |
| 增维后事件集合变化 | 次数与金额必须可证明同源集合 |

`runReport` 行不是天然单事件。未接 BigQuery Export 时不得假装事件级全量。

## 3. 双能力维 → definition_date_status

见 Implementation Plan 兼容矩阵。原则：

- Unique 不可用 ≠ 否定 Event Count 完整性  
- 聚合完整 ≠ Unique 完整  
- `complete` = 该定义当日全部渠道/landing/分页/分片均评估通过  

## 4. Binding / 时区

同步前验证 Property ID、timezone、currency。  
`ga4_property_timezone != Site.timezone` → 不得将该日标为日期完整（除非冻结「禁重桶」模式并 UI 标明）。
