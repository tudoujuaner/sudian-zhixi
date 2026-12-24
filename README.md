# 宿电智析 · 宿舍用电行为图鉴 V2.1

一个本地运行的问卷与数据分析系统：正式问卷 V2.0、单人/多人协同填报、宿舍层特征工程、
确定性人物/地点规则引擎、聚类数据准备与实验记录。

> 人物与地点是**创意化表达**，不是科学人格、心理或社会身份诊断。
> 问卷只用于课程研究与宿舍用电行为分析，不收集姓名、学号、手机号和门牌号。

---

## 1. 环境要求

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10/11、macOS、Linux 均可 |
| Python | **3.10 或更高**（本机验证：3.12 与 3.14 均可启动） |
| 依赖 | 核心功能只用 Python 标准库；**只有聚类分析需要 numpy** |
| 浏览器 | Edge / Chrome / Firefox / Safari 近期版本；手机浏览器可用 |
| 端口 | 默认 `127.0.0.1:8765`（只监听本机，默认不对外） |

查看本机版本：

```bash
python --version
python -c "import numpy; print(numpy.__version__)"
```

## 2. 安装依赖（可选）

不装 numpy 也能用问卷、宿舍汇总、图鉴和导出；只有"聚类实验"需要它。

```bash
# 在项目目录下
python -m pip install -r requirements.txt
```

如果 `pip` 不可用，先执行 `python -m ensurepip --upgrade`。
安装后重新运行第 3 节的自检，`numpy.available` 会变成 `true`。

## 3. 启动

```bash
cd sudian-zhixi
python run.py
```

看到 `宿电智析 V2.1 已启动：http://127.0.0.1:8765` 后，用浏览器打开该地址。

常用参数：

```bash
python run.py --port 9000          # 换端口
python run.py --host 0.0.0.0       # 允许局域网访问（请先看第 9 节安全提示）
python run.py --check              # 只做启动自检，不启动服务
```

自检会输出：数据库路径、迁移版本、完整性、68 个字段、规则池问题、numpy 是否可用。

## 4. 第一次使用（5 分钟）

### 4.1 创建一间宿舍（单人）

1. 打开首页，选择 **单人填写**。
2. 勾选"我已阅读说明，同意以匿名方式参与"。
3. 可填写一个非身份化的宿舍名（留空则系统随机生成）。
4. 点 **开始填写**。

### 4.2 创建多人协同宿舍

1. 首页选择 **多人协同**，勾选同意，点 **开始填写**。
2. 系统生成 **6–8 位填写码**（只显示一次，数据库只存哈希）。
3. 把填写码告诉室友；忘记或需要换码时，创建者在「宿舍」页点 **生成新填写码**。
4. 填写码 72 小时内有效；同一地址连续输错 20 次会被锁定 5 分钟。

### 4.3 室友加入

1. 打开同一个网址（同一台电脑的局域网地址，或本机地址）。
2. 在首页"已拿到填写码"处输入 6–8 位数字，勾选同意，点 **加入宿舍**。
3. 加入后拿到匿名编号 `M-02`、`M-03`…，只填写自己的个人模块。

### 4.4 填写问卷

* 「问卷」页分两段：**P 宿舍公共信息**（创建者填写）与 **M 成员个人信息**（每人填自己的）。
* 顶部显示进度条；如实填写即可，系统自动保存。
* 灰色的"不清楚 / 不愿回答 / 不适用"按钮用于明确标记缺失，**不会当成 0**。
* 填完后点 **提交我的问卷**。提交后仍可修改。

### 4.5 查看结果

* 「宿舍」页：成员完成度、公共信息核对状态、公共信息分歧、宿舍汇总、派生特征、地点图鉴。
* 「图鉴」页：个人角色卡、候选与证据链（可展开看触发字段）、手动指定角色或地点。
* 室友之间**看不到彼此的逐题答案**，只能看到宿舍汇总。

### 4.6 进入管理页面

1. 打开右上角「管理」。
2. 输入管理员密钥。

管理员密钥获取方式：

* 若启动时设置了环境变量 `SUDIAN_ADMIN_KEY`，就用你设置的值；
* 否则第一次访问管理页时，系统自动生成随机密钥并保存在 `data/admin.key`（查看该文件即可）。

管理页可以：导出匿名数据、处理公共信息分歧、运行聚类、撤销成员、查看宿舍详情。

## 5. 正式库与演示库

