# iduo 审批中心 6 菜单业务逻辑与接口清单

> 源码：`D:\others.projects\iduo\iduo-form-web`
> 路由入口：`src/approvalCenterAdmin/router.js`（`bpmPages` 被 `src/router/pages.js` 合并进 `/layout/:appId` 子路由）
> 组件目录：`src/components/bpm/`
> API 层：`src/api/engine.js`、`src/api/processCenter.js`、`src/api/iform.js`、`src/api/url.js`

---

## 0. 总体结构

审批中心父级菜单（`_SPZX`）下有 6 个子菜单，URL 统一形如：

```
/layout/{appId}/BPM/Inbox?pn=Process230525160030,Process240711104919,Process_S003_230411140601
```

- `{appId}`：微应用真实 ID（路由参数 `$route.params.appId`）
- `pn`：query 参数，**逗号分隔的流程定义 ID 列表**（defIds），来自菜单 URL，6 个页面全部读取它做范围过滤

| 菜单 | 路径 | 组件 |
|---|---|---|
| 我的待办 | `BPM/Inbox` | `src/components/bpm/Inbox.vue` |
| 抄送我的 | `BPM/Notify` | `src/components/bpm/Notify.vue` |
| 我的申请 | `BPM/Apply` | `src/components/bpm/Apply.vue` |
| 我的已办 | `BPM/Complete` | `src/components/bpm/Complete.vue` |
| 我的草稿 | `Extend/MyDraft`（兼容 `BPM/MyDraft`） | `src/components/bpm/MyDraft.vue` |
| 流程监控 | `BPM/IncidentView` | `src/components/bpm/IncidentView.vue` |

### 0.1 双数据源开关（重要）

每个列表页都判断 `window.projectConfig.processCenter`（运行时注入的全局配置）：

- `processCenter = true` → 走 **`src/api/processCenter.js`**（新接口，前缀 `/api/ProcessCenter/*`，host 为 `{gateway}/engine`）
- `processCenter = false` → 走 **`src/api/engine.js` 的 InstanceTask 系列**（旧接口，前缀 `/api/InstanceTask/*`、`/api/ProcessManager/*`，host 为当前站点）

两种模式接口一一对应，返回结构统一为 `{ code: 1, data: [...], count }`。

### 0.2 通用搜索参数 dataSearch（除草稿外基本一致）

POST body（application/json）：

```jsonc
{
  "keyWord": "",          // 关键字
  "PageIndex": 1,         // 页码
  "PageSize": 10,         // 每页条数
  "SortField": "StartTime", // 排序字段（列头点击后取首字母大写，如 startTime→StartTime）
  "SortType": "descending", // 排序方向 ascending|descending
  "TotalCount": 0,
  "advancedSearch": false,  // 是否展开高级搜索
  "initiatorName": "",      // 申请人（高级搜索）
  "processName": "",        // 流程名称
  "summary": "",            // 摘要
  "stepName": "",           // 步骤名称
  "startTime": "",          // 开始日期 yyyy-MM-dd（日期区间）
  "endTime": "",            // 结束日期 yyyy-MM-dd
  "instanceStatus": [],     // 状态多选 [1激活,2完成,4取消,7停滞]
  "bizKey": "",             // 业务单号（仅流程监控）
  "assigneeName": "",       // 处理人名称（仅流程监控）
  "selectTime": "2025",     // 年份（启用分表时）
  "quarterData": 1,         // 季度 1~4（启用分表时）
  "shardingRuleDate": "2025-01-01" // 分表日期=所选季度的第一天（启用分表时，由 getQuarter 计算）
}
```

> 搜索条件可通过远端审批中心配置 `searchCondition` 覆盖（见 §8）。

### 0.3 通用身份参数（6 页面一致）

| 参数 | 值 | 来源 |
|---|---|---|
| `userId` | `store.getters.userInfo.UserAccount` | 当前登录人账号（Iduo/hx 用 UserAccount） |
| `defIds` | `$route.query.pn` | 菜单 URL 的 `pn`（逗号分隔流程定义 ID） |
| `appId` | `$route.params.appId` | 路由 `/layout/:appId` |
| `menuId` | `store.getters.incidentViewMenu?.id` | 仅流程监控用（审批中心流程监控菜单项 ID） |
| `shardingRuleDate` | `getQuarter` 计算值 | 按 `selectTime` 年份 + `quarterData` 季度推出的季首日 |

