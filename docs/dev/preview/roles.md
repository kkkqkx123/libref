# Preview 演示账号与角色切换

Preview 构建（`vite --mode preview` / `mock`）默认是 dev 模式：免登录，单一人人皆有全部权限的身份，侧栏展示所有菜单，权限矩阵测不出来。本文的演示账号解决这个问题：用**退出、换用户名重新登录**的方式切换角色，走的是真实登录链路（登录页 → `/me` → 路由守卫 → 侧栏过滤 → 页面内按钮禁用），看到的就是该角色的真实行为。

## 使用方法

1. 打开登录页，把下表中的用户名粘贴为密钥登录。无需先加 `?auth=enforced`：演示名是显式选入的身份，优先于 dev 默认身份；刷新后凭已存密钥回放 `/me` 时同样按演示名恢复，不依赖 URL 参数存活。
2. 点右上角用户名退出，换另一个用户名登录即切换角色。

未粘贴演示名时行为不变：默认 dev 模式（不带 `auth` 参数且未设 `mockAuth=enforced`）仍是免登录全权身份；enforced 模式下非演示名的任意密钥仍登录为历史的全权 `api-operator`，已有截图与用例不受影响。

## 账号表

scope 集合与前端 `webui/src/utils/roles.ts` 的角色定义一一对应，一人一角色，遵守职责分离（developer / kb_admin / sys_admin 互斥）。

| 用户名 | 角色 | 主要权限 | 能看到 / 能做什么 |
| --- | --- | --- | --- |
| `demo-external` | external | `read`、`index:request` | 检索问答全量页面；入库任务里只能看到索引申请（提交）与任务中心（查看），无申请审批、无审核、无反馈、无管理 |
| `demo-developer` | developer | 外部权限 + `feedback:write`、`feedback:read:own` | 在外部权限基础上多出反馈（提交自己可见的反馈）；仍无审核、无审批 |
| `demo-kb-admin` | kb_admin | `read`、`review:read`、`review:write`、`feedback:read`、`feedback:resolve`、`index:request`、`index:approve` | 治理全开：审核（通过/冲突/重开）与申请审批（通过/驳回）；能提交申请；看不到入库向导与管理页 |
| `demo-sys-admin` | sys_admin | `read`、`ingest:write`、`jobs:write`、`admin:keys`、`admin:config`、`index:request`、`index:approve` | 入库向导、任务创建/重提、密钥与配额管理、申请审批；看不到审核页（质检归 kb_admin） |
| `demo-platform-admin` | platform_admin | 平台全权（含 `platform:admin`） | 所有页面与操作；发钥时可授予包括平台角色在内的全部角色，职责冲突对该角色豁免 |

管理页的主体列表包含以上演示身份行（编号与登录身份一致），另有职责冲突行 `conflict-operator`（同时持有 developer 与 kb_admin）与停用行 `dormant-bot`，分别用于走查冲突告警与非活跃状态；以演示身份登录后，写接口按真实权限域校验（缺域返回权限不足），审批自己提交的申请会被拒绝。

## 典型走查

- 审批视角：`demo-developer` 在索引申请页提交一条 repo 申请 → 退出 → `demo-kb-admin` 登录，在申请审批页看到该条目并通过或驳回。
- 审核视角：`demo-kb-admin` 在审核页按置信度过滤处理条目；换 `demo-developer` 登录确认审核页已从侧栏消失。
- 越权视角：`demo-external` 直接访问 `/requests/approvals` 应被守卫拦到无权限页。

## 非预期行为防范

- 输错演示名不会登录失败，而是回落为全权 `api-operator`，此时浏览器控制台会输出 `[preview-auth]` 警告。看到全部门菜单先查控制台，确认身份再下结论。
- dev 模式的免登录身份为调试便利持有全部权限，不代表 `developer` 角色真实拥有的权限；角色行为一律用 enforced + 演示名验证。
- `localStorage` 中的 `mockAuth` / `libref.api_key` 会跨刷新保留，行为异常时先清掉这两个键再重进。
- 演示账号只存在于 preview/mock 构建的内存 mock 中，`npm run check` 的 preview 隔离检查保证生产代码无法引用该模块。

## 实现位置

- 身份定义：`webui/src/mock/fixtures.ts` 的 `previewIdentities`。
- 登录映射：`webui/src/mock/handlers/diagnostics.ts` 的 `GET /me`，先按粘贴的用户名匹配演示身份，未命中才按 dev/enforced 模式选默认身份。
- 登录页提示：`webui/src/views/LoginView.vue` 仅在 preview/mock 构建下展示，生产构建无此文案。
- 契约用例：`webui/src/mock/mock.spec.ts` 的演示身份分组。
