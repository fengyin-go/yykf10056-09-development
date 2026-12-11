# 农田托管调度台

农技员编排托管田块、分配农机与作业时序，各方签收农事后按统一作业计划执行。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 田块登记 | `field` | 田块 | 田块编号、面积亩、土壤类型 |
| 农时编排 | `season` | 农时 | 农时名称、起止日期、作物类型 |
| 农机调度 | `machine` | 农机 | 农机编号、农机类型、驾驶员 |
| 作业通知 | `task` | 作业单 | 作业日期、作业类型、田块编号 |
| 耕耘记录 | `tillage` | 耕耘记录 | 作业日期、耕地深度、实际驾驶员、田块与亩数地段 |
| 耕耘中断续办 | `relay` | 接续作业联 | 原作业、备机驾驶员、约定范围、可开工范围 |
| 播种记录 | `seed` | 播种记录 | 播种日期、种子品种、播种量斤 |
| 灌溉安排 | `irrigate` | 灌溉安排 | 灌溉日期、灌溉方式、水量方 |
| 施肥记录 | `fertilize` | 施肥记录 | 施肥日期、肥料种类、用量公斤 |
| 植保记录 | `pesticide` | 植保记录 | 施药日期、药剂名称、用量毫升 |
| 收获安排 | `harvest` | 收获安排 | 收获日期、预计产量、收割方式 |
| 烘干批次 | `drying` | 烘干批次 | 批次编号、进粮日期、水分率 |
| 仓储记录 | `storage` | 仓储记录 | 入库日期、仓号柜号、入库重量 |
| 品质检测 | `quality` | 品质检测 | 检测日期、样本编号、检测项目 |
| 变更签收 | `change` | 变更单 | 变更事项、影响田块、生效日期 |
| 田管进度 | `progress` | 田管进度 | 田块编号、当前阶段、完成率 |
| 农事笔记 | `note` | 农事笔记 | 记录日期、田块编号、观察内容 |
| 农技交接 | `handover` | 交接单 | 交出人员、接班农技、遗留事项 |
| 季末计划 | `seasonplan` | 季末计划 | 季度名称、耕种方案、植保方案 |
| 产量记录 | `cropyield` | 产量记录 | 田块编号、实收产量、亩产公斤 |
| 测土配方 | `soil` | 测土配方 | 采样日期、氮含量、磷含量 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 耕耘中断续办

原机在田块作业中途停机时，机务员在 `relay`（耕耘中断续办）签出**接续作业联**，
备机凭联确认实际可开工地段，核销后在 `tillage` 生成一条接续作业记录。

- 每条耕耘记录按**亩数地段**（`起亩`/`止亩`）记账，`tillage_ledger.py` 按田块去重：
  同一地段不论被几条记录报过，完成量只计一次，重叠部分记入 `冲突亩数`。
- 记录分三类：`原始作业`（原机已查实的作业）、`补报`（原机断线后迟报）、
  `接续作业`（备机凭联核销）。`实际驾驶员` 和 `农机编号` 逐段保留，
  已查实的原机 6 亩始终关联第一次的实际司机和地段。
- 原司机补报可以越过旧边界（例如原登记 0-6 亩、实际做到 7 亩），补报只占用
  尚未被备机核销的地段；备机可开工范围因此从 6-10 亩收缩到 7-10 亩。
- 双方任一方的记录重复提交（回执丢失）都会复用已有记录，合计不变，不会重复计量。
- 待办接口 `GET /api/business/relay-pending?field_code=...` 实时计算
  **现在可开工范围**，两笔业务未同时确认时也能看到；田块台账接口
  `GET /api/business/tillage-ledger?field_code=...` 按地段列出每段实际由哪台机完成。
- 原作业需要复核时可在耕耘记录执行「重新打开收工」退出完成量，再「确认耕耘」恢复。

回归脚本（需先起后端）：

```bash
cd backend
WORKBENCH_DB=/tmp/relay-check.sqlite3 .venv/bin/uvicorn app.main:app --port 8020 &
.venv/bin/python tools/check_relay_flow.py http://127.0.0.1:8020
```