### 0.4 通用行数据字段（列表 data 数组元素）

```jsonc
{
  "id": "任务ID(taskId)",           // Inbox/Notify/Complete/MyDraft 主键
  "taskId": "任务ID",               // Apply/IncidentView 主键
  "activeTaskId": "当前激活任务ID",  // Apply/IncidentView 跳转用（优先）
  "instanceId": "流程实例ID",
  "processDefId": "流程定义ID",
  "processName": "流程名称",
  "summary": "摘要",
  "stepName": "步骤名称",
  "initiatorName": "申请人",
  "startTime": "开始/抄送时间",       // Inbox/Notify/Complete
  "applyDateTime": "申请日期",        // Apply/IncidentView
  "endTime": "完成时间",              // Complete
  "status": "任务状态", "instanceStatus": "实例状态", "subStatus": "子状态",
  "bizKey": "业务单号",
  "formUrl": "第三方表单地址",         // source!=='iduo' 时打开
  "source": "iduo | 第三方标识",       // iduo 走站内 iTask；其他 window.open(formUrl)
  "progress": "当前进度"
}
```

### 0.5 状态语义（`src/utils/help.js getStatus(row, type)`）

`type`：2=待办(Inbox)、3=申请/监控(Apply、IncidentView)、4=已办(Complete)

- 激活/处理中（`status==1` 或 `instanceStatus==1`）：
  - `subStatus==3` → 已超时；`==2` → 被退回；`==100/103` → 加签中；`==31` → 已退回；`==101` → 加签任务；其他 → 处理中
- 完成（`instanceStatus==2/3` 或 `status==3`）：`subStatus==102` → 加签完成；`==31` → 已退回；其他 → 已完成
- `instanceStatus==7 || 4` → 已终止；`==9` → 停滞
- 抄送（Notify 用 `subStatus`）：`41`=未读，`42`=已读，`0`=已读，其他=未知

---

## 1. 我的待办（BPM/Inbox）

**组件**：`src/components/bpm/Inbox.vue`

### 功能与接口

| 功能 | 接口（processCenter=true） | 接口（processCenter=false） | 方法/参数 |
|---|---|---|---|
| 查询待办列表 | POST `{gateway}/engine/api/ProcessCenter/GetAgent` | POST `/api/InstanceTask/GetAgent` | query: `userId, defIds`；body: `dataSearch` |
| 批量审批 | POST `{gateway}/form/api/FormHandler/BatchApproval`（无论开关都走 form） | 同左 | body: `{ taskIds, userId, msg, signStatusCode }`，`signStatusCode` = `Approve`(同意) / `Return`(拒绝) |
| 指派任务 | POST `/api/InstanceTask/AssignTask` | 同左 | body: `{ toUser: 被指派者UserAccount, toUserName, comment: 指派原因, taskIds: [] }`（仅选中 source==='iduo' 的行） |
| 打开任务 | 站内跳转 `/layout/{appId}/iTask/{id}?q={JSON序列化dataSearch}`；第三方 `window.open(formUrl)` | 同左 | 点击流程名/处理按钮 |
| 查看进度 | 跳转 `/layout/{appId}/bpm/Monitor?process={processName}&incident={instanceId}` | 同左 | 仅 `source==='iduo'` 显示 |
| 导出数据 | 前端 XLSX 生成（`src/components/bpm/utils/export.js`），不调接口 | 同左 | 仅导出当前页 `dataResult.tableData` |
| 待办角标 | GET `/api/ProcessCenter/GetInstanceTaskCount?userId=&defIds=` | GET `/api/InstanceTask/GetInstanceTaskCount?userId=&defIds=` | 菜单徽标（MenuBadgeItem） |

### 说明
- 列表字段/操作按钮由远端配置 `approvalCenterSettings.agent` 控制（toolbar: refresh/assignTask/batchApproval/exportData；actionBtn: handle 处理、progress 进度）。
- 批量审批只对勾选 `source==='iduo'` 的待办生效；`code===1` 成功，若 message 含"不允许批量提交"也按成功提示。
- 打开任务后任务详情由 ITaskRender 处理（见 §7）。

---

## 2. 抄送我的（BPM/Notify）

**组件**：`src/components/bpm/Notify.vue`

