# Antigravity Cleaner

[English Documentation](./README_EN.md)

一套专为 **Google Antigravity**、**Antigravity IDE** 与 **agy CLI** 打造的历史会话与缓存深度清理工具。  
零第三方依赖（仅需 Python 3 标准库），支持 **Windows / macOS / Linux**，同时支持**独立命令行脚本运行**与**一键安装为 Antigravity Skill**。

---

## 为什么需要这个工具？

长期使用 Antigravity 后，本地通常会遇到三个典型问题：
1. **磁盘膨胀**：`~/.gemini/antigravity/brain/` 目录会累积大量任务日志、截图和中间产物，动辄占用数 GB 空间。
2. **删了又复活（幽灵会话）**：只删磁盘里的 `.db` 文件是不够的，后台守护进程退出时会将内存中的摘要回写，且二进制快照 `agyhub_summaries_proto.pb` 与前端缓存 `state.vscdb` 仍保留旧记录，导致重启后历史列表重新出现且点进去打不开。
3. **双目录残留**：VS Code 插件版、桌面端与独立 Antigravity IDE 可能分别写入 `~/.gemini/antigravity` 与 `~/.gemini/antigravity-ide`。

本工具通过**三层同步清理机制**一次性根治：
- **物理层**：同步清理 `antigravity` 与 `antigravity-ide` 下的 `conversations/*.db*`、`brain/<uuid>`、`annotations/`。
- **快照层**：按 Protobuf 编码结构解析并重写 `agyhub_summaries_proto.pb`，只保留目标会话，阻断重启复活。
- **索引与视图层**：清理 `conversation_summaries.db`（含全文索引并执行 `VACUUM` 压缩体积），同步清空 `state.vscdb` 中的侧边栏离线缓存。
- **安全保障**：默认支持 `--dry-run` 演练预览，且修改索引库和快照前会自动生成 `.bak` 备份文件。

---

## 使用方式一：作为独立 Python 脚本运行

无需安装任何第三方依赖，克隆仓库后直接执行即可。

```bash
git clone https://github.com/holding-one/antigravity-cleaner.git
cd antigravity-cleaner

# 1. 先演练预览（只统计不删除，强烈推荐）
python scripts/clean_sessions.py --dry-run

# 2. 默认清理（仅保留今天的会话，其余全部清理）
python scripts/clean_sessions.py

# 3. 保留最近 3 天 / 7 天的会话
python scripts/clean_sessions.py --days 3
python scripts/clean_sessions.py --days 7

# 4. 指定保护特定会话 ID（可传多个）
python scripts/clean_sessions.py --days 3 --keep-ids <conversation-id-1> <conversation-id-2>

# 5. 清空全部历史会话
python scripts/clean_sessions.py --all
```

> **提示**：建议批量彻底清空前先关闭 Antigravity Desktop / IDE，避免后台进程在退出瞬间将内存旧列表刷回磁盘。执行完成后，若界面侧边栏未立即刷新，按 `Ctrl + Shift + P` 执行 `Developer: Reload Window` 即可。

---

## 使用方式二：安装为 Antigravity 全局 Skill（自然语言调用）

本仓库根目录已包含标准的 [SKILL.md](./SKILL.md) 定义文件，克隆到 Antigravity 全局 Skills 目录即可直接使用。

### Windows (PowerShell)
```powershell
git clone https://github.com/holding-one/antigravity-cleaner.git "$env:USERPROFILE\.gemini\config\skills\antigravity-cleaner"
```

### macOS / Linux
```bash
git clone https://github.com/holding-one/antigravity-cleaner.git ~/.gemini/config/skills/antigravity-cleaner
```

### 如何使用
安装后新开一个 Antigravity 对话，直接用自然语言发指令即可自动触发：
- “帮我演练看一下有多少历史会话可以清理”
- “帮我清理 7 天前的 Antigravity 历史会话和缓存”
- “保留当前会话，把其他旧会话全部清理掉释放空间”

---

## 参数一览

| 参数 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `--dry-run` | `False` | 演练模式，仅输出将保留和删除的会话数量，不改动任何文件 |
| `--days N` | `0` | 保留最近 `N` 天的会话（`0` 表示仅保留今天） |
| `--all` | `False` | 清空所有历史会话（`--keep-ids` 指定的除外） |
| `--keep-ids ...` | `[]` | 显式保护指定会话 UUID 不被删除 |
| `--no-backup` | `False` | 跳过 `.bak` 备份（默认会自动备份索引数据库和 `.pb` 快照） |

---

## 项目结构

```text
antigravity-cleaner/
├── SKILL.md                  # Antigravity Skill 标准描述文件
├── README.md                 # 中文说明文档
├── README_EN.md              # 英文说明文档
├── LICENSE                   # MIT 开源协议
└── scripts/
    └── clean_sessions.py     # 跨平台三层清理核心脚本（零外部依赖）
```

## License

MIT