| 数据库 | 路径 | 用途 |
|---|---|---|
| 正式库 | `data/sudian.db` | 真实填写数据；默认使用 |
| 演示库 | `data/demo.db`、`data/ui_acceptance.db` 等 | **合成数据**，只用于界面演示与验收 |

用演示库启动（不会影响正式库）：

```powershell
# PowerShell
$env:SUDIAN_DB="data/demo.db"
$env:SUDIAN_ADMIN_KEY="demo-admin-key"
python run.py --port 8800
```

```bash
# macOS / Linux
SUDIAN_DB=data/demo.db SUDIAN_ADMIN_KEY=demo-admin-key python run.py --port 8800
```

重新生成演示库（会删除并重建演示库，**不要指向正式库**）：

```bash
python tools/seed_demo.py --dorms 9
```

> 演示库里的作答与聚类指标是程序演示用的合成数据，**不能当作研究结果引用**。

## 6. 备份与恢复

```bash
python -m app.migrate status                 # 查看迁移版本与数据库完整性
python -m app.migrate backup --label manual  # 备份（含 sha256 校验与 manifest）
python -m app.migrate backups                # 列出备份
python -m app.migrate verify backups/<目录>   # 校验某个备份
python -m app.restore backups/<目录> --force  # 恢复（恢复前会先备份当前库）
```

备份保存在 `backups/<时间戳>_<标签>/`，包含 `sudian.db`、`schema.sql`、`manifest.json`。
恢复前请先停止服务。详见 `docs/DB_MIGRATION_ROLLBACK.md`。

## 7. 运行测试

```bash
python -m unittest discover -s tests -t . -v   # 全部用例
python tools/run_tests.py                      # 运行并生成 docs/TEST_REPORT.md
```

* 未安装 numpy 时，3 个聚类用例会显示 **skipped**（不是失败），其余用例照常运行。
* 测试全部使用临时数据库，不会改动 `data/sudian.db`。
* 上线前验收脚本：`tools/acceptance_flow.py`、`tools/audit_security.py`、
  `tools/audit_backup.py`、`tools/audit_survey_spec.py`、`tools/cluster_acceptance.py`、
  `tools/ui_audit.mjs`；完整结果见 `reports/V2.1_上线前验收报告.md`。

## 8. 常见错误

| 现象 | 原因 | 处理 |
|---|---|---|
| `ModuleNotFoundError: No module named 'numpy'` | 没装 numpy | 核心功能不受影响；要跑聚类就执行 `python -m pip install -r requirements.txt` |
| 管理页提示"密钥错误"或 429 | 密钥不对，或连续输错被限流 | 从 `data/admin.key` 读取，或等待 5 分钟 |
| 加入时提示"填写码无效或已过期" | 码过期（72h）、被轮换/撤销，或输入有误 | 让创建者重新生成 |
| 加入时提示"尝试次数过多" | 同一地址连续猜错被限流 | 等 5 分钟；同一 WiFi 的同学也会受影响 |
| 端口被占用 | 已有实例在运行 | 换端口 `--port 9000`，或关闭旧实例 |
| 页面空白 | 浏览器缓存或会话失效 | 强制刷新；或清除本站点 localStorage 后重新进入 |
| 手机打不开 | 服务只监听 127.0.0.1 | 用 `--host 0.0.0.0` 启动并在同一局域网访问（注意第 9 节） |
| 提示数据库被占用 | 另一个进程持有数据库 | 关闭其它实例后再启动/恢复 |

## 9. 安全与隐私提示

* 默认只监听本机，**不要直接暴露公网**；需要外网访问时请走 HTTPS 反向代理（见 `docs/DEPLOY.md`）。
* 管理员密钥不要写进代码或提交到仓库；建议用环境变量 `SUDIAN_ADMIN_KEY`。
* 填写码、成员令牌、个人答案不会写入日志；导出默认使用匿名 ID。
* 自由文本 M40 不会进入 `answers`/`bundle` 导出；确需文本时使用管理员"自由文本（已脱敏）"导出，并人工复核。
* 成员少于 3 人时，宿舍汇总会隐藏成员比例与个体分布。

## 10. 目录结构

```
sudian-zhixi/
├─ run.py                 启动入口
├─ requirements.txt       仅聚类需要 numpy
├─ app/                   后端（问卷、规则、特征、聚类、API、备份）
├─ web/                   前端（无构建步骤）
├─ tests/                 自动化测试（116 个）
├─ tools/                 演示数据、验收脚本、报告生成
├─ data/                  sudian.db（正式）、demo.db（演示）
├─ backups/               备份快照
├─ docs/                  设计说明、部署、迁移回滚
└─ reports/               上线前验收报告与日志
```