### 功能与接口

| 功能 | 接口（processCenter=true） | 接口（processCenter=false） | 方法/参数 |
|---|---|---|---|
| 查询抄送列表 | POST `{gateway}/engine/api/ProcessCenter/GetNotifyByUserIdAndProcessName` | POST `/api/InstanceTask/GetNotifyTasks` | query: `userId, defIds`；body: `dataSearch` |
| 抄送已读 | POST `/api/InstanceTask/ReadNotifyTask` | 同左 | query: `userId, taskId`（点击行进入时调用，行 id） |
| 打开任务 | 站内 `/layout/{appId}/iTask/{id}`；第三方 `window.open(row.formUrl)` | 同左 | 点击流程名 |
| 查看进度 | `/layout/{appId}/bpm/Monitor?process=&incident=` | 同左 | 仅 iduo |
| 导出数据 | 前端 XLSX | 同左 | 仅当前页 |
| 抄送角标 | GET `/api/ProcessCenter/GetNotifyTaskCount?userId=&defIds=` | GET `/api/InstanceTask/GetNotifyTaskCount?userId=&defIds=` | 未读数量（getNotifyTaskCount） |

### 说明
- 状态列显示 `subStatus`：41=未读、42/0=已读。
- 行数据结构里 `id` 即 taskId。
- 无批量操作；工具栏只有刷新/导出。

---

## 3. 我的申请（BPM/Apply）

**组件**：`src/components/bpm/Apply.vue`

### 功能与接口

| 功能 | 接口（processCenter=true） | 接口（processCenter=false） | 方法/参数 |
|---|---|---|---|
| 查询申请列表 | POST `{gateway}/engine/api/ProcessCenter/GetApplyTasks` | POST `/api/InstanceTask/GetApplyTasks` | query: `userId, defIds, menuId`（可选）；body: `dataSearch`（含 shardingRuleDate 可选） |
| 终止流程 | GET `/api/ProcessManager/AbortIncidentByInstanceId` | 同左 | query: `InstarnceId`（注意大写 I！instanceId 逗号分隔可批量）、`note`（终止原因）；仅 `instanceStatus==='1'` 的行可取 instanceId |
| 重新发起流程 | 无接口，前端跳转 | 同左 | 跳 `/layout/{appId}{row.formUrl}/{processDefId}?bizTaskId={taskId}`，仅单选、仅 iduo |
| 撤回 | POST `/api/InstanceTask/withdrawTask` | 同左 | body: `{ taskId: row.id, userId: user.UserId（注意是 UserId 不是 UserAccount）, comments }`；code 1 成功、9 失败提示 |
| 打开任务 | 站内 `/layout/{appId}/iTask/{activeTaskId||taskId}?shardingRuleDate={yyyy-MM-dd}`；第三方 `window.open(formUrl)` | 同左 | 点击流程名 |
| 查看进度 | `/layout/{appId}/bpm/Monitor?...&shardingRuleDate=` | 同左 | 仅 iduo |
| 评价 | 配置 `actionBtn.scoring.baseUrl` 存在则新窗口打开 `{baseUrl}?instanceId=&appId=`；否则弹 CommentDialog 评论（本地接口 addComment/comments） | 同左 | 仅已完成且（配置 onlyIduo 时）iduo 行 |
| 导出数据 | 前端 XLSX | 同左 | 仅当前页 |
| 申请角标 | GET `/api/ProcessCenter/GetApplyByUserIdAndProcessNameCount?userId=&defIds=` | POST `/api/Instancetask/GetApplyTaskCount?userId=&defIds=` | 进行中数量 |

### 说明
- `menuId` 在 engine.GetMyApply 中拼到 URL（`&menuId=`）；processCenter 模式用 `params.menuId`。
- 启用分表时（`monitoring.enableShardingRuleDate`），`dataSearch.shardingRuleDate = getQuarter`，打开任务/进度都要带 `shardingRuleDate`。
- 工具栏：refresh / processStop(流程终止) / restartProcess(重新发起) / exportData。

---

## 4. 我的已办（BPM/Complete）

**组件**：`src/components/bpm/Complete.vue`

### 功能与接口

