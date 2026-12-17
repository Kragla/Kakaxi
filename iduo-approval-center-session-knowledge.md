# iduo 审批中心 MCP 迁移 — 会话知识存档（可续接）

> 本文件保存一次完整会话所掌握的项目业务逻辑与实现细节，供下次（本 LLM 或其他 LLM）读取后无缝续接。
> 相关文档：
> - `iduo-approval-center-logic.md` —— 审批中心 6 菜单前端业务逻辑与接口清单（完整）
> - `iduo-approval-center-mcp.md` —— 审批中心 MCP 服务契约（已更新为 form.api 迁移后状态）
> - 本文件 —— 会话上下文 + 迁移实现细节 + 关键技术知识 + 后续待办

---

## 0. 会话背景与任务历史

**任务**：用户把 engine 中实现的「审批中心 MCP 服务」（独立路由 `/mcp/approval-center`，20 个 `approval_center_*` 工具）整体迁移到 form 后端 `D:\.NET\iduo\iduo.form\iduo.form.api`，要求：
1. 与 engine 原方案一样使用**单独路由**加载审批中心 MCP 工具（不污染 `/mcp`）；
2. engine 侧功能（列表/计数/指派/撤回/转发/抄送已读/终止/催办/进度/步骤）通过 `iduo.form.core\util\EngineFormConfigureUtil.cs` 新增 **HTTP 调用 engine REST 接口**实现；
3. form 侧功能（草稿/任务详情/批量审批/提交审批）直接复用 form.api 自身控制器。

**前置状态**：另一个 LLM 已清理 engine 中添加的服务（engine git 树干净、无 ApprovalCenter 残留文件，历史提交中也无该实现）；`iduo.form` 尚未改动。

**已完成（本会话）**：
| 文件 | 操作 | 说明 |
|---|---|---|
| `iduo.form.core/util/EngineFormConfigureUtil.cs` | 修改（+268 行） | 新增审批中心 engine 侧 HTTP 调用方法（列表/计数/操作/进度监控），含 `CallEngine/CallEngineResult/CallEngineCore` 通用封装与 JToken→JsonElement 安全转换 |
| `iduo.form.api/McpTools/ApprovalCenterMcpTools.cs` | 新增 | 20 个工具 + `CreateTools(IServiceProvider)` 工厂；**未标注** `[McpServerToolType]`，不自动注册到 `/mcp` |
| `iduo.form.api/Startup.cs` | 修改（+25 行） | `WithHttpTransport` 增加 `ConfigureSessionOptions` 按路径裁剪工具；新增 `MapMcp("/mcp/approval-center")` 端点 |
| `tools/iduo-approval-center-mcp.md` | 更新 | 标记实现已迁移到 form.api，更新文件清单/路由/Agent 配置/部署说明 |

**验证**：`iduo.form.core`、`iduo.form.api` Debug+Release 编译 0 错误；反射测试确认 `CreateTools` 恰好生成 20 个 `approval_center_*` 工具、类无 `McpServerToolType`。

**当前 git 状态（iduo.form 仓库）**：
```
 M iduo.form.api/Startup.cs
 M iduo.form.core/util/EngineFormConfigureUtil.cs
?? iduo.form.api/McpTools/ApprovalCenterMcpTools.cs
```

---

## 1. 项目结构（涉及本次任务的工程）