## 11. 已知限制

* 当前真实样本量仍低于最低门槛（8 间宿舍），聚类会显示“尚未运行/样本不足”；在样本足够前不得发布任何真实群体结论。
* 人物/地点规则阈值是设计值，未做心理测量学验证。
* 旧版 39 份样本与历史 K 值在拿到原始实验文件前不得引用。
* 完整列表见 `docs/RESEARCH_LIMITATIONS.md`。

## 12. GitHub 私有仓库与团队协作（V2.2）

* **仓库名称**：`sudian-zhixi`
* **可见性**：**Private**（不得改为 Public）
* **仓库描述**：宿电智析：基于宿舍用电行为数据的科学分析与趣味图鉴项目。
* **当前代码基线**：V2.1；目标版本：V2.2。
* **V2.1 基准**：`v2.1-baseline` 标签，只读保留，不得移动、删除或重写。

### 12.1 分支规范

| 分支/标签 | 用途 | 合并规则 |
|---|---|---|
| `main` | 稳定版本 | 只允许经过审核的 PR 合并；禁止直接 push、force-push 或删除 |
| `v2.2-dev` | V2.2 整改集成分支 | 功能分支通过 PR 合入；每次合并前必须通过代码检查和测试 |
| `feature/backend-v2.2` | 后端开发 | 后端成员使用；从 `v2.2-dev` 切出，PR 回 `v2.2-dev` |
| `feature/frontend-v2.2` | 前端开发 | 前端成员使用；从 `v2.2-dev` 切出，PR 回 `v2.2-dev` |
| `feature/<成员>-<主题>` | 个人临时分支 | 从 `v2.2-dev` 切出；合并后删除 |
| `hotfix/<主题>` | 紧急修复 | 由负责人按发布流程处理 |
| `v2.1-baseline` | V2.1 基线 tag | 只读保留 |

V2.2 建议阶段：**规则/证据审查 → 设计定稿 → 后端实现 → 前端实现 → 独立测试 → 验收合并**。每个阶段都通过 PR 和审查记录推进，不直接改 `main`。

常用流程：

```powershell
git switch v2.2-dev
git pull
# 新建个人功能分支
git switch -c feature/<成员>-<主题>
# 若使用已存在的角色分支，直接切换：git switch feature/backend-v2.2
# 修改、运行测试、提交
git push -u origin HEAD
```

* 合并前至少完成：其他开发成员代码审查、独立测试成员验收；涉及规则、证据或阈值时还必须有规则审查结论。
* 所有文件（代码、测试、文档）的修改都走 Pull Request；规则审查人员只提交审查结论，不直接修改业务代码；测试人员独立验收，不能以开发人员自测代替。
* 禁止直接 push 到 `main`，禁止 force-push `main` 或 `v2.2-dev`，禁止改写 `v2.1-baseline`。
* 建议仓库管理员在 GitHub 中为 `main` 和 `v2.2-dev` 启用分支保护：Require Pull Request、至少 1 个批准、Require status checks、禁止 force-push/删除。合并前以实际测试结果为准。

### 12.2 六人分工（建议，请替换成员编号）

| 编号 | 建议角色 | 主要职责 | 写入范围/权限 |
|---|---|---|---|
| 成员1 | 项目负责人 / 仓库管理员 | 仓库设置、成员邀请、分支保护、issue/PR、发布与 tag；审核后合并 | Admin；可维护仓库配置和发布文档 |
| 成员2 | 后端开发 | 问卷/规则/证据/流程/API/入库/迁移/备份；实现并自测 | `feature/backend-v2.2` 或 `feature/<成员>-<主题>` |
| 成员3 | 前端开发 | 首页、问卷、宿舍、图鉴、管理页；前后端联调与移动端检查 | `feature/frontend-v2.2` 或 `feature/<成员>-<主题>` |
| 成员4 | 规则与研究方法审查 | 审查规则定义、字段映射、证据独立性、阈值与来源；提交审查报告/PR Review，不直接修改代码 | 只提交审查结果、Issue、PR 评论或审查文档 |
| 成员5 | 独立测试与验收 | 设计并执行测试、回归和验收；维护验收记录；不代替开发自测 | 通过 PR 维护测试/验收文档；可提交测试分支 |
| 成员6 | 数据保护与运维 | 备份/恢复、迁移与回滚、部署、敏感数据检查、运行环境 | 维护运维/备份文档与脚本，不提交数据库和密钥 |

