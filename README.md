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

* 当前没有真实新样本，聚类会显示"尚未运行/样本不足"；这是正确行为。
* 人物/地点规则阈值是设计值，未做心理测量学验证。
* 旧版 39 份样本与历史 K 值在拿到原始实验文件前不得引用。
* 完整列表见 `docs/RESEARCH_LIMITATIONS.md`。