| 工程 | 路径 | 职责 |
|---|---|---|
| 前端 | `D:\others.projects\iduo\iduo-form-web`（Vue） | 审批中心 6 菜单页面 `src/components/bpm/`，路由 `src/approvalCenterAdmin/router.js`，API 层 `src/api/engine.js`（旧 InstanceTask 系列）/ `src/api/processCenter.js`（新 ProcessCenter 系列）/ `src/api/iform.js`（form 侧） |
| engine | `D:\.NET\iduo\iduo.engine\web\iduo.engine.api` | 审批中心列表/计数/操作/进度接口数据源（`InstanceTaskController`、`ProcessCenterController`、`ProcessManagerController`、`ProcessInstanceController`）；MCP 审批中心实现已清理 |
| form.api | `D:\.NET\iduo\iduo.form\iduo.form.api` | Web API（net9.0），MCP 服务宿主（`/mcp`、`/mcp/approval-center`），控制器 `Controllers/FormHandlerController.cs`，`McpTools/` 现有 6 个工具类 |
| form.core | `D:\.NET\iduo\iduo.form\iduo.form.core` | 业务逻辑；`util/EngineFormConfigureUtil.cs` 通过 HTTP 调 engine；`Dtos/` 表单 DTO |
| 框架 | `D:\.NET\iduo\iduo.net.core` | `IHttpClientHelper`/`HttpClientHelper`（AspNet/Http）、`ReturnResult`/`ReturnResultCode`（util/ui）、`DataSearch`（util/data）、`OperationResult`（util/data） |
| 其它 | `iduo.application.api`、`iduo.identityServer4`、`iduo.bpm.client` 等 | 旁路参考 |

**关键 NuGet 包（form.api 依赖链）**：
- `ModelContextProtocol.AspNetCore` 1.2.0 + `ModelContextProtocol` 1.2.0 + `ModelContextProtocol.Core` 1.2.0（MCP SDK，来自 iduo.cc 私有 feed `http://dev.iduo.cc:8824/nuget`；注意它依赖 `System.Text.Json 10.0.4`、`Microsoft.Extensions.DependencyInjection.Abstractions 10.0.0`，与本机 SDK 10 相关）
- `iduo.runtime.shared` 5.0.0（**可用**：`InstanceTaskDto`、`TaskDataSearch`、`WithdrawInDto`、`InstanceStatus`）
- `iduo.form.shared` 1.5.3（**可用**：`ApplyProcessOutDto`、`ProecssMonitorOutDto`、`ProcessFormInfoOutDto`、`SignatureTaskInDto`、`FormInfoOutDto`）
- `iduo.net` 9.4.0（`IHttpClientHelper`、`ReturnResult`、`DataSearch`、`OperationResult`、`GetSetting`/`ToJson` 扩展）
- `iduo.engine.bpmn` 1.5.0、`iduo.gateway` 5.1.2、`iduo.freesql` 9.0.22、`iduo.datamodel.shared` 5.0.0

**不可用的 engine DTO（form.api 无法引用，需用 Dictionary/object 传参）**：
- `AssignTaskInDto`（在 `iduo.engine.entity`）→ 用 `Dictionary<string,object>{TaskId,TaskIds,ToUser,Comment}`
- `ActivateInstanceStepInDto`（在 engine.api Model）→ 用 `Dictionary<string,object>{InstanceId,StepIdOrName,Variables,IsAbortActivateTask}`
- `StepPositionDto`（在 `iduo.process.shared`）→ 响应用 `ReturnResult<object>` + JToken→JsonElement 转换

---

## 2. 审批中心业务逻辑要点（6 菜单，详见 logic.md）