> 负责人应把成员1–6替换为真实姓名和 GitHub 用户名。测试人员与开发人员相互独立；规则审查人员不得直接修改业务代码；任何成员不得绕过 PR 直接覆盖 `main`。

### 12.3 数据安全

* **绝不提交**：`data/*.db`、`data/*.sqlite`、`data/*.sqlite3`、`data/admin.key`、`.env`/`.env.*`、`backups/`、`reports/logs/`、`reports/ui/`、真实成员答案/共享码/token、API Key、密码或个人隐私信息。
* `.gitignore` 已排除上述内容；不得使用 `git add -f` 绕过。
* 测试与演示只使用临时库或合成演示库；不得把正式库当测试库。演示库用 `tools/seed_demo.py` 重建。
* `reports/*.md` 是审计/验收文档，只含聚合或派生结论，不得加入原始答卷、成员 token、填写码或个人信息；`reports/logs/`、`reports/ui/` 不入库。
* 仓库必须保持 **Private**。如误提交密钥、token 或真实数据：立即停止传播、轮换/吊销密钥、通知负责人，并评估是否需要清理历史和通知成员；不要只删除文件后继续使用同一密钥。
* 管理员密钥只在本地生成或通过环境变量提供，不写入代码、issue、PR 或聊天记录。

### 12.4 提交与 Pull Request 规范

提交信息建议使用统一前缀，一条提交只做一件逻辑上完整的事：

| 前缀 | 用途 | 示例 |
|---|---|---|
| `feat:` | 新功能 | `feat: 增加规则依赖图导出` |
| `fix:` | 缺陷修复 | `fix: 修正门禁类型映射` |
| `docs:` | 文档/审查结论 | `docs: 补充规则依据登记表` |
| `test:` | 测试与验收 | `test: 增加证据重复边界用例` |
| `refactor:` | 不改变行为的重构 | `refactor: 拆分证据组计算` |
| `chore:` | 构建/仓库/工具 | `chore: 初始化 V2.2 分支` |

* 规则、证据、映射或阈值变更必须附：原型定义/字段来源、阈值依据或明确的“设计值/未知”标记、证据独立性和边界用例、测试结果；不得用删测试或降低门槛换通过。
* 不提交生成的数据库、日志、截图、构建产物或大型二进制文件；`reports/logs/`、`reports/ui/`、`data/`、`backups/` 已忽略。
* PR 标题使用提交前缀；描述中写清变更目的、影响范围、风险、回滚方式和测试命令/结果。
* PR 必须通过 `.github/pull_request_template.md` 清单；禁止自行批准自己的 PR；合并前由负责人确认审查和测试记录。

### 12.5 成员加入、下载与首次运行

仓库管理员在 GitHub 的 **Settings → Collaborators**（或 `gh api`）邀请其余五名成员；成员接受邀请后即可 `git clone`。管理员应收集五位成员的 GitHub 用户名后再邀请。

```powershell
git clone <仓库地址>
cd sudian-zhixi
git config user.name "你的 GitHub 显示名"
git config user.email "你的 GitHub 邮箱"

python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

python -m unittest discover -s tests -t .
python tools/run_tests.py
python run.py --check
```

本地运行演示：

```powershell
python tools/seed_demo.py --db data/demo.db --dorms 3
$env:SUDIAN_DB = "data/demo.db"
python run.py --port 8800
```

* 首次运行会自动创建本地空库和 `data/admin.key`；这些文件由 `.gitignore` 排除，不会出现在克隆中。
* 默认 `python run.py` 使用 `data/sudian.db`；只有演示时才切换到 `data/demo.db`。
* 正式数据只在获得授权的环境中使用；不要把正式库复制进仓库或 issue。
* 详细运行参数见前文章节和 `docs/DEPLOY.md`、`docs/DB_MIGRATION_ROLLBACK.md`。

### 12.6 合并前检查

`main` 和 `v2.2-dev` 合并前应至少确认：

- [ ] 代码审查通过（至少一名非作者开发成员）
- [ ] 回归测试通过：`python -m unittest discover -s tests -t .`
- [ ] 关键路径/验收记录更新：`python tools/run_tests.py`
- [ ] 涉及规则/证据/问卷/阈值时，规则审查结论已记录
- [ ] 独立测试成员复验通过（不以开发自测代替）
- [ ] 未提交数据库、密钥、token、真实答案或个人隐私信息
- [ ] 合并后按发布流程更新 tag/说明

