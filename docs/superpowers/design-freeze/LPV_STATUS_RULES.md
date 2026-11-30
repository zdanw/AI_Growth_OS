# LPV 日/窗口状态与 Rankable 规则

**状态：** 设计冻结稿

## 1. 页面日状态

| 条件 | `landing_page_realized_value_status` |
| --- | --- |
| 所有适用定义 complete，来源完整，归属可信，币种一致 | known |
| 任一适用定义 partial | partial |
| 任一必要定义 failed | **failed** |
| 缺适用定义的 `definition_date_status` | partial；不可判定适用性 → unknown |
| 定义未生效 | 不计入缺失 |
| 全部适用 complete 且无正向贡献 | known + 0 |
| currency_mismatch | partial（不得进主榜） |

适用性：按**该日钉住的 config_version** 判断，不用当前 config 回写历史。

## 2. 窗口状态（28/90）

先算窗口内各日状态，再汇总：

| 日状态集合 | 窗口状态 |
| --- | --- |
| 全 known | known（金额求和） |
| 任一 failed | **failed** |
| 无 failed，有 partial | **partial** |
| 无 failed/partial，有 unknown/缺评估日 | 至少 **partial**；边界不可判定 → unknown |
| head stale | 拒绝作默认完整主榜 |

定义仅窗口中段生效：未生效日不计入缺失。

## 3. Rankable

- 日：`gsc_page complete ∧ ga4_landing_event complete`（当日 binding）。  
- 未绑定 GA4 → GA4 不得 complete → 日不可 rankable。  
- 无启用 ConversionDefinition：来源日仍可 rankable；LPV **不得** known+0 冒充「无转化=完整零价值」。  
- 默认主榜行：`is_rankable` ∧ LPV status=known ∧ head 非 stale。