- 父菜单 `_SPZX` 下 6 子菜单，URL 形如 `/layout/{appId}/BPM/Inbox?pn=Process230525160030,Process240711104919,...`，`pn` = **defIds**（逗号分隔流程定义ID），6 页面全部用它做范围过滤。
- 6 菜单 = 我的待办 `BPM/Inbox`、抄送我的 `BPM/Notify`、我的申请 `BPM/Apply`、我的已办 `BPM/Complete`、我的草稿 `Extend/MyDraft`（兼容 `BPM/MyDraft`）、流程监控 `BPM/IncidentView`。
- **双数据源开关**：`window.projectConfig.processCenter` → true 走 `/api/ProcessCenter/*`（新，host=`{gateway}/engine`）；false 走 `/api/InstanceTask/*`（旧，host=当前站点）。两套一一对应，返回统一 `{code:1,data:[...],count}`。
- 通用搜索 body `dataSearch`：`keyWord, PageIndex, PageSize, SortField, SortType, TotalCount, advancedSearch, initiatorName, processName, summary, stepName, startTime, endTime, instanceStatus[1激活,2完成,4取消,7停滞], bizKey, assigneeName, selectTime, quarterData, shardingRuleDate`。
- 身份参数：`userId` = `userInfo.UserAccount`（**撤回除外**，撤回的 `userId` = `user.UserId` 主键）；`defIds` = `pn`；`menuId` 仅流程监控（`incidentViewMenu.id`）；`shardingRuleDate` = 季度首日（启用分表时）。
- 行字段：`id`(=taskId，Inbox/Notify/Complete/MyDraft 主键)、`taskId`/`activeTaskId`（Apply/IncidentView）、`instanceId`、`processDefId`、`processName`、`summary`、`stepName`、`initiatorName`、`startTime`/`applyDateTime`、`status`/`instanceStatus`/`subStatus`、`bizKey`、`formUrl`、`source`、`progress`。
- **`source==='iduo'` 才可站内操作**（指派/批量审批/终止/进度/撤回/转发），第三方行 `window.open(formUrl)`。
- 抄送 `subStatus`：41=未读、42/0=已读。
- 打开任务详情 → `/layout/{appId}/iTask/{id}` → `ITaskRender.vue`：`GET /api/FormHandler/GetProcessFormInfo?taskId=&shardingRuleDate=`；草稿路由读 `GetDraftById`；重新发起读 `GetProcessFormData?taskId={bizTaskId}`；提交 `POST /api/FormHandler/SubmitProcessForm`（body：`{task:{taskId,variables,bizKey,comment,approvalResult}, biz:{子表编码:[行对象]}, fillInTaskId?, draftId?}`）。
- 角标：MenuBadgeItem/AppHome 用 `GetInstanceTaskCount`/`GetNotifyTaskCount`/`GetApplyByUserIdAndProcessNameCount`/`GetCompleteTaskCount`。

---

## 3. 审批中心 MCP 契约（20 工具，前缀 approval_center_，路由 /mcp/approval-center）

### 列表查询
| 工具 | 菜单 | engine 接口 | 关键参数 |
|---|---|---|---|
| `approval_center_get_agent_tasks` | 我的待办 | `POST /api/ProcessCenter/GetAgent` | userId(空=当前人), defIds, search |
| `approval_center_get_notify_tasks` | 抄送我的 | `POST /api/ProcessCenter/GetNotifyByUserIdAndProcessName` | 同上 |
| `approval_center_get_apply_tasks` | 我的申请 | `POST /api/ProcessCenter/GetApplyTasks?menuId=&userId=&defIds=` | userId, defIds, menuId(可选), search |
| `approval_center_get_complete_tasks` | 我的已办 | `POST /api/ProcessCenter/GetCompleteTasks` | 同上 |
| `approval_center_get_incident_tasks` | 流程监控 | `POST /api/ProcessCenter/GetApplyTasks` | **menuId(必填)**, defIds, search；userId 固定空=查全部 |
| `approval_center_get_my_drafts` | 我的草稿 | form `FormHandler/GetMyDraftListPage?process=` | defIds, search(DataSearch)；userId 契约保留、实际按 Token |
| `approval_center_get_task_counts` | 菜单角标 | 4 个 GET 计数接口 | userId, defIds → {agentCount,notifyCount,applyCount,completeCount} |

### 操作
| 工具 | 功能 | engine 接口 | 关键参数 |
|---|---|---|---|
| `approval_center_assign_task` | 指派 | `POST /api/InstanceTask/AssignTask` | taskIds[], toUser, comment |
| `approval_center_withdraw_task` | 撤回 | `POST /api/InstanceTask/withdrawTask` | taskId, userId(**主键**), comments |
| `approval_center_forward_task` | 转发 | `POST /api/InstanceTask/NotifyTask` | taskId, toUser[](组织id) |
| `approval_center_read_notify_task` | 抄送已读 | `POST /api/InstanceTask/ReadNotifyTask?taskId=&userId=` | taskId, userId |
| `approval_center_abort_incident` | 终止 | `GET /api/ProcessManager/AbortIncidentByInstanceId?InstarnceId=&note=` | instanceIds(逗号分隔), note |
| `approval_center_urge_task` | 催办 | `POST /api/InstanceTask/UrgeTask?instanceId=&userId=` | instanceId, userId |
| `approval_center_activate_instance_step` | 激活步骤 | `POST /api/ProcessInstance/ActivateInstanceStep` | instanceId, stepIdOrName, variables, isAbortActivateTask |

