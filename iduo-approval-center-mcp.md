# 审批中心专用 MCP 服务（独立路由 /mcp/approval-center）

> 最新状态：实现已从 engine 迁移到 **form 服务（iduo.form.api）**（engine 侧已清理）。
> 工具契约（20 个 approval_center_*）、路由行为（/mcp/approval-center 只暴露审批中心工具）不变，
> 但 engine 侧功能改为由 form 通过 HTTP 调用 engine REST 接口实现，form 侧功能直接复用 form 自身控制器。

## 1. 为什么放在 form.api（iduo.form.api）

审批中心 6 个页面的列表查询、计数、指派、撤回、转发、抄送已读、终止、催办、进度监控等接口**数据源仍在 engine 服务**：

| 控制器 | 提供的审批中心接口 |
|---|---|
| `InstanceTaskController` | 我的待办/抄送/已办/申请列表、指派、撤回、转发、抄送已读、催办、计数 |
| `ProcessCenterController` | 新架构列表/计数（GetProcessAgent / GetApplyTasks / 计数） |
| `ProcessManagerController` | 终止流程、流程监控图数据 |
| `ProcessInstanceController` | 步骤信息、激活步骤 |

form.api 只有**我的草稿、任务详情、批量审批、提交审批**（其中任务详情/提交/批量审批已有 MCP 工具，但不在本路由内）。

迁移后的实现方式：
- **engine 侧功能**：在 `iduo.form.core/util/EngineFormConfigureUtil.cs` 新增一组
  `GetApproval*/AssignApprovalTask/WithdrawApprovalTask/...` HTTP 方法，通过 `IHttpClientHelper`
  调用 engine REST 接口（`Engine.ApiHost` 配置，自动携带当前请求 ids token）；
- **form 侧功能**（草稿/详情/批量审批/提交审批）：在 `ApprovalCenterMcpTools` 中通过
  `McpControllerInvoker` 直接复用 form.api 的 `FormHandlerController`；
- `/mcp/approval-center` 独立路由由 form.api `Startup.cs` 注册，按会话路径裁剪工具集合。

## 2. 新增 / 修改的文件（form 服务）

| 文件 | 说明 |
|---|---|
| `iduo.form.core/util/EngineFormConfigureUtil.cs` | 修改。新增审批中心 engine 侧 HTTP 调用方法（列表/计数/指派/撤回/转发/抄送已读/终止/催办/激活步骤/进度/步骤信息），含通用 `CallEngine/CallEngineResult/CallEngineCore` 与 MCP 安全的 JsonElement 转换 |
| `iduo.form.api/McpTools/ApprovalCenterMcpTools.cs` | 新增。20 个审批中心工具 + `CreateTools(IServiceProvider)` 工厂；**未标注** `[McpServerToolType]`，不会自动注册到默认 `/mcp` |
| `iduo.form.api/Startup.cs` | 修改。① `WithHttpTransport` 增加 `ConfigureSessionOptions` 按请求路径裁剪工具；② 增加 `MapMcp("/mcp/approval-center")` |

（engine 侧 `McpTools/ApprovalCenterMcpTools.cs`、`McpControllerInvoker`、`Startup.cs` 的对应改动已清理。）

## 3. 路由行为

- `GET/POST /mcp` → **全部** MCP 工具（原有工具，不含审批中心工具）
- `GET/POST /mcp/approval-center` → **仅**审批中心 20 个工具

实现原理：MCP Streamable HTTP 每次会话初始化时，`ConfigureSessionOptions` 根据 `Request.Path` 判断；
若路径以 `/mcp/approval-center` 开头，则把 `McpServerOptions.ToolCollection` 替换为
`ApprovalCenterMcpTools.CreateTools(context.RequestServices)`（反射 `[McpServerTool]` 方法创建，
实例按请求作用域构造）。这是官方 MCP SDK v1.2+ 提供的 per-session 工具过滤能力
（参考官方样例 AspNetCoreMcpPerSessionTools）。

> 注意：`options.Stateless = false` 是 per-session 过滤的前提（会话有状态）。

## 4. 工具清单（20 个，前缀 approval_center_）

### 列表查询
| 工具 | 对应菜单/功能 | 关键参数 |
|---|---|---|
| `approval_center_get_agent_tasks` | 我的待办 | userId(空=当前用户), defIds(菜单pn), search |
| `approval_center_get_notify_tasks` | 抄送我的 | 同上 |
| `approval_center_get_apply_tasks` | 我的申请 | 同上 |
| `approval_center_get_complete_tasks` | 我的已办 | 同上 |
| `approval_center_get_incident_tasks` | 流程监控 | **menuId(必填)**, defIds, search；userId 固定为空=查全部 |
| `approval_center_get_my_drafts` | 我的草稿 | userId, defIds, search（跨服务调 form） |
| `approval_center_get_task_counts` | 菜单角标 | userId, defIds → {agentCount, notifyCount, applyCount, completeCount} |

