/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: unknown
}

/** 排查记录领用回算情景时留存的依据快照（提交后冻结，用于回查）。 */
export type BasisSnapshot = {
  模拟记录id: number
  模拟主题: string
  监测站点: string
  阈值条件: string
  模型类型: string
  输入参数: string
  命中地点: string
  目标时刻: string
  实际采用时段: { 开始: string; 结束: string }
  发布时间: string
  冻结说明?: string
}

export type AdoptHistoryItem = {
  模拟记录id: number
  命中地点: string
  目标时刻: string
}

/** 污染源排查记录：后端 enrich 后带依据有效性与确认资格派生字段。 */
export type PollutionRow = EntryRow & {
  目标点位: string
  目标时刻: string
  领用情景id?: number
  领用依据?: BasisSnapshot
  提交时依据快照?: BasisSnapshot
  领用历史?: AdoptHistoryItem[]
  依据状态: string
  可巡查: boolean
  可确认来源: boolean
  提示: string
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