### 进度/监控
| 工具 | 功能 | engine 接口 | 关键参数 |
|---|---|---|---|
| `approval_center_get_process_monitor` | 监控图 | `GET /api/ProcessManager/GetProcessMonitorByProcessNameAndInstaceId` | instanceId, processName, shardingRuleDate |
| `approval_center_get_instance_step_info` | 步骤信息 | `POST /api/ProcessInstance/getInstanceStepInfo` | processName, instanceId, shardingRuleDate |

### form 侧（直接复用 form.api 控制器，不跨服务）
| 工具 | 功能 | form 控制器方法 | 关键参数 |
|---|---|---|---|
| `approval_center_get_task_detail` | 任务详情 | `FormHandlerController.GetProcessFormInfo` | taskId, shardingRuleDate |
| `approval_center_delete_draft` | 删除草稿 | `FormHandlerController.DeleteDraft` | ids |
| `approval_center_batch_approval` | 批量审批 | `FormHandlerController.BatchApproval` | taskIds[], signStatusCode(Approve/Return), msg, userId, variables |
| `approval_center_submit_process_form` | 提交/审批 | `FormHandlerController.SubmitProcessForm` | formDto(task+biz), isStartProcessInstance |

### 路由行为
- `GET/POST /mcp` → 原有全部工具（`WithToolsFromAssembly` 自动注册的 `[McpServerToolType]` 类，不含审批中心）
- `GET/POST /mcp/approval-center` → **仅** 20 个审批中心工具
- 两者均 `RequireAuthorization(IdentityServerBearer)`。

---

## 4. 迁移实现细节（本次已落地代码）

### 4.1 EngineFormConfigureUtil.cs 新增方法（engine 侧 HTTP）
- 通用：`BuildApprovalQuery(userId, defIds, menuId)`、`DefaultApprovalSearch()`（PageIndex=1,PageSize=10,SortField=StartTime,SortType=descending）、`CallEngine<T>(method,pathAndQuery,body)` → `CallEngineCore<T>`（POST 时 body 为 Dictionary 按 JSON 对象、否则按 JSON 字符串；GET 走 query）、`CallEngineResult`（非泛型 `ReturnResult`，用于无 Data 的操作）、`ConvertEngineDataToJsonElement`（JToken→JsonElement，MCP 序列化安全，参考既有 `GetFormModel` 的写法）。
- 全部走 `ServiceLocator.Instance.GetService<IConfiguration>()` + `IHttpClientHelper` + `config.GetSetting("Engine.ApiHost")`，与既有 `GetFormParseConfiguration/GetByInstanceId/SendMsg` 一致；`IHttpClientHelper` 自动带当前请求 ids token（`SetClientToken` 读 `HttpContext.Current.Request.Headers["Authorization"]`）。
- 注意：无 Data 的操作必须反序列化为**非泛型 `ReturnResult`**（不能 `ReturnResult<string>` 再向下转型，运行时类型不符）。

### 4.2 ApprovalCenterMcpTools.cs（20 工具）
- 类 `public sealed class ApprovalCenterMcpTools`，ctor 注入 `McpControllerInvoker`；**无 `[McpServerToolType]`**。
- `public static McpServerPrimitiveCollection<McpServerTool> CreateTools(IServiceProvider services)`：反射本类所有 `[McpServerTool]` 方法，`McpServerTool.Create(method, (RequestContext<CallToolRequestParams> r) => ActivatorUtilities.CreateInstance(r.Services, typeof(ApprovalCenterMcpTools)), new McpServerToolCreateOptions { Services = services })`，逐个 `collection.Add(tool)`。
- engine 侧工具返回 `Task<ReturnResult<...>>`（`Task.FromResult(EngineFormConfigureUtil.XXX(...))`）；form 侧工具直接返回控制器 Task（`GetMyDraftListPage`/`GetProcessFormInfo`/`DeleteDraft`）或用 `_invoker.RunInTransactionAsync(() => controller.XXX(...))`（`BatchApproval`/`SubmitProcessForm`）。
- 行内附 `ApprovalCenterTaskCounts`（AgentCount/NotifyCount/ApplyCount/CompleteCount）作为角标返回 DTO。
- 参数尽量用原始类型 + `[Description]`；搜索用 `Dictionary<string, object>`（列表）或 `DataSearch`（草稿）。