### 操作
| 工具 | 功能 | 关键参数 |
|---|---|---|
| `approval_center_assign_task` | 指派任务 | AssignTaskInDto{TaskIds, ToUser, Comment} |
| `approval_center_withdraw_task` | 撤回 | WithdrawInDto{TaskId, UserId, Comments} |
| `approval_center_forward_task` | 转发（抄送） | SignatureTaskInDto{TaskId, ToUser[]} |
| `approval_center_read_notify_task` | 抄送已读 | taskId, userId |
| `approval_center_abort_incident` | 终止流程 | instanceId(逗号分隔), note |
| `approval_center_urge_task` | 催办 | instanceId, userId |
| `approval_center_activate_instance_step` | 激活步骤 | ActivateInstanceStepInDto |

### 进度/监控
| 工具 | 功能 | 关键参数 |
|---|---|---|
| `approval_center_get_process_monitor` | 进度/监控图 | instanceId, processName, shardingRuleDate |
| `approval_center_get_instance_step_info` | 步骤信息 | processName, instanceId, shardingRuleDate |

### form 侧（跨服务调用表单服务）
| 工具 | 功能 | 关键参数 |
|---|---|---|
| `approval_center_get_task_detail` | 任务详情（表单配置+数据） | taskId, shardingRuleDate |
| `approval_center_delete_draft` | 删除草稿 | ids |
| `approval_center_batch_approval` | 批量审批 | taskIds[], signStatusCode(Approve/Return), msg, userId |
| `approval_center_submit_process_form` | 提交/审批流程表单 | formDto（task+biz 结构透传） |

## 5. Agent 配置示例（MCP 客户端）

```json
{
  "mcpServers": {
    "iduo-approval-center": {
      "type": "http",
      "url": "https://<form-host>/mcp/approval-center",
      "headers": { "Authorization": "Bearer <access_token>" }
    }
  }
}
```

该 Agent 只会看到审批中心 20 个工具，即可完成：查待办/抄送/申请/已办/草稿/监控 → 打开任务详情 → 审批提交/批量审批 → 指派/撤回/转发/终止/催办/抄送已读 → 查进度。

## 6. 部署注意事项

1. **engine 服务地址配置**（engine 侧功能跨服务调用必需）：
   - `Engine.ApiHost`（form.api appsettings.json 已有，如 `http://192.168.1.229:5001`）
   - 未配置时，列表/计数/指派/撤回/转发/终止/催办/进度等工具会报「调用 Engine 审批中心接口失败」。
2. **认证**：`/mcp/approval-center` 与 `/mcp` 行为一致（form 服务现有 IdentityServer4 Bearer 认证）。
   跨服务调用 engine 时 `IHttpClientHelper` 自动带当前请求的 ids token（`needIdsToken=true` 默认行为）。
3. **userId 语义**：列表/操作工具中 userId 传空时由 engine `IPermissionCheck` 解析当前登录用户，
   与前端 `store.userInfo.UserAccount` 等效；`approval_center_withdraw_task` 的 `UserId` 是用户主键（对应前端 `user.UserId`），注意区别。
4. **分表**：启用分表时，列表 search 可传 `ShardingRuleDate`，打开任务/进度/详情需传 `shardingRuleDate`（yyyy-MM-dd），为空取当天。
5. **流程监控权限**：`approval_center_get_incident_tasks` 的 `menuId` 用于流程监控菜单权限校验（`EnsureMonitorMenuId`），必须传审批中心-流程监控菜单项 ID。
6. **source 过滤**：列表返回行 `source` 字段标识数据来源，`source=iduo` 才可站内操作（指派/批量/终止/进度）；第三方流程请用 `formUrl` 跳转。
7. **form 侧工具**：草稿/详情/批量审批/提交审批在 form 内直接调用 `FormHandlerController`，不跨服务；
   `approval_center_get_my_drafts` 的 userId 参数仅为契约兼容保留，实际按当前登录人 Token 过滤。

## 7. 前端对应关系速查

| 前端文件 | 对应工具 |
|---|---|
| `components/bpm/Inbox.vue` | get_agent_tasks / batch_approval / assign_task / get_process_monitor |
| `components/bpm/Notify.vue` | get_notify_tasks / read_notify_task |
| `components/bpm/Apply.vue` | get_apply_tasks / abort_incident / withdraw_task / get_process_monitor |
| `components/bpm/Complete.vue` | get_complete_tasks / withdraw_task / forward_task |
| `components/bpm/MyDraft.vue` | get_my_drafts / delete_draft |
| `components/bpm/IncidentView.vue` | get_incident_tasks / abort_incident / get_process_monitor |
| `views/ITaskRender.vue` | get_task_detail / submit_process_form |
| `layout/components/MenuBadgeItem.vue` | get_task_counts |