| 功能 | 接口（processCenter=true） | 接口（processCenter=false） | 方法/参数 |
|---|---|---|---|
| 查询已办列表 | POST `{gateway}/engine/api/ProcessCenter/GetCompleteTasks` | POST `/api/InstanceTask/GetCompleteTasks` | query: `userId, defIds`；body: `dataSearch`（默认 SortField=EndTime） |
| 撤回 | POST `/api/InstanceTask/withdrawTask` | 同左 | body: `{ taskId: row.id, userId: user.UserId, comments }` |
| 转发（抄送给他人） | POST `/api/InstanceTask/NotifyTask` | 同左 | body: `{ taskId: row.id, toUser: [组织id数组] }`（OcBox 多选用户，取 item.id） |
| 打开任务 | 站内 `/layout/{appId}/iTask/{id}`；第三方 `window.open(formUrl)` | 同左 | 点击流程名 |
| 查看进度 | `/layout/{appId}/bpm/Monitor?process=&incident=` | 同左 | 仅 iduo |
| 导出数据 | 前端 XLSX | 同左 | 仅当前页 |
| 已办角标 | —（AppHome 顶部用 getCompleteTaskCount POST `/api/InstanceTask/GetCompleteTaskCount?userId=&defIds=`） | 同左 | AppHome 使用 |

### 说明
- actionBtn：progress 查看进度 / withdraw 撤回 / forward 转发（默认配置 forward.enable=true，withdraw.enable=false）。
- 转发 `notifyTask` 成功会触发 `reLoadCountOnMenu()` 刷新角标。

---

## 5. 我的草稿（Extend/MyDraft）

**组件**：`src/components/bpm/MyDraft.vue`

### 功能与接口（全部走 form 服务，无 processCenter 分支）

| 功能 | 接口 | 方法/参数 |
|---|---|---|
| 查询草稿列表 | POST `{gateway}/form/api/FormHandler/GetMyDraftListPage` | query: `userId, process=defIds`（注意参数名是 `process`）；body: `dataSearch`（keyWord/PageIndex/PageSize/SortField=CreateTime/SortType） |
| 删除草稿 | POST `{gateway}/form/api/FormHandler/DeleteDraft?ids=` | `ids=row.id`，body null |
| 打开草稿（继续编辑） | 前端跳转，无查询接口 | 跳 `{appId}/` + `row.formUrl`（去掉末尾/）+ `/{row.id}`，即 `iTask/{id}` 草稿态（路由 `itask/:id/:draftId`） |
| 草稿行字段 | — | `id`(draftId), `title`(草稿标题), `processName`, `createTime`(保存时间), `formUrl`(打开地址), `processDefId` |

### 说明
- 草稿数据本身由表单保存时 `CreateDraft/UpdateDraft` 产生；详情页通过 `GET /api/FormHandler/GetDraftById?id=` 读取 `bizData` 回填（见 ITaskRender §7）。
- 列表只有"删除"操作按钮（actionBtn.del）；无批量、无导出。

---

## 6. 流程监控（BPM/IncidentView）

**组件**：`src/components/bpm/IncidentView.vue`

### 功能与接口

| 功能 | 接口（processCenter=true） | 接口（processCenter=false） | 方法/参数 |
|---|---|---|---|
| 查询全部实例列表 | POST `{gateway}/engine/api/ProcessCenter/GetApplyTasks` | POST `/api/InstanceTask/GetApplyTasks` | query: `userId=null, defIds, menuId`；body: `dataSearch`（含 bizKey/assigneeName/instanceStatus，可选 shardingRuleDate） |
| 终止流程（批量） | GET `/api/ProcessManager/AbortIncidentByInstanceId` | 同左 | query: `InstarnceId`（逗号分隔多个 instanceId，仅 iduo 行）、`note`（终止原因） |
| 打开任务 | 站内 `/layout/{appId}/iTask/{activeTaskId||taskId}?shardingRuleDate=`；第三方 `window.open(formUrl)` | 同左 | 点击流程名 |
| 查看审批进度 | `/layout/{appId}/bpm/ProcessMonitor?Monitor&process={processName}&incident={instanceId}&shardingRuleDate=` | 同左 | 仅 iduo；与其它页不同，走 ProcessMonitor（管理视角，isProcessManager=true） |
| 导出数据 | 前端 XLSX | 同左 | 仅当前页 |