### 4.3 Startup.cs
- `services.AddMcpServer().WithHttpTransport(options => { options.Stateless = false; options.ConfigureSessionOptions = (context, mcpServerOptions, ct) => { if (context.Request.Path.StartsWithSegments("/mcp/approval-center")) mcpServerOptions.ToolCollection = ApprovalCenterMcpTools.CreateTools(context.RequestServices); return Task.CompletedTask; }; }).WithToolsFromAssembly();`
- `app.UseEndpoints` 增加 `endpoints.MapMcp("/mcp/approval-center").RequireAuthorization(...)`（与 `/mcp` 相同认证）。
- 新增 using：`ModelContextProtocol.Server`、`System.Threading.Tasks`。
- 原理：`CreateSessionAsync` 在 `ConfigureSessionOptions != null` 时用 `OptionsFactory` 新建 `McpServerOptions` 副本（此时 `McpServerOptionsSetup` 已把 DI 工具合并进 ToolCollection），随后 `ConfigureSessionOptions` **整体替换** ToolCollection；`McpServer.Create` 直接使用 `options.ToolCollection` 不再合并 DI 工具 → 每个会话独立。

### 4.4 编码规范注意
- `Startup.cs` 原文件 **CRLF + 无 BOM**；`EngineFormConfigureUtil.cs` 原文件 **LF + 无 BOM**（git 已提交版本为准）。用 Python 改文件后需还原行尾/去掉 BOM，否则 git diff 全文件漂移。新文件 `ApprovalCenterMcpTools.cs` 用 CRLF 对齐仓库风格。
- 改外部路径文件不能直接用工作区的 read_file/edit_file/write_file（限制在 `D:\others.projects\tools` 内），用 bash + Python 脚本读写。
- 该 shell 环境对双引号内 `|` 的 grep 模式有兼容问题，用单引号 `grep -E '...'` 或写 .py 脚本执行。

---

## 5. 关键技术知识（续接时直接可用）

### MCP SDK 1.2.0（ModelContextProtocol.AspNetCore）
- `MapMcp(this IEndpointRouteBuilder endpoints, string pattern = "")` → `IEndpointConventionBuilder`（在 `Microsoft.AspNetCore.Builder`）。
- `WithHttpTransport(this IMcpServerBuilder builder, Action<HttpServerTransportOptions>? configureOptions = null)`。
- `HttpServerTransportOptions`：`ConfigureSessionOptions` 类型为 `Func<HttpContext, McpServerOptions, CancellationToken, Task>`；`Stateless`（per-session 过滤必须 false）；`EnableLegacySse`、`SessionMigrationHandler`、`IdleTimeout`、`MaxIdleSessionCount` 等。
- `McpServerOptions`（`ModelContextProtocol.Server`）：`ToolCollection` 为 `McpServerPrimitiveCollection<McpServerTool>`。
- `McpServerTool`：`ProtocolTool`（含 Name）、`Metadata`（IReadOnlyList<object>，**没有 Name**）、`Create` 4 个重载（Delegate / MethodInfo+target / MethodInfo+Func<RequestContext<CallToolRequestParams>,object> / AIFunction）。
- `McpServerToolAttribute`（Name/Title/Description…）、`McpServerToolTypeAttribute`（类级，`WithToolsFromAssembly` 只收这个）。
- 命名空间：`RequestContext<T>` 在 `ModelContextProtocol`；`CallToolRequestParams` 在 `ModelContextProtocol.Protocol`；工具相关在 `ModelContextProtocol.Server`。
- 官方样例：AspNetCoreMcpPerSessionTools。

