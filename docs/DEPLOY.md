# 部署说明

## 1. 运行要求

| 项目 | 要求 |
|---|---|
| Python | 3.10+（2026-12 验证：3.12 与 3.14） |
| 依赖 | 标准库；`numpy` 仅聚类用到（`pip install -r requirements.txt`），缺失时其余功能照常 |
| 磁盘 | SQLite 单文件；备份按快照追加。**可用磁盘建议 ≥2 GB**（测试与日志也会占用） |
| 端口 | 默认 8765，纯 HTTP；生产建议放在反向代理后启用 HTTPS |
| 进程模型 | 单进程、线程化 HTTP 服务；限流状态在内存中，重启清零，多实例需改用共享存储 |

## 2. Windows（本机/内网演示）

```powershell
cd sudian-zhixi
$env:SUDIAN_HOST = "0.0.0.0"
$env:SUDIAN_PORT = "8765"
$env:SUDIAN_ADMIN_KEY = "<长随机串>"
python run.py
```

注册为计划任务（开机自启，示例）：

```powershell
$action  = New-ScheduledTaskAction -Execute "python.exe" `
           -Argument "C:\path\to\sudian-zhixi\run.py" `
           -WorkingDirectory "C:\path\to\sudian-zhixi"
$trigger = New-ScheduledTaskTrigger -AtStartup
Register-ScheduledTask -TaskName "SudianZhixi" -Action $action -Trigger $trigger -RunLevel Highest
```

## 3. Linux（systemd）

```ini
# /etc/systemd/system/sudian-zhixi.service
[Unit]
Description=Sudian Zhixi V2.0
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/sudian-zhixi
Environment=SUDIAN_DB=/var/lib/sudian-zhixi/sudian.db
Environment=SUDIAN_BACKUP_DIR=/var/backups/sudian-zhixi
Environment=SUDIAN_ADMIN_KEY=__CHANGE_ME__
ExecStart=/usr/bin/python3 /opt/sudian-zhixi/run.py --host 127.0.0.1 --port 8765
Restart=on-failure
User=sudian
UMask=0077

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now sudian-zhixi
```

## 4. 反向代理（nginx，含 HTTPS）

```nginx
server {
    listen 443 ssl http2;
    server_name sudian.example.edu;
    ssl_certificate     /etc/ssl/fullchain.pem;
    ssl_certificate_key /etc/ssl/privkey.pem;

    client_max_body_size 4m;

    location / {
        proxy_pass http://127.0.0.1:8765;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
server {
    listen 80;
    server_name sudian.example.edu;
    return 301 https://$host$request_uri;
}
```

* 界面与 API 同源，不需要 CORS 配置。
* 若放在公网：必须 HTTPS（填写码与令牌通过请求头传输）。

## 5. 首次部署检查清单

1. `python run.py --check` → `catalog_problems: []`、`integrity: ok`、68 字段。
2. `python -m app.migrate status` → `applied: ["001","002"]`，`pending: []`。
3. 打开首页完成一次单人问卷 → 提交 → 宿舍页出现汇总与图鉴。
4. `python -m app.migrate backup --label deploy-baseline`。
5. 记录 `data/admin.key` 的内容到安全位置（或改用 `SUDIAN_ADMIN_KEY`）。
6. 确认 `data/`、`backups/` 权限仅服务账号可读（`chmod 700`）。
7. 配置每日备份：`python -m app.migrate backup --label daily` + 外部归档。

## 6. 运维

| 事项 | 做法 |
|---|---|
| 备份 | 每日 `python -m app.migrate backup --label daily`；保留 ≥30 天；异地归档 |
| 升级 | 停服 → 备份 → 替换代码 → `python -m app.migrate up` → `python tools/run_tests.py` → 启服 |
| 回滚 | 见 `docs/DB_MIGRATION_ROLLBACK.md` |
| 日志 | 标准错误输出只含“方法 路径 状态码”，不含请求体；建议交给 journald/文件轮转 |
| 监控 | `GET /api/health` 返回 `status`、规则池自检、问卷版本 |
| 导库 | 管理页导出 CSV/JSON；导出即审计留痕 |

## 7. 性能与容量

* 单机 SQLite（WAL）足以支撑课程级并发：每条答案独立写入，读多写少。
* 一次答卷保存 = 一次事务 + 一次宿舍重算（成员数 × 规则数）。
  10 人宿舍、38 条规则约 5–15 ms（本机实测），不构成瓶颈。
* 聚类为离线操作：样本 <100 间宿舍时，10 种子 × 5 个 K × 10 次初始化 + 30 次 Bootstrap
  在 1 秒内完成；样本上千时建议改为按需触发并加超时。
* 前端为单文件静态资源，无构建、无 CDN 依赖，可在内网离线使用。