### 与"我的申请"的区别
- `userId` 固定为 `null`（**查全部用户**的实例，是管理视角）。
- 传 `menuId`（`store.getters.incidentViewMenu?.id`，审批中心流程监控菜单项 ID）。
- 进度跳转走 `/bpm/ProcessMonitor`（含 `Monitor` 参数），而申请/待办/已办走 `/bpm/Monitor`。
- 搜索比申请多了 `bizKey`（业务单号）、`assigneeName`（处理人名称）；无重新发起、无评价。

### 流程监控详情页（ProcessMonitor.vue）补充接口

| 接口 | 参数 |
|---|---|
| GET `/api/ProcessManager/GetProcessMonitorByProcessNameAndInstaceId` | query: `instanceId, processName, shardingRuleDate`（返回 ProcessImage base64、taskLocations、processTaskVariables、instanceStatus） |
| POST `/api/ProcessInstance/getInstanceStepInfo` | query: `instanceId, processName, shardingRuleDate`（步骤信息） |
| POST `/api/InstanceTask/AssignTask` | body: `{ toUser, toUserName, comment, taskIds }`（管理端指派） |
| GET `/api/ProcessManager/AbortIncidentByInstanceId` | query: `InstarnceId, note` |
| POST `/api/ProcessInstance/ActivateInstanceStep` | body: dto（激活指定步骤） |
| GET `/api/InstanceTask/GetProcessViewType?instanceId=` | 判断展示流程类型（2=不显示流程图 tab） |

---

## 7. 打开任务后的详情页（ITaskRender）核心链路

所有站内"打开任务"都跳到 `/layout/{appId}/iTask/{id}`，由 `src/views/ITaskRender.vue` 处理：

1. `GET {gateway}/form/api/FormHandler/GetProcessFormInfo?taskId={id}&shardingRuleDate={yyyy-MM-dd}`（`iform.getProcessFormInfo`）→ 返回表单配置 configuration + `taskInfo`（含 `taskSubStatus`、`taskStatus`）。
2. 若是草稿路由（带 draftId）：`POST /api/FormHandler/GetDraftById?id=` 读取 `bizData` 回填表单。
3. 若有 `bizTaskId`（重新发起场景）：`GET /api/FormHandler/GetProcessFormData?taskId={bizTaskId}` 回填原单数据。
4. 抄送已读：`handleReadNotifyTask(taskInfo.taskSubStatus)` → `POST /api/InstanceTask/ReadNotifyTask?userId=&taskId=`（subStatus 为 41/42 抄送时）。
5. 提交/审批：`iform.submitProcessForm(data)` → `POST {gateway}/form/api/FormHandler/SubmitProcessForm`，body 含：
   ```jsonc
   {
     "task": { "taskId": "...", "variables": {...}, "bizKey": "...", "comment": "审批意见", "approvalResult": "同意/拒绝/退回..." },
     "biz": { /* 表单业务数据，含 GUID、明细 */ },
     "fillInTaskId": "填写任务ID(可选)",
     "draftId": "草稿ID(草稿提交时)"  // 提交成功后自动 DeleteDraft
   }
   ```
   成功后：删除快照、发 `reLoadCountOnMenu` 刷新角标、向父窗口 postMessage `{isSubmit:true}`。
6. 存草稿：`POST /api/FormHandler/CreateDraft`（保存时）/ `UpdateDraft`（更新时）。

---

## 8. 审批中心配置（决定页面长相，不是接口）

`src/approvalCenter/index.js`：
- `approvalCenterSettingsRef`：全局响应式配置，含 `agent/notify/apply/complete/draft/monitoring` 六段的 `title / fields(列定义) / actionBtn / toolbar / searchCondition / enableShardingRuleDate`。
- 默认值在 `defaultsApprovalCenterSettings`；运行时可被覆盖：
  - `mixinGlobalApprovalCenterSettings()`：`loadConfig({department:'common', project:'approvalCenter', version:'1'})`（远端公共配置）
  - `mixinApprovalCenterSettings(jsonStr)`：应用首页 `homeStyle.approvalCenterKey` 对应的 remote config（AppHome.vue 在 `signPage` 时加载）
- 页面 `created` 里 `onApprovalCenterSettingsChange(() => initData())`：配置加载完成后触发首查。

---

## 9. 角标/首页统计（审批中心相关附带功能）