### IHttpClientHelper（iduo.net）
- `T PostApi<T>(string url, Dictionary<string, object> paras = null, string mediaType = "application/json", bool needIdsToken = true)`；`T PostApi<T>(string url, string json, ...)`；`T GetApi<T>(string url, Dictionary<string, object> paras = null, bool needIdsToken = true)`。
- `SetClientToken()`：优先取当前请求 `Authorization` 头（跨服务携带用户 token），否则客户端凭证。
- Newtonsoft 反序列化 → Data 常为 JToken；交 MCP 前须转 `JsonElement`（否则 STJ 序列化 JObject 变空骨架 bug）。

### 既有 MCP 工具风格（form.api/McpTools）
- `FormSubmitMcpTools`：`form_submit_process_form`（`SubmitProcessForm`）、`form_batch_approval`（`BatchApproval`）——与本路由的 `approval_center_submit_process_form`/`approval_center_batch_approval` 功能重叠但分属不同路由（本路由独立）。
- `FormQueryMcpTools`：`form_get_process_form_info`（`GetProcessFormInfo`）、`form_get_list_form_info` 等。
- 模式：`_invoker.CreateController<FormHandlerController>().XXX(...)`；`[FromServices]` 参数（如 `LogContentBuilder`）用 `_invoker.GetService<T>()`。

### engine 接口返回结构（调用注意）
- 计数接口返回 `ReturnResult`（Data 为数量字符串）→ 用 `ReturnResult<string>` 反序列化。
- `AbortIncidentByInstanceId` 返回 `ReturnResult<OperationResult>`（OperationResult 在 `Iduo.Net.util.data`）。
- `GetProcessMonitorByProcessNameAndInstaceId` 参数 `shardingRuleDate` 是 `DateTime`（query 传 `yyyy-MM-dd` 字符串即可）。
- `GetApplyTasks` 的 `userId` 空 + `menuId` 非空 → 流程监控语义（查全部用户）；`userId` 空无 menuId → 解析当前人。

---

## 6. 验证结果（本次）
- `dotnet build`：`iduo.form.core`、`iduo.form.api` Debug/Release 均成功（0 错误；警告为既有代码）。
- 反射验证（临时控制台，已删除）：`ApprovalCenterMcpTools.CreateTools(...)` 返回恰好 20 个工具，名称均为 `approval_center_*`；类上无 `McpServerToolType`；20 个方法均带 Name。
- git diff：Startup.cs +25/-1，EngineFormConfigureUtil.cs +268，ApprovalCenterMcpTools.cs 新增。

---

## 7. 后续待办 / 如何继续

1. **端到端运行验证（未做）**：起 form.api，带 Bearer token 调 `GET/POST https://<form-host>/mcp/approval-center` 的 `initialize` + `tools/list`，确认只列出 20 个审批中心工具；再抽查 `approval_center_get_agent_tasks` 实际返回。
2. **配置确认**：form.api `appsettings.json` 的 `Iduo:Setting:Engine.ApiHost`（当前 `http://192.168.1.229:5001`）必须可达；engine 与 form 需同一 IdentityServer4（token 互通）。
3. **潜在改进点**：
   - `approval_center_get_my_drafts` 的 userId 参数当前为契约兼容保留（form 侧按 Token 过滤），如需支持指定用户查询需改 `FormHandlerController.GetMyDraftListPage` 增加可选 userId 参数。
   - 如需把审批中心工具也暴露给 `/mcp`（不推荐，会与现有 `form_submit_process_form` 等重复），可去掉「无 McpServerToolType」约束或改用 `[McpServerToolType]` 单独注册。
   - 分表场景的 `shardingRuleDate` 目前由 LLM 在 search 中传；如需自动按季度计算可参照前端 `getQuarter` 逻辑。
4. **文档同步**：若后续改动工具参数/路由，同步更新 `iduo-approval-center-mcp.md` 与本文件。
5. **其它仓库**：engine 侧已清理（无残留）；`iduo.application.api` 也有 `McpControllerInvoker`，若未来在 application 服务做类似独立路由，可复用本文件 §5 的 MCP SDK 知识。
