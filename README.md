# 知余（Remi）

知余（Remi）是本机运行的个人记账 Web 应用。安装依赖后可离线使用，数据保存在 SQLite 内存库中，并以加密文件落盘。

## 在 Windows 上启动

在项目目录使用 Python 3.12 或更新版本。可以直接调用虚拟环境中的 Python，无需修改 PowerShell 执行策略。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m remi --open
```

默认访问 [http://127.0.0.1:8737/](http://127.0.0.1:8737/)。第一次访问时创建账号和账本口令。用 `Ctrl+C` 停止服务。可用 `--port` 更换端口，例如 `--port 9425`。

新账本默认保存在 `%LOCALAPPDATA%\Remi`（Windows）或 `~/Remi`（macOS、Linux）。如果新目录还没有账本，程序会继续读取旧版 `NoteMoney` 数据目录中的已有账本。`--data-dir` 可指定独立目录，例如使用 `--data-dir .dev-data` 验证导入，避免影响日常账本。

本次开发环境已将 Flask 安装到项目的 `.deps` 目录。如果本机终端还没有 `py` 命令，可以从 Codex 工作区运行已验证的 Python 环境。

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) '.deps'
$remiPython = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
& $remiPython -m remi --open
```

## 使用

- **交易**可手工录入支出、收入、转账和计划支出，支持批量编辑、余额校准、退款及报销回款关联。
- **导入账单**支持微信支付、支付宝和京东白条 CSV。通用导入支持 CSV、TSV，以及 `.xlsx` 工作簿的第一个工作表。先预览再写入，疑似重复会进入人工确认队列。可先选择最近一年的账单验证规则。
- **列映射**会展示前五条原始数据。导入后可在交易详情展开来源文件查看原始字段及「未匹配信息」。对已存在的流水，可以重新导入原账单补存来源信息。
- **总览与预算包**支持自然日、周、月、年及自定义区间。分摊视角将退款冲减原交易，现金流视角按退款到账日期冲减。提前处置时，从处置当月开始的未摊余额计入处置日。
- **账本设置 → 划分**可新增划分或调整其名称、颜色和排序。也可以从交易页点「管理划分」直接进入。分类可选择图标并提供录入时的划分建议。在交易页选中多笔支出，即可用「调整划分」一起修改或清空划分。
- **备份与偏好**支持导出加密包、明文流水和恢复每日快照。每天首次解锁时生成加密快照，保留最近 14 份。恢复快照前会把当前账本另存为 `before-restore.nm`。

### 局域网使用

默认只绑定本机回环地址。如需从局域网浏览器访问，请指定实际网卡 IP，并使用客户端已信任且包含该 IP 的 TLS 证书。

```powershell
.\.venv\Scripts\python.exe -m remi --host 192.168.1.20 --cert .\cert.pem --key .\key.pem
```

用浏览器打开命令行显示的 HTTPS 地址。Windows 防火墙应仅对所需的专用网络放行。

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

API 测试使用 Flask 测试客户端和 SQLite 内存库，文件持久化测试使用临时目录。当前三平台账单测试使用依据规格构造的样本。共享交易与统计用例在 `tests/fixtures/ledger-v1.json`，可供后续 Android 端验证。