- `src/layout/components/MenuBadgeItem.vue`：菜单项 URL 含 `BPM/Inbox` → `GetInstanceTaskCount`；含 `BPM/Notify` → `getNotifyTaskCount`；含 `BPM/Apply` → `getApplyTaskCount`。`pn` 从 `new URLSearchParams(menu.url.split('?')[1]).get('pn')` 取。
- `src/views/AppHome.vue getBadgeCount()`：用 Inbox 菜单的 `pn` 调 `getApplyTaskCount / GetInstanceTaskCount / getCompleteTaskCount / getNotifyTaskCount` 显示顶部统计。
- 任何提交/撤回/转发成功后 `reLoadCountOnMenu()` → eventbus `reLoadCountOnMenu` → 全部角标刷新。

---

## 10. 给 MCP 服务的接口设计建议（汇总表）

### 查询类（每页一个，参数同构）
| MCP 方法建议 | HTTP | 路径 | 关键参数 |
|---|---|---|---|
| `get_agent_tasks` 我的待办 | POST | `/api/ProcessCenter/GetAgent` 或 `/api/InstanceTask/GetAgent` | userId, defIds, dataSearch |
| `get_notify_tasks` 抄送我的 | POST | `/api/ProcessCenter/GetNotifyByUserIdAndProcessName` 或 `/api/InstanceTask/GetNotifyTasks` | userId, defIds, dataSearch |
| `get_apply_tasks` 我的申请 | POST | `/api/ProcessCenter/GetApplyTasks` 或 `/api/InstanceTask/GetApplyTasks` | userId, defIds, menuId?, dataSearch |
| `get_complete_tasks` 我的已办 | POST | `/api/ProcessCenter/GetCompleteTasks` 或 `/api/InstanceTask/GetCompleteTasks` | userId, defIds, dataSearch |
| `get_my_drafts` 我的草稿 | POST | `/api/FormHandler/GetMyDraftListPage` | userId, process=defIds, dataSearch |
| `get_incident_list` 流程监控 | POST | `/api/ProcessCenter/GetApplyTasks` 或 `/api/InstanceTask/GetApplyTasks` | userId=null, defIds, menuId, dataSearch |

### 操作类
| MCP 方法建议 | HTTP | 路径 | 关键参数 |
|---|---|---|---|
| `batch_approval` 批量审批 | POST | `/api/FormHandler/BatchApproval` | taskIds[], userId, msg, signStatusCode(Approve/Return) |
| `assign_task` 指派 | POST | `/api/InstanceTask/AssignTask` | toUser, toUserName, comment, taskIds[] |
| `abort_incident` 终止流程 | GET | `/api/ProcessManager/AbortIncidentByInstanceId` | InstarnceId(可逗号分隔), note |
| `withdraw_task` 撤回 | POST | `/api/InstanceTask/withdrawTask` | taskId, userId(UserId), comments |
| `notify_task` 转发 | POST | `/api/InstanceTask/NotifyTask` | taskId, toUser[](组织id) |
| `read_notify_task` 抄送已读 | POST | `/api/InstanceTask/ReadNotifyTask` | userId, taskId |
| `delete_draft` 删除草稿 | POST | `/api/FormHandler/DeleteDraft?ids=` | ids |
| `get_process_monitor` 进度/监控 | GET | `/api/ProcessManager/GetProcessMonitorByProcessNameAndInstaceId` | instanceId, processName, shardingRuleDate |
| `get_instance_step_info` 步骤信息 | POST | `/api/ProcessInstance/getInstanceStepInfo` | instanceId, processName, shardingRuleDate |
| `activate_instance_step` 激活步骤 | POST | `/api/ProcessInstance/ActivateInstanceStep` | dto |
| `get_task_detail` 任务详情 | GET | `/api/FormHandler/GetProcessFormInfo` | taskId, shardingRuleDate |
| `submit_process_form` 提交/审批 | POST | `/api/FormHandler/SubmitProcessForm` | task{taskId,variables,comment,approvalResult...}, biz, fillInTaskId? |

### 角标类
| MCP 方法建议 | HTTP | 路径 | 关键参数 |
|---|---|---|---|
| `count_agent/apply/complete/notify` | GET/POST | `GetInstanceTaskCount` / `GetApplyByUserIdAndProcessNameCount` / `GetCompleteTaskCount` / `GetNotifyTaskCount`（ProcessCenter 或 InstanceTask 版本） | userId, defIds |
